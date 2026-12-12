"""One external approval hook that every approval asks first (#543).

Allowances (and AR write-offs), POS voids of food the kitchen has, till
variances and vendor bills each have their own approvers in Kamra. A
connected app (kamra.apps) can take any of them over. Its manifest lists
them:

    "approvals": ["allowance", "pos_void", "cash_variance", "vendor_bill"]

and IT grants it the `approvals.write` scope for the property. From then on:

- the request waits for the app: an allowance stays a Pending request (a
  manager's own included), a void is kept on the lines without voiding
  them, a till stays Needs Review, a bill stays Awaiting Approval. The app
  hears of it on the `approval.requested` webhook (`type` names the kind;
  subscribe the app's endpoint under Settings, Webhooks);
- only the app decides. It calls `kamra.approval_hook.decide` with its
  service-account API key, and the decision goes through the same function
  a manager's does (decide_allowance, pos.void_item / pos.cancel_order,
  cashier.approve_variance, payables.approve_vendor_bill), then
  `approval.decided` is sent.

With no such app, nothing here runs: every approval behaves as before.
Disconnecting the app, or taking the kind out of its scope, hands what is
still waiting back to Kamra's own approvers."""

from __future__ import annotations

import json
from inspect import unwrap

import frappe
from frappe import _
from frappe.utils import cint

SCOPE = "approvals.write"
# kind -> the record a decision is about
KINDS = {"allowance": "Allowance Request", "pos_void": "POS Order",
         "cash_variance": "Cashier Session", "vendor_bill": "Vendor Bill"}


def handler(property: str | None, kind: str) -> frappe._dict | None:
	"""The connected app that decides `kind` at `property`: {app_id, name,
	user}, or None when Kamra's own approvers do."""
	if not property:
		return None
	from kamra.service_accounts import _parse

	for app in frappe.get_all("Kamra App", filters={"status": "Paired"},
	                          fields=["app_id", "app_name", "manifest", "service_account"]):
		try:
			kinds = (json.loads(app.manifest or "{}") or {}).get("approvals") or []
		except (TypeError, ValueError, AttributeError):
			continue
		if kind not in kinds or not app.service_account:
			continue
		acct = frappe.db.get_value("Kamra Service Account", app.service_account,
		                           ["user", "enabled", "scopes", "properties"], as_dict=True)
		if acct and acct.enabled and SCOPE in _parse(acct.scopes) \
				and property in _parse(acct.properties):
			return frappe._dict(app_id=app.app_id, name=app.app_name or app.app_id, user=acct.user)
	return None


def is_app(app) -> bool:
	"""Is the caller the app itself (its service account)?"""
	return bool(app) and frappe.session.user == app.user


def refuse(app) -> None:
	"""A person tried to decide what the app decides."""
	frappe.throw(_("{0} decides this approval here. It is waiting for its answer.").format(app.name),
	             frappe.PermissionError)


def tell(event: str, app, property: str, kind: str, name: str, data: dict) -> list[str]:
	"""approval.requested / approval.decided for a kind with no request
	record of its own (an allowance sends its own, webhooks.emit_approval)."""
	from kamra.webhooks import _currency, emit

	return emit(event, property, {"approval": name, "type": kind, "app": app.app_id,
	                              **data, "currency": _currency(property)})


@frappe.whitelist(methods=["POST"])
def decide(kind: str, name: str, approve: int = 1, note: str = "") -> dict:
	"""The app's answer: approve (or, approve=0, refuse) what waits for it.
	`name` is the Allowance Request, POS Order, Cashier Session or Vendor
	Bill. Only the app that decides this kind at the record's property may
	call it. A till variance and a vendor bill can only be approved: a
	manager cancels a bill Kamra should not pay."""
	if kind not in KINDS:
		frappe.throw(_("Unknown approval type: {0}").format(kind))
	property = frappe.db.get_value(KINDS[kind], name, "property")
	if not property:
		frappe.throw(_("{0} {1} not found").format(_(KINDS[kind]), name), frappe.DoesNotExistError)
	app = handler(property, kind)
	if not is_app(app):
		frappe.throw(_("Only the connected app that decides this approval may answer it."),
		             frappe.PermissionError)
	approve = cint(approve)
	if not approve and kind in ("cash_variance", "vendor_bill"):
		frappe.throw(_("This approval can only be approved. A manager cancels it in Kamra."))
	# the same functions a manager's decision goes through, unwrapped: the
	# app's own right to decide was checked above, in place of the staff
	# permission
	if kind == "allowance":
		from kamra.api import decide_allowance
		return unwrap(decide_allowance)(name, approve=approve, note=note)
	if kind == "cash_variance":
		from kamra.cashier import approve_variance
		return unwrap(approve_variance)(name, note=note)
	if kind == "vendor_bill":
		from kamra.payables import approve_vendor_bill
		return unwrap(approve_vendor_bill)(name)
	from kamra.pos import cancel_order, void_item
	doc = frappe.get_doc("POS Order", name)
	if doc.cancel_reason and doc.status != "Cancelled":
		return unwrap(cancel_order)(name, reason=note, approve=approve)
	rows = [it.name for it in doc.items if not it.voided and it.void_reason]
	if not rows:
		frappe.throw(_("Nothing on {0} is waiting for approval.").format(name))
	for row in rows:
		out = unwrap(void_item)(name, row, reason=note, approve=approve)
	return out
