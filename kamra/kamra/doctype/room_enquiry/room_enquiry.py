# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class RoomEnquiry(Document):
	"""A guest asked about dates and a room but has not booked. It keeps
	their details and never holds the room: the desk is warned when someone
	books what it asked for (kamra.enquiries)."""
	pass
