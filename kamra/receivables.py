"""Accounts receivable: set up a company's account, bill it directly, move
a bill between accounts.

The books underneath are the city ledger (kamra.ledger): a City Ledger
Account per company per property, a City Ledger Entry per bill, payment
and adjustment, and an AR leg in the Folio Ledger Entry for every bill.
Checkout fills it from stays; this module adds the three things a finance
team does by hand:

- `save_ar_account` opens or edits an account (number, terms, limit,
  billing address, restricted). Opening one puts the company on credit.
- `create_ar_invoice` bills the company for something that was not a stay
  (a meeting room, a contract fee). The lines go on an Account folio - a
  folio with no reservation - priced and taxed by the same rules as any
  folio charge, then billed to the account exactly the way checkout does
  (transfer_to_city_ledger, credit control included) and closed, which
  gives it its invoice number.
- `transfer_ar_invoice` moves what is still owed on one bill to another
  company's account (the parent company pays, the agency pays). AR as a
  whole doesn't change, so it is two City Ledger Entries and no ledger leg.
"""

from __future__ import annotations

import json

import frappe
from frappe import _
from frappe.utils import now_datetime

from kamra.authz import assert_property_access, require_perm, require_roles
from kamra.business_date import get_business_date
from kamra.ledger import calc_digits, cent_tol


def _account(account: str):
	acc = frappe.get_doc("City Ledger Account", account)
	assert_property_access(acc.property)
	return acc


def assert_billable(account: str) -> None:
	"""A restricted or disabled account takes no new bills - payments and
	statements still work, so the company can clear what it owes."""
	row = frappe.db.get_value(
		"City Ledger Account", account,
		["disabled", "restricted", "restricted_reason", "company"], as_dict=True)
	if not row:
		return
	if row.disabled:
		frappe.throw(_("The city ledger account of {0} is disabled.").format(
			row.company))
	if row.restricted:
		frappe.throw(_("The city ledger account of {0} is restricted{1}. "
		               "Lift the restriction to bill it.").format(
			row.company,
			f" ({row.restricted_reason})" if row.restricted_reason else ""))


@frappe.whitelist()
@require_perm("City Ledger Account", "view_account")
def ar_accounts(property: str):
	"""Every AR account at the property with its contact and position - the
	receivables list. Aging and balance come from city_ledger_aging so the
	two screens always agree."""
	assert_property_access(property)
	from kamra.ledger import city_ledger_aging
	rows = city_ledger_aging(property)["accounts"]
	extra = {r.name: r for r in frappe.get_all(
		"City Ledger Account", filters={"property": property, "disabled": 0},
		fields=["name", "restricted", "restricted_reason", "billing_address"])}
	contacts = {r.name: r for r in frappe.get_all(
		"Corporate Account",
		filters={"name": ("in", [r["company"] for r in rows] or [""])},
		fields=["name", "company_name", "contact_name", "contact_email",
		        "contact_phone", "gstin", "travel_agent"])}
	for r in rows:
		e, c = extra.get(r["name"]) or {}, contacts.get(r["company"]) or {}
		r.update({
			"company_name": c.get("company_name") or r["company"],
			"contact_name": c.get("contact_name"),
			"contact_email": c.get("contact_email"),
			"contact_phone": c.get("contact_phone"),
			"tax_id": c.get("gstin"),
			"travel_agent": int(c.get("travel_agent") or 0),
			"restricted": int(e.get("restricted") or 0),
			"restricted_reason": e.get("restricted_reason"),
			"billing_address": e.get("billing_address"),
		})
	from kamra.credit import in_house_exposure
	d = calc_digits(property)
	last = {r.account: r for r in frappe.db.sql(
		"""SELECT c.account, c.posting_date, c.credit FROM `tabCity Ledger Entry` c
		   JOIN (SELECT account, MAX(CONCAT(posting_date, creation)) AS k
		         FROM `tabCity Ledger Entry` WHERE property = %s AND kind = 'Payment'
		         GROUP BY account) m
		     ON m.account = c.account AND CONCAT(c.posting_date, c.creation) = m.k""",
		property, as_dict=True)}
	# lifetime debit/credit on each company sub-ledger (FO company settlements
	# and payments), so the list matches a financial AR account view
	totals = {r.account: r for r in frappe.db.sql(
		"""SELECT account,
		          COALESCE(SUM(debit), 0) AS total_debit,
		          COALESCE(SUM(credit), 0) AS total_credit
		   FROM `tabCity Ledger Entry` WHERE property = %s GROUP BY account""",
		property, as_dict=True)}
	for r in rows:
		# to bill: what the company's stays in house run up, not yet invoiced
		r["unbilled"] = in_house_exposure(r["company"], property)
		lp = last.get(r["name"])
		r["last_payment_date"] = str(lp.posting_date) if lp else None
		r["last_payment"] = float(lp.credit) if lp else None
		t = totals.get(r["name"])
		r["total_debit"] = round(float(t.total_debit), d) if t else 0.0
		r["total_credit"] = round(float(t.total_credit), d) if t else 0.0
	rows.sort(key=lambda r: (-float(r.get("balance") or 0), r["company_name"]))
	return {"accounts": rows, "summary": _summary(property, rows)}


