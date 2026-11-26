"""Internal apartment attention and explicit fail-closed portal capabilities.

No guest endpoint, public link, message or tenant identity is provisioned here.
"""

import frappe
from frappe.utils import getdate, nowdate

from kamra.apartment_access import assert_property_access
from kamra.authz import require_perm


@frappe.whitelist()
@require_perm("Apartment Lease", "read")
def capabilities(property: str):
	assert_property_access(property)
	frappe.get_doc("Property", property)
	return {"property": property, "portal_available": False, "tenant_identity_configured": False,
		"lease_object_authorization_configured": False, "public_links_available": False,
		"payment_actions_available": False, "reason": "Verified tenant identity and lease-level authorization are not configured."}


@frappe.whitelist()
@require_perm("Apartment Lease", "read")
def attention(property: str):
	"""Staff-only upcoming expiry/handover facts; never invent unpaid balances."""
	assert_property_access(property)
	frappe.get_doc("Property", property)
	today = getdate(nowdate())
	rows = frappe.get_all("Apartment Lease", filters={"property": property,
		"status": ("in", ["Active", "Handover Pending"])},
		fields=["name", "room", "end_date", "status"], order_by="end_date asc", limit_page_length=0)
	items = []
	for row in rows:
		days = (getdate(row.end_date) - today).days
		kind = "handover_pending" if row.status == "Handover Pending" else "contract_expired" if days < 0 else "expiry_near" if days <= 30 else None
		if kind:
			items.append({"lease": row.name, "room": row.room, "end_date": str(getdate(row.end_date)),
				"status": row.status, "kind": kind, "days_to_contract_end": days})
	# Debt comes exclusively from verified, posted lease-owned City Ledger
	# invoices. The rent plan and contract expiry do not establish unpaid debt.
	try:
		from kamra.apartment_billing import financial_attention
		financial = financial_attention(property)
	except Exception:
		financial = {"available": False, "unlinked_lease_count": None,
			"source": "existing_posted_city_ledger", "currency": None,
			"reason": "Financial books could not be verified; no unpaid amount is shown."}
	if financial.get("available") is not True:
		# Preserve capability/reconciliation context, never a partial money total.
		financial = {**financial, "available": False, "outstanding": None, "overdue": None,
			"unpaid_invoice_count": None, "overdue_invoice_count": None, "items": None}
	return {"property": property, "as_of": str(today), "items": items,
		"unpaid_status_available": financial.get("available") is True, "unpaid_status": financial,
		"unpaid_status_reason": financial.get("reason", ""),
		"messages_sent": False}
