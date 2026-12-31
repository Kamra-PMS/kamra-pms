"""India: who is staying. The IDs the desk accepts, the visa or OCI card, the
registration card and Form III, the report on foreign guests.

Form III is the old Form C. Immigration and Foreigners Rules, 2025, in
force from 1 September 2025, rule 17: every foreign guest, OCI
cardholders included, gives these particulars and signs on arrival; the hotel
sends them on the government's immigration portal within 24 hours of the
arrival, sends the departure within 24 hours of it, and keeps the record for
at least a year. Kamra collects and prints the form. It does not send it."""

# Form III / the guest register accept any of these for Indian nationals
ID_TYPES = ["Aadhaar", "Passport", "Driving License", "Voter ID", "PAN", "Other"]
ID_TYPE_HINTS = {"Aadhaar": "A masked Aadhaar (last 4 digits showing) is fine."}

# Indian hotels keep a signed registration card (the hotel register the
# police may inspect), so the guided check-in makes the GRC a required step
# by default. A property can still change it in its check-in steps.
REGISTRATION_CARD_REQUIRED = True

# named in the guest privacy notice
GUEST_REPORT = "for foreign nationals, Form III to the immigration authorities"

# the visa or OCI card a foreign national entered on
VISA_TYPES = ["Visa", "e-Visa", "OCI Card"]
VISA_SECTION = "Visa / OCI"
VISA_HINT = "A foreign guest: record the visa or OCI card they entered on."
VISA_NUMBER_LABEL = "Visa / OCI number"
VISA_PHOTO_LABEL = "Photograph the visa or OCI card"

FOREIGN_GUEST_FORM = {
	"title": "Form III",
	# the hotel keeps the record at least a year, whatever its ID retention
	"keep_days": 366,
	"subtitle": "Report on foreigners accommodated (earlier Form C)",
	"hint": "Send it on the immigration portal within 24 hours of arrival, and the "
	        "departure within 24 hours of check-out.",
	# asked once for the stay; the rest is already on the booking
	"fields": [
		{"key": "arrived_from", "label": "Arrived from", "required": True},
		{"key": "previous_stay", "label": "Previous place of stay"},
		{"key": "purpose", "label": "Purpose of visit", "required": True,
		 "options": ["Tourism", "Business", "Employment", "Medical", "Student",
		             "Conference", "Others"]},
		{"key": "next_destination", "label": "Next destination"},
		{"key": "remarks", "label": "Other details or remarks"},
	],
	# the printed form, in the order of the gazette: (label, value). A value
	# is a field above or one kamra.foreign_guests fills from the stay
	"print": [
		("Place of stay", [
			("Name and address of the premises", "premises"),
			("Phone or mobile of the place of stay", "premises_phone"),
		]),
		("Foreigner details", [
			("Name in full (as in the passport)", "full_name"),
			("Nationality", "nationality"),
			("Passport number", "passport_number"),
			("Visa / OCI number", "visa_number"),
			("Visa type", "visa_type"),
			("Contact phone in India", "phone"),
			("Email", "email"),
			("Other details or remarks", "remarks"),
		]),
		("Arrival details", [
			("Arrived from", "arrived_from"),
			("Date of arrival", "arrival_date"),
			("Time of arrival", "arrival_time"),
			("Purpose of visit", "purpose"),
			("Previous place of stay", "previous_stay"),
		]),
		("Departure details", [
			("Date of departure", "departure_date"),
			("Time of departure", "departure_time"),
			("Next destination", "next_destination"),
		]),
	],
}


def read_id_scan(text):
	"""An ID scanner's text the core could not read: the Aadhaar QR."""
	from kamra.localization.india.aadhaar_qr import read
	return read(text)


def store_id_number(id_type, value):
	"""UIDAI rules: a hotel keeps an Aadhaar number masked to its last 4."""
	if id_type == "Aadhaar":
		from kamra.localization.india.aadhaar_qr import mask
		return mask(value)
	return None