def _paid_days_late(account: str, bills: list[dict], digits: int) -> list[int]:
	"""How many days late each bill the company paid in full was cleared
	(early is negative), latest payment first. A bill in dispute, written off
	or moved to another company says nothing about how this one pays."""
	from frappe.utils import date_diff
	paid_on = dict(frappe.db.sql(
		"""SELECT e.folio, MAX(COALESCE(c.received_on, c.posting_date))
		   FROM `tabFolio Ledger Entry` e
		   JOIN `tabCity Ledger Entry` c ON c.name = e.source_name
		   WHERE e.source_doctype = 'City Ledger Entry' AND c.account = %s AND e.credit > 0
		     AND NOT EXISTS (SELECT 1 FROM `tabCity Ledger Entry` r WHERE r.reverses = c.name)
		   GROUP BY e.folio""", account))
	# an Adjustment takes a bill off the account, unless it is tax withheld
	# from a payment
	taken_off = set(frappe.db.sql_list(
		"""SELECT c.folio FROM `tabCity Ledger Entry` c
		   WHERE c.account = %s AND IFNULL(c.folio, '') != ''
		     AND (c.kind = 'Write Off' OR (c.kind = 'Adjustment' AND c.credit > 0
		          AND NOT EXISTS (SELECT 1 FROM `tabTax Withheld` w WHERE w.entry = c.name)))""",
		account))
	tol = cent_tol(0.005, digits)
	paid = [(paid_on[r["folio"]], r) for r in bills
	        if r["folio"] in paid_on and abs(r["outstanding"]) <= tol
	        and not r["disputed"] and r["folio"] not in taken_off]
	paid.sort(key=lambda p: (str(p[0]), p[1]["folio"]), reverse=True)
	return [date_diff(day, r["due_date"]) for day, r in paid]


def _chase_reason(property: str, row: dict) -> str:
	"""One sentence that says why the company is where it is in the list."""
	from kamra.chase_order import MIN_PAID_BILLS
	from kamra.localization import money_text
	if row["limit_used_percent"] is None:
		limit = _("no credit limit set")
	else:
		limit = _("{0}% of the credit limit used").format(f"{row['limit_used_percent']:g}")
	if not row["enough_history"]:
		history = _("not enough history ({0} of {1} paid bills)").format(
			row["paid_bills"], MIN_PAID_BILLS)
	elif row["usual_days_late"]:
		history = _("usually pays {0} days late").format(f"{row['usual_days_late']:g}")
	else:
		history = _("usually pays on time")
	late = _("1 day late") if row["days_late"] == 1 else _("up to {0} days late").format(row["days_late"])
	return _("{0} overdue, {1}; {2}; {3}.").format(
		money_text(property, row["overdue"]), late, limit, history)


@frappe.whitelist()
@require_perm("City Ledger Account", "view_account")
def chase_order(property: str):
	"""Which company to chase first: the companies with overdue bills at the
	property, ranked by a score in the property's currency. The score is the
	overdue amount plus a part for days late, for how much of the credit limit
	is used and for how late the company usually pays (kamra.chase_order has
	the rules); each row carries the parts and a one-sentence reason. Disputed
	bills are not ranked: they are listed under `disputed`. Payment history
	counts from 5 paid bills; `enough_history` says whether it did. Reads
	only: nothing is sent or changed."""
	assert_property_access(property)
	from kamra.chase_order import Account, Bill, rank_accounts
	from kamra.credit import in_house_exposure
	from kamra.ledger import _account_position, _netted, aging_date, days_overdue, home_currency
	d = calc_digits(property)
	today = aging_date(property)
	currency = home_currency(property)
	accounts = []
	for a in frappe.get_all(
			"City Ledger Account", filters={"property": property, "disabled": 0},
			fields=["name", "company", "credit_limit"], limit_page_length=0):
		pos = _account_position(a.name)
		# aging's own figures: money paid ahead comes off the oldest bills
		bills = [Bill(amt, days_overdue(r, today), bool(r["disputed"]))
		         for r, amt in _netted(pos["open_items"], pos["unapplied_credit"], d)]
		if not any(b.disputed or b.days_late > 0 for b in bills):
			continue
		accounts.append(Account(
			name=a.name, company=a.company, currency=currency, bills=bills,
			# on an account 0 means no limit (kamra.credit)
			credit_limit=float(a.credit_limit or 0) or None,
			# counted as kamra.credit does: billed and owed, plus stays in house
			exposure=round(pos["total_debit"] - pos["total_credit"]
			               + in_house_exposure(a.company, property), d),
			paid_days_late=_paid_days_late(a.name, pos["open_items"], d)))
	out = rank_accounts(accounts, d)
	names = dict(frappe.get_all(
		"Corporate Account", filters={"name": ("in", [a.company for a in accounts] or [""])},
		fields=["name", "company_name"], as_list=True))
	for r in out["ranked"] + out["disputed"]:
		r["company_name"] = names.get(r["company"]) or r["company"]
	for r in out["ranked"]:
		r["reason"] = _chase_reason(property, r)
	return {"property": property, "currency": currency, "as_of": str(today), **out}


