# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

"""Moving money between the bills of a stay or group.

A payment moves as itself: the row is re-parented, so its name, date, method,
the refund that points at it and the till's record of it all stay true. Its
postings on the folio ledger are reversed on the old bill and posted on the
new one. The till and the day's takings do not change.

Some money carries more with it:
- a security deposit stays a security deposit, still held for its stay
  (kamra.deposit.held_on), and takes the damage it paid with it; on another
  room's bill it becomes that room's deposit;
- money billed to a company account takes the account's open bill with it;
- an advance takes the booking's "advance paid" with it.
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import flt

VOID_PREFIX = "VOID:"
COMPANY_PREFIXES = ("city-ledger:", "city-ledger-back:")


def _voided(doc) -> set:
	"""Payments, and the voids that took them back: together they are nothing."""
	out = set()
	for p in doc.payments:
		if p.get("refund_of") and (p.reference or "").startswith(VOID_PREFIX):
			out |= {p.name, p.refund_of}
	return out


def _company_account(p) -> str | None:
	ref = p.reference or ""
	if p.mode == "Company Credit" and ref.startswith(COMPANY_PREFIXES):
		return ref.split(":", 1)[1]
	return None


def _in_deposit_ledger(doc, names: list[str]) -> set:
	"""Which of these payment rows still hold something in the Deposit ledger."""
	if not names:
		return set()
	rows = frappe.db.sql(
		"""SELECT source_name FROM `tabFolio Ledger Entry`
		   WHERE folio = %(folio)s AND ledger = 'Deposit'
		     AND source_doctype = 'Folio Payment' AND source_name IN %(names)s
		   GROUP BY source_name HAVING ABS(SUM(credit - debit)) > 0.000001""",
		{"folio": doc.name, "names": names})
	return {r[0] for r in rows}


def _deposit_refunds(doc) -> set:
	"""Refunds that gave back part of a security deposit."""
	from kamra.deposit import REFUND_REASON
	return _in_deposit_ledger(doc, [
		p.name for p in doc.payments
		if p.payment_kind == "Refund" and (p.get("deposit_reservation")
		                                   or (p.reference or "").startswith(REFUND_REASON))])


def _owner(doc, p) -> str | None:
	"""The stay whose security deposit this line is."""
	return p.get("deposit_reservation") \
		or (doc.reservation if (doc.folio_type or "Guest") == "Guest" else None)


def groups(doc) -> dict[str, str | None]:
	"""{payment row: the group it moves with, or None when it stays}. The rows
	of one group only ever move together: a payment and its refunds, all of one
	stay's deposit money, all the money billed to a company account."""
	voided = _voided(doc)
	by_name = {p.name: p for p in doc.payments}
	deposit_refunds = _deposit_refunds(doc)
	billed = round(sum(flt(p.amount) for p in doc.payments if _company_account(p)), 6)
	out = {}
	for p in doc.payments:
		root = by_name.get(p.get("refund_of")) or p
		if p.name in voided:
			key = None
		elif _company_account(p):
			# billed and brought back again is nothing to move
			key = "company" if billed else None
		elif root.payment_kind == "Security Deposit" or p.name in deposit_refunds:
			key = f"deposit:{_owner(doc, root) or ''}"
		else:
			key = f"row:{root.name}"
		out[p.name] = key
	return out


def expand(doc, picked: list[str]) -> list:
	"""The payment rows that go when `picked` are moved off a loaded folio."""
	keys = groups(doc)
	for name in picked:
		if name not in keys:
			frappe.throw(_("Payment {0} not found on {1}.").format(name, doc.name))
		if keys[name] is None:
			frappe.throw(_("A voided or reversed payment stays on the bill it was posted to."))
	wanted = {keys[name] for name in picked}
	return [p for p in doc.payments if keys[p.name] in wanted]


def damage_lines(src, payments: list) -> list:
	"""The damage charges on `src` that a moving deposit paid: they go with it."""
	from kamra.deposit import WITHHOLD_PREFIX, _used_on
	from kamra.folio import voided_rows
	stays = set()
	for p in payments:
		stay = _owner(src, p) if p.payment_kind == "Security Deposit" else None
		name = stay and frappe.db.get_value("Security Deposit", {"reservation": stay})
		if name and _used_on(src.name, name) > 0:
			stays.add(stay)
	voided = voided_rows(src)
	return [c for c in src.charges
	        if (c.description or "").startswith(WITHHOLD_PREFIX)
	        and (c.get("reservation") or src.reservation) in stays
	        and not c.get("reversal_of") and not voided.get(c.name)]


