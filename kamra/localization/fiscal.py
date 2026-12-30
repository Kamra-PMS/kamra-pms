"""Fiscal events (#1120): one way in for every money moment a tax authority
may want to hear about, and one register of what the country pack did
with each.

A module calls emit_fiscal_event() once the money is final. The core does
not decide whether that moment needs an e-invoice; the property's
country pack does. What the pack did lands in the Fiscal Event register:

- one row per source, event and reference, so the same moment is never
  sent twice: a Done row hands back the document it made
- a failure stays on the row with its error and can be retried
  (retry_fiscal_event)
- the pack's own document (ZATCA Invoice today, a MyInvois or IRN record
  tomorrow) is linked from the row, whatever the country

A pack handles events with

  on_fiscal_event(event, source_doctype, source_name, context) -> Document | None
                                 context carries the reference below too
  FISCAL_EVENTS = (...)          optional: only these events; default all

or with the older one-function-per-event hooks, which keep working as
they are: on_invoice_issued(folio), on_invoice_cancelled(folio, number,
reason), on_pos_bill_paid(order, tax_rate), on_pos_refund(refund). The
events added since reach only on_fiscal_event.

The events, and where each comes from (source, reference):

  invoice_issued     a folio's invoice number        Folio, the number
  invoice_cancelled  that invoice voided             Folio, the number
  pos_bill_paid      an outlet bill settled at the till  POS Order
  pos_refund         money back on a paid outlet bill    POS Refund
  advance_received   a room advance, before arrival or in house (context
                     reservation_status tells which)  Folio, the payment row
  payment_refunded   money back on an open folio, refunded or voided
                                                     Folio, the new row
  membership_sold    a paid recreation membership,   Recreation Membership
                     new or renewed (context renewal)
  service_sold       a recreation visit paid at the desk  Recreation Visit
  banquet_payment    an advance or payment on a function  Venue Booking,
                                                     the receipt row
  banquet_refund     money back on a function        Venue Booking, the row

Not events: a refundable security deposit (not revenue), money back out of
one, a free membership or visit, a charge posted
to a folio (the folio's invoice covers it), a company-billed membership
(likewise), and advances imported at go-live (the old system issued them).

Returning None means there was nothing to issue (e-invoicing switched
off, a bill from before it was on): the row is Skipped, and a later emit
runs again. A pack that handles no event writes nothing, so a country
without e-invoicing pays no extra write.

When the pack fails, FISCAL_FAILURE_POLICY on the pack decides:
  "continue" (default)  the failure is logged on the row and the desk
                        carries on: the document can be regenerated, a
                        guest kept waiting at checkout cannot
  "block"               the transaction is refused, for a country whose
                        law forbids handing over a bill without its
                        fiscal document. Nothing is recorded, because
                        nothing was sold.
"""

from __future__ import annotations

import hashlib
import json

import frappe
from frappe import _
from frappe.utils import now_datetime

DOCTYPE = "Fiscal Event"

# event -> (the older hook, its arguments from the source and context)
_LEGACY = {
	"invoice_issued": ("on_invoice_issued", lambda name, ctx: (name,)),
	"invoice_cancelled": ("on_invoice_cancelled", lambda name, ctx: (
		name, ctx.get("invoice_number"), ctx.get("reason") or "")),
	"pos_bill_paid": ("on_pos_bill_paid", lambda name, ctx: (
		name, float(ctx.get("tax_rate") or 0))),
	"pos_refund": ("on_pos_refund", lambda name, ctx: (name,)),
}
# events only on_fiscal_event receives
_NEW = ("advance_received", "payment_refunded", "membership_sold",
        "service_sold", "banquet_payment", "banquet_refund")
EVENTS = (*_LEGACY, *_NEW)

# what an outlet's type is, as a department of the hotel
_OUTLET_DEPARTMENT = {
	"Restaurant": "Food & Beverage", "Room Service": "Food & Beverage",
	"Bar": "Food & Beverage", "Spa": "Spa", "Shop": "Shop", "Other": "Other",
}


def outlet_department(outlet: str | None) -> str:
	if not outlet:
		return "Other"
	kind = frappe.get_cached_value("POS Outlet", outlet, "outlet_type")
	return _OUTLET_DEPARTMENT.get(kind or "", "Other")


def facility_department(facility: str | None) -> str:
	if not facility:
		return "Recreation"
	kind = frappe.get_cached_value("Recreation Facility", facility, "category")
	return "Spa" if kind in ("Spa", "Sauna", "Steam") else "Recreation"


def handles_fiscal_event(pack, event: str) -> bool:
	"""True where the pack does something when `event` happens."""
	if event not in EVENTS:
		return False
	if hasattr(pack, "on_fiscal_event"):
		return event in getattr(pack, "FISCAL_EVENTS", EVENTS)
	hook = _LEGACY.get(event)
	return bool(hook) and hasattr(pack, hook[0])