def _summary(property: str, rows: list[dict]) -> dict:
	"""The finance team's top line: what is still to bill, what is billed and
	pending (and overdue), what came in this month, what guests who left
	still owe, and the advances held for guests not yet in."""
	from frappe.utils import get_first_day
	bd = get_business_date(property)
	d = calc_digits(property)
	received = frappe.db.sql(
		"""SELECT COALESCE(SUM(credit - debit), 0) FROM `tabCity Ledger Entry`
		   WHERE property = %s AND kind = 'Payment' AND posting_date >= %s""",
		(property, get_first_day(bd)))[0][0]
	held = frappe.db.sql(
		"""SELECT COALESCE(SUM(credit - debit), 0) FROM `tabFolio Ledger Entry`
		   WHERE property = %s AND ledger = 'Deposit'""", property)[0][0]
	return {
		"to_bill": round(sum(r["unbilled"] for r in rows), d),
		"billed_pending": round(sum(max(float(r.get("balance") or 0), 0) for r in rows), d),
		"overdue": round(sum(float(r.get("overdue") or 0) for r in rows), d),
		"received_this_month": round(float(received or 0), d),
		"deposits_held": round(float(held or 0), d),
		"guests_owing": guests_owing(property),
	}


@frappe.whitelist()
@require_roles("Finance", "Front Desk", "Hotel Admin", "Night Auditor", "Kamra Agent")
def guests_owing(property: str) -> list[dict]:
	"""Guest bills still owed after the stay ended: departed, no-show or
	cancelled with a balance (a no-show fee, a bill left open)."""
	d = calc_digits(property)
	rows = frappe.db.sql(
		"""SELECT f.name AS folio, f.guest_name, f.balance, r.name AS reservation,
		          r.status, r.check_in_date, r.check_out_date
		   FROM `tabFolio` f JOIN `tabReservation` r ON r.name = f.reservation
		   WHERE f.property = %s AND f.folio_type = 'Guest' AND f.balance > %s
		     AND r.status IN ('Checked Out', 'No Show', 'Cancelled')
		   ORDER BY r.check_in_date""", (property, cent_tol(0.005, d)), as_dict=True)
	return [{**r, "balance": round(float(r.balance), d),
	         "check_in_date": str(r.check_in_date),
	         "check_out_date": str(r.check_out_date)} for r in rows]


@frappe.whitelist(methods=["POST"])
@require_perm("City Ledger Account", "manage_accounts")
def save_ar_account(property: str, company: str | None = None,
                    account_number: str | None = None,
                    credit_limit: float | None = None,
                    use_default_credit_days: int | None = None,
                    credit_days: int | None = None, billing_address: str | None = None,
                    restricted: int | None = None, restricted_reason: str | None = None,
                    account: str | None = None, idempotency_key: str | None = None,
                    travel_agent: int | None = None):
	"""Open a company's AR account at a property, or edit it (`account`).
	One open account per company per property - checkout bills into it.
	The account number is the company's reference on statements and must
	be unique at the property. Opening an account puts the company on
	credit (Corporate Account.credit_allowed), since that is what it is for.

	On an edit, a field left out (None) keeps its value; an empty string
	clears it. A create retried with the same `idempotency_key` returns the
	account it opened instead of failing."""
	assert_property_access(property)
	key = (idempotency_key or "").strip()[:140] or None
	if account:
		doc = _account(account)
		company = company or doc.company
		if doc.property != property or doc.company != company:
			frappe.throw(_("An account's property and company can't change."))
	else:
		if not company:
			frappe.throw(_("Pick the company to open an account for."))
		if key:
			first = frappe.db.get_value(
				"City Ledger Account", {"idempotency_key": key},
				["name", "account_number", "company", "property"], as_dict=True)
			if first:
				if (first.company, first.property) != (company, property):
					frappe.throw(_("This key already opened another account ({0}).").format(
						first.name))
				return {"account": first.name, "account_number": first.account_number,
				        "idempotent_replay": True}
		existing = frappe.db.get_value(
			"City Ledger Account",
			{"property": property, "company": company, "disabled": 0}, "name")
		if existing:
			frappe.throw(_("{0} already has an account here ({1}).").format(
				company, existing))
		doc = frappe.get_doc({"doctype": "City Ledger Account",
		                      "property": property, "company": company,
		                      "balance": 0, "credit_limit": 0,
		                      "use_default_credit_days": 1, "credit_days": 0,
		                      "restricted": 0, "idempotency_key": key})
	if not frappe.db.exists("Corporate Account", company):
		frappe.throw(_("Company {0} not found.").format(company))

	def given(value, current):
		return current if value is None else value

	number = (given(account_number, doc.get("account_number")) or "").strip() \
		or f"AR-{company[:20]}"
	limit = float(given(credit_limit, doc.get("credit_limit")) or 0)
	days = int(given(credit_days, doc.get("credit_days")) or 0)
	is_restricted = 1 if int(given(restricted, doc.get("restricted")) or 0) else 0
	reason = (given(restricted_reason, doc.get("restricted_reason")) or "").strip()
	if is_restricted and not reason:
		frappe.throw(_("Say why the account is restricted - it shows to "
		               "whoever tries to bill it."))
	if limit < 0 or days < 0:
		frappe.throw(_("Credit limit and credit days can't be negative."))
	clash = frappe.db.get_value(
		"City Ledger Account",
		{"property": property, "account_number": number,
		 "name": ("!=", account or "")}, "name")
	if clash:
		frappe.throw(_("Account number {0} is already used at this "
		               "property.").format(number))
	doc.update({
		"account_number": number,
		"credit_limit": limit,
		"use_default_credit_days": 1 if int(given(use_default_credit_days,
		                                          doc.get("use_default_credit_days")) or 0) else 0,
		"credit_days": days,
		"billing_address": (given(billing_address, doc.get("billing_address")) or "").strip() or None,
		"restricted": is_restricted,
		"restricted_reason": reason or None,
	})
	doc.save(ignore_permissions=True)
	if not frappe.db.get_value("Corporate Account", company, "credit_allowed"):
		frappe.db.set_value("Corporate Account", company, "credit_allowed", 1)
	if travel_agent is not None:
		# the flag lives on the company, so every property's AR shows it alike
		frappe.db.set_value("Corporate Account", company, "travel_agent",
		                    1 if int(travel_agent) else 0)
	from kamra.localization import amount_text
	from kamra.savings import log_action
	log_action("save_ar_account", "City Ledger Account", doc.name, property,
	           rationale=f"{company} · {number} · limit {amount_text(property, doc.credit_limit)}"
	                     + (f" · restricted: {doc.restricted_reason}"
	                        if doc.restricted else ""))
	return {"account": doc.name, "account_number": doc.account_number}