def move(src, dst, payments: list) -> None:
	"""Take payment rows (whole groups, see expand) off one open folio and put
	them on another, ledger and all. The caller decides whose bill they may
	move to, moves damage_lines(src, payments) after them, and reloads both
	folios before writing to them again."""
	from kamra.folio import _recalculate
	from kamra.ledger import transfer_advances_to_guest

	keys = groups(src)
	company = [p for p in payments if keys[p.name] == "company"]
	deposits: dict[str, list] = {}
	for p in payments:
		if (keys[p.name] or "").startswith("deposit:"):
			deposits.setdefault(keys[p.name].split(":", 1)[1], []).append(p)
	advance = _advance_net(src, payments)
	if company:
		_move_company_bill(src, dst, company)
	damage = damage_lines(src, payments)
	lifted = [_lift_deposit(src, dst, stay or None, rows, damage)
	          for stay, rows in deposits.items()]
	owners = {p.name: d.stay for d in lifted for p in d.rows}

	last = max((p.idx for p in dst.payments), default=0)
	for i, p in enumerate(payments, 1):
		values = {"parent": dst.name, "idx": last + i}
		if owners.get(p.name):
			values["deposit_reservation"] = owners[p.name]
		frappe.db.set_value("Folio Payment", p.name, values, update_modified=False)
		_move_ledger(src, dst, p.name)
	for name in (src.name, dst.name):
		doc = frappe.get_doc("Folio", name)
		_recalculate(doc)
		doc.save(ignore_permissions=True)

	for d in lifted:
		_land_deposit(dst, d)
	_move_advance_paid(src, dst, advance)
	if any(p.payment_kind == "Advance" for p in payments) and dst.reservation \
			and frappe.db.get_value("Reservation", dst.reservation, "status") == "Checked In":
		transfer_advances_to_guest(dst.reservation)


def _lift_deposit(src, dst, stay: str | None, rows: list, damage: list):
	"""Take one stay's deposit off `src`: what it paid there is undone, and on
	another room's bill it leaves that stay's record. Says whose it is next and
	what has to be written once the lines are on `dst`."""
	collected = sum(flt(p.amount) for p in rows if p.payment_kind == "Security Deposit")
	refunded = -sum(flt(p.amount) for p in rows if p.payment_kind == "Refund")
	new = stay
	if (dst.folio_type or "Guest") != "Group" and dst.reservation:
		new = dst.reservation
	name = stay and frappe.db.get_value("Security Deposit", {"reservation": stay})
	paid_damage = 0.0
	if name:
		dep = frappe.get_doc("Security Deposit", name)
		legs = _legs(src.name, "Security Deposit", name)
		used = -sum(leg.net for leg in legs if leg.ledger == "Deposit")
		for leg in legs:
			_post(src, leg.ledger, -leg.net, f"TRANSFER: to {dst.name}", leg, name)
		paid_damage = max(0.0, min(used, sum(
			flt(c.amount) for c in damage
			if (c.get("reservation") or src.reservation) == stay)))
		# what had paid the bill, not damage, is held again
		dep.withheld_amount = flt(dep.withheld_amount) - (used - paid_damage)
		if new != stay:
			dep.collected_amount = flt(dep.collected_amount) - collected
			dep.refunded_amount = flt(dep.refunded_amount) - refunded
			dep.withheld_amount = flt(dep.withheld_amount) - paid_damage
		_save_deposit(dep)
	return frappe._dict(
		stay=new, rows=rows, collected=collected, refunded=refunded, damage=paid_damage,
		# another stay, or one that had no record: the money is new to it
		new_to_stay=bool(new) and (new != stay or not name))


def _land_deposit(dst, d) -> None:
	"""Write the deposit into the record of the stay that now holds it."""
	from kamra.deposit import _transfer_to_guest, ensure_deposit_for_reservation
	if not d.stay:
		return
	name = frappe.db.get_value("Security Deposit", {"reservation": d.stay})
	if d.new_to_stay:
		name = ensure_deposit_for_reservation(d.stay, d.collected)
	if not name:
		return
	dep = frappe.get_doc("Security Deposit", name)
	if d.new_to_stay:
		dep.collected_amount = flt(dep.collected_amount) + d.collected
		dep.refunded_amount = flt(dep.refunded_amount) + d.refunded
		dep.withheld_amount = flt(dep.withheld_amount) + d.damage
	if d.damage:
		_transfer_to_guest(frappe.get_doc("Reservation", d.stay), dst.name, dep, d.damage,
		                   "Deposit applied to damage")
	_save_deposit(dep)


def _save_deposit(dep) -> None:
	from kamra.deposit import _settle_status
	dep.balance = max(0.0, flt(dep.collected_amount) - flt(dep.withheld_amount)
	                  - flt(dep.refunded_amount))
	_settle_status(dep, frappe.get_doc("Reservation", dep.reservation))
	dep.save(ignore_permissions=True)