def _call(pack, event: str, source_doctype: str, source_name: str, ctx: dict):
	if hasattr(pack, "on_fiscal_event"):
		return pack.on_fiscal_event(event, source_doctype, source_name, ctx)
	hook, args = _LEGACY[event]
	return getattr(pack, hook)(*args(source_name, ctx))


def _key(source_doctype: str, source_name: str, event: str, reference: str) -> str:
	raw = "\x1f".join((source_doctype, source_name, event, reference))
	return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def _linked(row):
	if row.fiscal_doctype and row.fiscal_name:
		return frappe.get_doc(row.fiscal_doctype, row.fiscal_name)
	return None


def emit_fiscal_event(pack, event: str, source_doctype: str, source_name: str, *,
                      property: str, reference: str | None = None,
                      department: str | None = None, outlet: str | None = None,
                      **context):
	"""Tell the country pack that `event` happened to the source document.
	Returns the fiscal document the pack made (or made before), or None."""
	if event not in EVENTS:
		frappe.throw(_("Unknown fiscal event: {0}").format(event))
	if not handles_fiscal_event(pack, event):
		return None
	reference = str(reference or "")
	key = _key(source_doctype, source_name, event, reference)
	# the lookup and the insert sit under a savepoint too: a unique
	# event_key clash, or any other register write failure, must not
	# stop close_folio or pay_order unless the pack's policy is block
	sp = "fiscal_event_register"
	frappe.db.savepoint(sp)
	try:
		name = frappe.db.get_value(DOCTYPE, {"event_key": key}, "name", for_update=True)
		if name:
			row = frappe.get_doc(DOCTYPE, name)
			if row.status == "Done":
				return _linked(row)
		else:
			row = frappe.get_doc({
				"doctype": DOCTYPE, "property": property, "event": event,
				"department": department or "Other", "outlet": outlet,
				"source_doctype": source_doctype, "source_name": source_name,
				"reference": reference, "event_key": key,
				"pack": getattr(pack, "__name__", type(pack).__name__),
				"status": "Pending",
				"context": json.dumps(context, sort_keys=True, default=str),
			}).insert(ignore_permissions=True)
	except (frappe.QueryDeadlockError, frappe.QueryTimeoutError):
		raise  # the transaction is gone: let the whole request be retried
	except Exception:
		frappe.db.rollback(save_point=sp)
		if getattr(pack, "FISCAL_FAILURE_POLICY", "continue") == "block":
			raise
		frappe.log_error(title=f"e-invoicing: {event} register failed",
		                 reference_doctype=source_doctype,
		                 reference_name=source_name)
		return None
	return _run(pack, row, context)


def retry_fiscal_event(name: str):
	"""Run a Failed (or Skipped) event again with what it was first called
	with. A Done event is never sent twice."""
	row = frappe.get_doc(DOCTYPE, name)
	if row.status == "Done":
		return _linked(row)
	from kamra import localization as loc
	return _run(loc.pack_for(row.property), row, json.loads(row.context or "{}"))


def _run(pack, row, context: dict):
	# all-or-nothing: a half-written document would fork the invoice chain.
	# The row was written before the savepoint, so it outlives a failure.
	sp = "fiscal_event"
	frappe.db.savepoint(sp)
	attempt = {"attempts": int(row.attempts or 0) + 1,
	           "last_attempt_on": now_datetime()}
	try:
		doc = _call(pack, row.event, row.source_doctype, row.source_name,
		            {**context, "reference": row.reference})
	except (frappe.QueryDeadlockError, frappe.QueryTimeoutError):
		raise  # the transaction is gone: let the whole request be retried
	except Exception as exc:
		frappe.db.rollback(save_point=sp)
		if getattr(pack, "FISCAL_FAILURE_POLICY", "continue") == "block":
			raise
		frappe.log_error(title=f"e-invoicing: {row.event} failed",
		                 reference_doctype=row.source_doctype,
		                 reference_name=row.source_name)
		row.db_set({**attempt, "status": "Failed",
		            "last_error": f"{type(exc).__name__}: {exc}"[:2000]},
		           update_modified=False)
		return None
	if doc is None:
		row.db_set({**attempt, "status": "Skipped", "last_error": None},
		           update_modified=False)
		return None
	row.db_set({**attempt, "status": "Done", "last_error": None,
	            "fiscal_doctype": doc.doctype, "fiscal_name": doc.name,
	            "fiscal_number": doc.get("invoice_number") or doc.name,
	            "fiscal_status": doc.get("status")},
	           update_modified=False)
	return doc