def _lines(lines) -> list[dict]:
	if isinstance(lines, str):
		lines = json.loads(lines or "[]")
	out = []
	for ln in lines or []:
		ln = ln or {}
		qty = float(ln.get("qty") or 1)
		if qty <= 0 or qty != int(qty):
			frappe.throw(_("Quantity must be a whole number above zero."))
		out.append({
			"charge_type": ln.get("charge_type") or "Misc",
			"description": (ln.get("description") or "").strip(),
			"rate": ln.get("amount"),
			"qty": int(qty),
			"gst_rate": float(ln.get("gst_rate") or 0),
		})
	if not out:
		frappe.throw(_("Add at least one line to the invoice."))
	return out


@frappe.whitelist(methods=["POST"])
@require_perm("City Ledger Account", "settle_account")
def create_ar_invoice(account: str, lines, reference: str | None = None,
                      credit_override_reason: str | None = None):
	"""Bill a company directly, without a stay. `lines` is
	[{charge_type, description, amount, qty, gst_rate}]: amount is the unit
	price before tax, the tax rate must be one of the property's, and F&B or
	alcohol lines take the hotel's own rate whatever is sent. Credit control
	runs as at checkout. Returns the invoice number and the account's new
	balance."""
	from kamra.api import _check_charge_amount_and_tax, _refuse_opening_balance, _resolve_charge_gst
	from kamra.folio import _recalculate, close_folio
	from kamra.ledger import CHARGE_TYPE_TO_CODE, code_for_charge_type, save_folio, transfer_to_city_ledger

	acc = _account(account)
	assert_billable(account)
	rows = _lines(lines)
	bd = get_business_date(acc.property)
	company_name = frappe.db.get_value(
		"Corporate Account", acc.company, "company_name") or acc.company
	folio = frappe.get_doc({
		"doctype": "Folio",
		"property": acc.property,
		"guest_name": company_name,
		"folio_type": "Account",
		"status": "Open",
		"opened_on": now_datetime(),
	})
	for r in rows:
		if r["charge_type"] not in CHARGE_TYPE_TO_CODE \
				or r["charge_type"] in ("Discount", "Allowance"):
			frappe.throw(_("{0} can't be billed on an invoice.").format(
				r["charge_type"]))
		_refuse_opening_balance(r["charge_type"])
		if not r["description"]:
			frappe.throw(_("Every line needs a description."))
		_check_charge_amount_and_tax(acc.property, r["rate"], r["gst_rate"])
		rate = float(r["rate"])
		folio.append("charges", {
			"posting_date": bd,
			"charge_type": r["charge_type"],
			"transaction_code": code_for_charge_type(r["charge_type"]),
			"description": r["description"][:140],
			"qty": r["qty"],
			"rate": rate,
			"amount": round(rate * r["qty"], calc_digits(acc.property)),
			"gst_rate": _resolve_charge_gst(acc.property, r["charge_type"],
			                                r["description"], 0, r["gst_rate"]),
		})
	_recalculate(folio)
	save_folio(folio)
	out = transfer_to_city_ledger(
		folio.name, acc.company, credit_override_reason=credit_override_reason,
		account=account)
	invoice = close_folio(folio.name)
	ref = (reference or "").strip()[:140] or None
	frappe.db.set_value(
		"City Ledger Entry", {"folio": folio.name, "kind": "Invoice"},
		"reference", ref or folio.name)
	from kamra.localization import amount_text
	from kamra.savings import log_action
	log_action("create_ar_invoice", "Folio", folio.name, acc.property,
	           rationale=f"{acc.company}: invoice {invoice} for "
	                     f"{amount_text(acc.property, folio.grand_total)}" + (f" · {ref}" if ref else ""))
	return {"account": account, "folio": folio.name, "invoice_number": invoice,
	        "total": folio.grand_total, "tax": folio.tax_total,
	        "balance": out["balance"], "credit": out.get("credit")}