def _legs(folio: str, source_doctype: str | None = None, source_name: str | None = None,
          ledger: str | None = None) -> list:
	"""What the folio ledger holds for `folio`, netted (credit less debit) by
	ledger, code and source, leaving out what already nets to nothing."""
	filters = {"folio": folio}
	for field, value in (("source_doctype", source_doctype), ("source_name", source_name),
	                     ("ledger", ledger)):
		if value:
			filters[field] = value
	nets: dict[tuple, float] = {}
	for e in frappe.get_all("Folio Ledger Entry", filters=filters,
	                        fields=["ledger", "transaction_code", "source_doctype",
	                                "source_name", "debit", "credit"]):
		key = (e.ledger, e.transaction_code, e.source_doctype, e.source_name)
		nets[key] = nets.get(key, 0.0) + flt(e.credit) - flt(e.debit)
	return [frappe._dict(ledger=k[0], transaction_code=k[1], source_doctype=k[2],
	                     source_name=k[3], net=round(net, 6))
	        for k, net in nets.items() if round(net, 6)]


def _post(folio, ledger: str, net: float, note: str, leg, source_name: str) -> None:
	from kamra.ledger import write_ledger_entry
	write_ledger_entry(
		property=folio.property, folio=folio.name, ledger=ledger,
		debit=max(-net, 0), credit=max(net, 0), description=note,
		transaction_code=leg.transaction_code,
		source_doctype=leg.source_doctype, source_name=source_name)


def _move_ledger(src, dst, row: str) -> None:
	"""Reverse what the folio ledger holds for one payment on `src` and post
	it on `dst`, in the same ledger."""
	for leg in _legs(src.name, "Folio Payment", row):
		_post(src, leg.ledger, -leg.net, f"TRANSFER: to {dst.name}", leg, row)
		_post(dst, leg.ledger, leg.net, f"TRANSFER: from {src.name}", leg, row)


def _move_company_bill(src, dst, payments: list) -> None:
	"""The company's open bill follows its money: what the account is owed,
	and since when, stays the same; only the folio it names changes."""
	from kamra.ledger import _lock_account

	accounts = {_company_account(p) for p in payments}
	if {_company_account(p) for p in dst.payments} - {None} - accounts:
		frappe.throw(_("{0} already carries another company's account. Move this "
		               "to a different bill.").format(dst.name))
	for account in sorted(accounts):
		_lock_account(account)
	for entry in frappe.get_all("City Ledger Entry",
	                            filters={"folio": src.name, "kind": ("!=", "Payment")},
	                            fields=["name", "reference"]):
		values = {"folio": dst.name}
		if entry.reference == src.name:
			values["reference"] = dst.name
		frappe.db.set_value("City Ledger Entry", entry.name, values, update_modified=False)
	frappe.db.set_value("Tax Withheld", {"folio": src.name}, "folio", dst.name,
	                    update_modified=False)
	for leg in _legs(src.name, ledger="AR"):
		moved_to = dst.name if (leg.source_doctype, leg.source_name) == ("Folio", src.name) \
			else leg.source_name
		_post(src, "AR", -leg.net, f"TRANSFER: to {dst.name}", leg, leg.source_name)
		_post(dst, "AR", leg.net, f"TRANSFER: from {src.name}", leg, moved_to)


def _advances(doc, rows: list) -> list:
	"""Of these payment rows, the ones that are money paid ahead of arrival:
	advances and what was refunded out of them."""
	ahead = {p.name for p in rows if p.payment_kind == "Advance"}
	loose = _in_deposit_ledger(doc, [
		p.name for p in rows if p.payment_kind == "Refund" and not p.get("refund_of")])
	loose -= _deposit_refunds(doc)
	return [p for p in rows
	        if p.name in ahead or p.get("refund_of") in ahead or p.name in loose]


def _advance_net(doc, rows: list) -> float:
	return round(sum(flt(p.amount) for p in _advances(doc, rows)), 6)


def _move_advance_paid(src, dst, moved: float) -> None:
	"""Reservation.advance_paid follows the money from one booking to another.
	A group bill belongs to no one booking."""
	a, b = (f.reservation if (f.folio_type or "Guest") != "Group" else None
	        for f in (src, dst))
	if not moved or a == b:
		return

	def paid(reservation):
		return flt(frappe.db.get_value("Reservation", reservation, "advance_paid"))

	if a:
		left = 0.0
		for name in frappe.get_all("Folio", pluck="name", filters={
				"reservation": a, "folio_type": ("!=", "Group")}):
			doc = frappe.get_doc("Folio", name)
			left += _advance_net(doc, doc.payments)
		frappe.db.set_value("Reservation", a, "advance_paid",
		                    min(paid(a), max(round(left, 6), 0)))
	if b:
		frappe.db.set_value("Reservation", b, "advance_paid",
		                    max(round(paid(b) + moved, 6), 0))
