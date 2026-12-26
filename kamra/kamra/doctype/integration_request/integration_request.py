# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class IntegrationRequest(Document):
	"""A Marketplace request, vote or enquiry, queued for the Kamra hub.
	See kamra.marketplace (request_integration, sync_requests)."""

	pass