@frappe.whitelist()
@require_perm("City Ledger Account", "view_account")
def ar_invoice(folio: str):
	"""One AR bill's lines and totals, whether it came from a stay or was
	raised on the account - what the invoice drawer shows and prints."""
	doc = frappe.get_doc("Folio", folio)
	assert_property_access(doc.property)
	return {
		"folio": doc.name,
		"folio_type": doc.folio_type,
		"reservation": doc.reservation,
		"guest_name": doc.guest_name,
		"invoice_number": doc.invoice_number,
		"status": doc.status,
		"closed_on": str(doc.closed_on or "") or None,
		"charges_total": doc.charges_total,
		"tax_total": doc.tax_total,
		"grand_total": doc.grand_total,
		"lines": [{"posting_date": str(c.posting_date), "charge_type": c.charge_type,
		           "transaction_code": c.transaction_code,
		           "description": c.description, "qty": c.qty, "rate": c.rate,
		           "amount": c.amount, "gst_rate": c.gst_rate,
		           "gst_amount": c.gst_amount, "total": c.total}
		          for c in doc.charges],
	}


@frappe.whitelist(methods=["POST"])
@require_perm("City Ledger Account", "manage_accounts")
def transfer_ar_invoice(account: str, folio: str, to_account: str,
                        reason: str | None = None):
	"""Move what is still owed on one bill to another company's account at
	the same property. What was already paid stays with the first account;
	the bill keeps its invoice number and invoice date, so it ages from when
	it was really raised. Credit control on the receiving company is not
	re-run - finance is choosing who pays."""
	from kamra.ledger import due_date_for, locked_account_figures
	if account == to_account:
		frappe.throw(_("Pick a different account to transfer to."))
	# lock both accounts (fixed order) so two transfers of one bill can't
	# both read the same amount owed and move it twice. The figures are a
	# locking read: a plain sum would still show the balance from before
	# the wait.
	for name in sorted((account, to_account)):
		frappe.db.get_value("City Ledger Account", name, "name", for_update=True)
	src, dst = _account(account), _account(to_account)
	if src.property != dst.property:
		frappe.throw(_("Both accounts must be at the same property."))
	assert_billable(to_account)
	item = next((r for r in locked_account_figures(account)["open_items"]
	             if r["folio"] == folio), None)
	d = calc_digits(src.property)
	amount = round(float(item["outstanding"]) if item else 0, d)
	if amount <= cent_tol(0.005, d):
		frappe.throw(_("Nothing is owed on that bill on this account."))
	note = (reason or "").strip()[:140]
	bd = get_business_date(src.property)
	common = {"doctype": "City Ledger Entry", "property": src.property,
	          "folio": folio, "invoice_number": item["invoice_number"]}
	frappe.get_doc({**common, "account": account, "posting_date": bd,
	                "kind": "Adjustment", "debit": 0, "credit": amount,
	                "reference": f"Transferred to {dst.company}"[:140],
	                "notes": note or None}).insert(ignore_permissions=True)
	# both legs post today (the books see the move when it happened); the
	# bill ages from its original date, kept in invoice_date
	frappe.get_doc({**common, "account": to_account,
	                "posting_date": bd, "invoice_date": item["invoice_date"],
	                "kind": "Invoice",
	                "due_date": due_date_for(to_account, item["invoice_date"]),
	                "debit": amount, "credit": 0,
	                "reference": f"Transferred from {src.company}"[:140],
	                "notes": note or None}).insert(ignore_permissions=True)
	src.balance = float(src.balance or 0) - amount
	src.save(ignore_permissions=True)
	dst.balance = float(dst.balance or 0) + amount
	dst.save(ignore_permissions=True)
	from kamra.ledger import apply_unapplied_credit
	apply_unapplied_credit(to_account, only_folio=folio)
	from kamra.localization import amount_text
	from kamra.savings import log_action
	log_action("transfer_ar_invoice", "Folio", folio, src.property,
	           rationale=f"{amount_text(src.property, amount)} of {item['invoice_number'] or folio} "
	                     f"from {src.company} to {dst.company}"
	                     + (f" · {note}" if note else ""))
	return {"folio": folio, "amount": amount,
	        "from_balance": src.balance, "to_balance": dst.balance}


# ── Bad-debt write-off (#522) ────────────────────────────────────────────────
# A bill already on a company's account that will not be paid comes off as
# bad debt. Same approval rules as an allowance (kamra.api): above the
# property's allowance line, or with a supervisor reason code, it waits as
# an Allowance Request (kind Write Off) until a manager approves it with
# their PIN. AI agents only ever ask.

WRITE_OFF_CODE = ("9110", "Bad Debt Write-off")


def _write_off_code() -> str:
	code, desc = WRITE_OFF_CODE
	if not frappe.db.exists("Transaction Code", code):
		frappe.get_doc({"doctype": "Transaction Code", "code": code,
		                "description": desc, "txn_type": "Adjustment",
		                "revenue_group": "Adjustment", "subgroup": "Bad Debt",
		                }).insert(ignore_permissions=True)
	return code


def _open_bill(account: str, folio: str) -> dict:
	"""The bill as it stands now, from a locking read (the caller holds the
	account)."""
	from kamra.ledger import account_digits, locked_account_figures
	item = next((r for r in locked_account_figures(account)["open_items"]
	             if r["folio"] == folio), None)
	if not item or item["outstanding"] <= cent_tol(0.005, account_digits(account)):
		frappe.throw(_("Nothing is owed on that bill on this account."))
	return item


def post_write_off(account: str, folio: str, amount: float, text: str,
                   approver: str | None = None) -> str:
	"""The one write-off writer: a Write Off entry on the account (the bill
	and aging drop by it) and the AR credit on the books, coded to bad debt.
	Returns the City Ledger Entry."""
	from kamra.ledger import _lock_account, _sync_account_balance, write_ledger_entry
	from kamra.localization import money_text
	_lock_account(account)
	acc = frappe.get_doc("City Ledger Account", account)
	item = _open_bill(account, folio)
	d = calc_digits(acc.property)
	amount = round(float(amount), d)
	if amount > item["outstanding"] + cent_tol(0.005, d):
		frappe.throw(_("The bill owes {0} now - a write-off can't be more.").format(
			money_text(acc.property, item["outstanding"])))
	entry = frappe.get_doc({
		"doctype": "City Ledger Entry", "account": account,
		"property": acc.property, "posting_date": get_business_date(acc.property),
		"kind": "Write Off", "folio": folio,
		"invoice_number": item["invoice_number"], "debit": 0, "credit": amount,
		"reference": "Bad debt", "notes": text[:500],
	}).insert(ignore_permissions=True)
	# not sourced to the City Ledger Entry: those AR credits count as the
	# company's payments (city_ledger_open_folios); this lowers what is billed
	write_ledger_entry(
		property=acc.property, folio=folio, ledger="AR", credit=amount,
		description=f"Bad debt written off {acc.company} · {entry.name}",
		transaction_code=_write_off_code(),
		source_doctype="Folio", source_name=folio)
	_sync_account_balance(account)
	from kamra.savings import log_action
	log_action("ar_write_off", "Folio", folio, acc.property,
	           rationale=f"Wrote off {money_text(acc.property, amount)} of "
	                     f"{item['invoice_number'] or folio} ({acc.company}): {text}",
	           approver=approver)
	return entry.name


@frappe.whitelist(methods=["POST"])
@require_roles("Finance", "Hotel Admin", "Kamra Agent")
def write_off_ar_bill(account: str, folio: str, amount: float,
                      reason: str = "", reason_code: str | None = None,
                      pin: str | None = None):
	"""Write off part or all of what a bill still owes on a company's account
	as bad debt, with a reason (an Adjust reason code and/or a note).

	Above the property's allowance approval line (or with a supervisor
	reason code) it becomes a pending request ({"pending": True, ...}) that a
	manager approves with their PIN (kamra.api.decide_allowance), unless the
	caller is that manager. An AI agent's write-off always waits."""
	from frappe.utils import flt

	from kamra.api import (_allowance_needs_approval, _allowance_reason,
	                       _may_approve_allowance)
	from kamra.authz import require_cashier_pin, verify_supervisor
	from kamra.credit import _is_agent
	from kamra.ledger import _lock_account
	from kamra.localization import money_text
	_lock_account(account)
	acc = _account(account)
	d = calc_digits(acc.property)
	amount = round(abs(flt(amount)), d)
	if not amount:
		frappe.throw(_("Enter the amount to write off."))
	item = _open_bill(account, folio)
	if amount > item["outstanding"] + cent_tol(0.005, d):
		frappe.throw(_("The bill owes {0} - a write-off can't be more.").format(
			money_text(acc.property, item["outstanding"])))
	text = _allowance_reason(reason_code, reason)
	agent = _is_agent()
	if agent or _allowance_needs_approval(acc.property, amount, reason_code):
		from kamra.approval_hook import handler
		if agent or not _may_approve_allowance(acc.property) or handler(acc.property, "allowance"):
			from kamra.api import agent_channel
			req = frappe.get_doc({
				"doctype": "Allowance Request", "kind": "Write Off",
				"property": acc.property, "folio": folio,
				"city_ledger_account": account,
				"reservation": frappe.db.get_value("Folio", folio, "reservation"),
				"amount": amount, "reason_code": reason_code or None,
				"reason": text, "status": "Pending",
				"requested_by": frappe.session.user,
				"requested_on": now_datetime(),
				"channel": agent_channel() or "Desk",
			}).insert(ignore_permissions=True)
			from kamra.webhooks import emit_approval
			emit_approval("approval.requested", req)
			from kamra.savings import log_action
			log_action("ar_write_off_requested", "Folio", folio, acc.property,
			           rationale=f"Asked to write off {money_text(acc.property, amount)} "
			                     f"({acc.company}): {text}",
			           channel=agent_channel() or "Desk", approval_status="Pending")
			return {"ok": True, "pending": True, "request": req.name}
		approver = verify_supervisor(acc.property, frappe.session.user, pin)
		entry = post_write_off(account, folio, amount, text, approver)
		return {"ok": True, "entry": entry, "approved_by": approver}
	require_cashier_pin(acc.property, pin)
	return {"ok": True, "entry": post_write_off(account, folio, amount, text)}


# ── Tax withheld by the payer (#521) ─────────────────────────────────────────
# A company often pays a bill less tax it withholds (TDS in India) and sends
# a certificate later. The withheld part clears the bill like the payment
# does - an Adjustment entry on the account and an AR credit coded 9120 -
# and sits as a Tax Withheld record, the receivable from the tax
# authority, until its certificate is in. The country pack names the taxes
# (kamra.localization.withholding_taxes).

WITHHOLDING_CODE = ("9120", "Tax Withheld by Payer")


def _withholding_code() -> str:
	code, desc = WITHHOLDING_CODE
	if not frappe.db.exists("Transaction Code", code):
		frappe.get_doc({"doctype": "Transaction Code", "code": code,
		                "description": desc, "txn_type": "Payment",
		                "revenue_group": "Payment", "subgroup": "Tax Withheld",
		                }).insert(ignore_permissions=True)
	return code


def property_withholding_taxes(property: str) -> list[dict]:
	from kamra.localization import pack_for, withholding_taxes
	return withholding_taxes(pack_for(property))


def withholding_plan(acc, withholdings) -> list[dict]:
	"""Check what the company says it withheld, per bill, against the bills
	(a locking read: the caller holds the account) and the country's taxes.
	Returns [{folio, invoice_number, amount, tax, tax_label, rate,
	certificate_number, certificate_period}]."""
	from kamra.ledger import locked_account_figures
	if isinstance(withholdings, str):
		withholdings = json.loads(withholdings or "[]")
	if not withholdings:
		return []
	taxes = {t["code"]: t for t in property_withholding_taxes(acc.property)}
	bills = {r["folio"]: r for r in locked_account_figures(acc.name)["open_items"]}
	out, per_folio = [], {}
	d = calc_digits(acc.property)
	tol = cent_tol(0.005, d)
	for w in withholdings:
		w = w or {}
		folio, amt = w.get("folio"), round(float(w.get("amount") or 0), d)
		if not amt:
			continue
		if amt < 0:
			frappe.throw(_("Tax withheld must be a positive amount."))
		bill = bills.get(folio)
		if not bill or bill["outstanding"] <= tol:
			frappe.throw(_("{0} has nothing open on this account.").format(folio))
		tax = taxes.get(w.get("tax") or (next(iter(taxes)) if len(taxes) == 1 else None))
		if not tax:
			frappe.throw(_("Pick the tax that was withheld ({0}).").format(
				", ".join(taxes)))
		rate = w.get("rate")
		if rate not in (None, "") and tax["rates"] and float(rate) not in [
				float(r) for r in tax["rates"]]:
			frappe.throw(_("{0} is withheld at {1}%.").format(
				tax["label"], ", ".join(f"{float(r):g}" for r in tax["rates"])))
		per_folio[folio] = round(per_folio.get(folio, 0.0) + amt, d)
		if per_folio[folio] > bill["outstanding"] + tol:
			frappe.throw(_("Tax withheld on {0} is more than it owes.").format(
				bill["invoice_number"] or folio))
		out.append({"folio": folio, "invoice_number": bill["invoice_number"],
		            "amount": amt, "tax": tax["code"], "tax_label": tax["label"],
		            "rate": float(rate) if rate not in (None, "") else None,
		            "certificate_number": (w.get("certificate_number") or "").strip()[:140] or None,
		            "certificate_period": (w.get("certificate_period") or "").strip()[:140] or None})
	return out


def post_withholdings(acc, payment: str, held: list[dict], received: str) -> list[dict]:
	"""Clear each withheld amount off its bill and record it as Tax Withheld.
	Called by kamra.ledger._post_company_payment under the account lock."""
	from kamra.ledger import write_ledger_entry
	bd = get_business_date(acc.property)
	code = _withholding_code()
	out = []
	for h in held:
		entry = frappe.get_doc({
			"doctype": "City Ledger Entry", "account": acc.name,
			"property": acc.property, "posting_date": bd, "kind": "Adjustment",
			"folio": h["folio"], "invoice_number": h["invoice_number"],
			"debit": 0, "credit": h["amount"],
			"reference": f"{h['tax_label']} withheld"[:140],
			"notes": f"Withheld from {payment}",
		}).insert(ignore_permissions=True)
		# sourced to the folio, not the payment entry: the AR credits of a
		# payment entry are what the company paid (city_ledger_open_folios)
		write_ledger_entry(
			property=acc.property, folio=h["folio"], ledger="AR", credit=h["amount"],
			description=f"{h['tax_label']} withheld by {acc.company} · {entry.name}",
			transaction_code=code, source_doctype="Folio", source_name=h["folio"])
		doc = frappe.get_doc({
			"doctype": "Tax Withheld", "property": acc.property,
			"account": acc.name, "company": acc.company, "folio": h["folio"],
			"invoice_number": h["invoice_number"], "payment": payment,
			"entry": entry.name, "tax_code": h["tax"], "tax_label": h["tax_label"],
			"rate": h["rate"], "amount": h["amount"], "withheld_on": received,
			"certificate_number": h["certificate_number"],
			"certificate_period": h["certificate_period"],
			"status": "Certificate Received" if h["certificate_number"] else "Awaiting Certificate",
			"certificate_received_on": bd if h["certificate_number"] else None,
		})
		doc.flags.kamra_withholding = True
		doc.insert(ignore_permissions=True)
		out.append({**h, "name": doc.name})
	return out


def reverse_withholdings(acc, payment: str, why: str) -> list[str]:
	"""A reversed company payment brings back the tax withheld from it: the
	bill owes that part again and the Tax Withheld record is Reversed."""
	from kamra.ledger import write_ledger_entry
	done = []
	for w in frappe.get_all("Tax Withheld", fields=["name", "folio", "amount", "entry",
	                                                 "tax_label", "invoice_number"],
	                        filters={"payment": payment, "status": ("!=", "Reversed")}):
		frappe.get_doc({
			"doctype": "City Ledger Entry", "account": acc.name,
			"property": acc.property, "posting_date": get_business_date(acc.property),
			"kind": "Adjustment", "folio": w.folio, "invoice_number": w.invoice_number,
			"debit": w.amount, "credit": 0, "reverses": w.entry,
			"reference": f"{w.tax_label} withheld, reversed"[:140],
			"notes": f"Payment {payment} reversed: {why}"[:500],
		}).insert(ignore_permissions=True)
		write_ledger_entry(
			property=acc.property, folio=w.folio, ledger="AR", debit=w.amount,
			description=f"{w.tax_label} withheld, reversed · {payment}",
			transaction_code=_withholding_code(),
			source_doctype="Folio", source_name=w.folio)
		frappe.db.set_value("Tax Withheld", w.name, "status", "Reversed")
		done.append(w.name)
	return done


@frappe.whitelist(methods=["POST"])
@require_roles("Finance", "Hotel Admin")
def record_withholding_certificate(tax_withheld: str, certificate_number: str,
                                   certificate_period: str | None = None,
                                   received_on: str | None = None):
	"""The payer's certificate for tax it withheld came in: keep its number
	and period. The amount stays as recorded."""
	doc = frappe.get_doc("Tax Withheld", tax_withheld)
	assert_property_access(doc.property)
	if doc.status == "Reversed":
		frappe.throw(_("The payment this was withheld from was reversed."))
	number = (certificate_number or "").strip()
	if not number:
		frappe.throw(_("Enter the certificate number."))
	doc.update({"certificate_number": number[:140],
	            "certificate_period": (certificate_period or "").strip()[:140] or None,
	            "certificate_received_on": received_on or get_business_date(doc.property),
	            "status": "Certificate Received"})
	doc.save(ignore_permissions=True)
	from kamra.localization import amount_text
	from kamra.savings import log_action
	log_action("withholding_certificate", "Tax Withheld", doc.name, doc.property,
	           rationale=f"{doc.company}: {doc.tax_label} {amount_text(doc.property, doc.amount)} on "
	                     f"{doc.invoice_number or doc.folio}, certificate {number}")
	return {"name": doc.name, "status": doc.status}


@frappe.whitelist()
@require_roles("Finance", "Hotel Admin", "Kamra Agent")
def withheld_tax(property: str, status: str | None = "Awaiting Certificate",
                 account: str | None = None):
	"""Tax companies withheld from their payments: by default the amounts
	still waiting for a certificate, oldest first, with totals per tax."""
	assert_property_access(property)
	filters = {"property": property}
	if status:
		filters["status"] = status
	if account:
		filters["account"] = account
	rows = frappe.get_all(
		"Tax Withheld", filters=filters, order_by="withheld_on asc, creation asc",
		fields=["name", "account", "company", "folio", "invoice_number", "payment",
		        "tax_code", "tax_label", "rate", "amount", "withheld_on", "status",
		        "certificate_number", "certificate_period", "certificate_received_on"],
		limit_page_length=500)
	totals: dict[str, float] = {}
	d = calc_digits(property)
	for r in rows:
		r["amount"] = float(r["amount"] or 0)
		totals[r["tax_label"]] = round(totals.get(r["tax_label"], 0.0) + r["amount"], d)
		r["withheld_on"] = str(r["withheld_on"]) if r["withheld_on"] else None
	return {"rows": rows, "totals": totals,
	        "total": round(sum(r["amount"] for r in rows), d),
	        "taxes": property_withholding_taxes(property)}
