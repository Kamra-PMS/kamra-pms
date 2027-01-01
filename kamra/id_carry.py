"""One guest, one current ID picture: what the profile and the stays share.

The profile keeps the latest ID picture, so the next check-in finds it. Each
stay keeps the one it was checked in with. Both point at the same file on disk,
which Frappe removes with the last File record that holds it: a newer picture
on the profile never takes an older stay's away.

A picture reaches the profile when the guest is checked in, not when it is
taken. Until then the booking may still move to someone else ("Not the right
guest?"), and what a guest sends online must not replace a picture on a
matched profile before the desk has seen it (public_api._precheckin_submit).

Nothing is carried where the picture may be someone else's, or may not be kept:
- the guest has another stay at the same time (one person booked two rooms, and
  nobody knows whose card was taken for which). The desk is asked instead, and
  its Yes puts the picture on the profile (ask_whose, save_as_own);
- the guest sent it online and the desk has not pressed Verify identity yet;
- a property on Verify & Discard keeps no ID pictures, and one on the profile
  goes when the guest leaves such a property, so no other stay copies it before.
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import add_days, get_datetime, getdate

from kamra.authz import act_as
from kamra.id_documents import ACTIVE_STATUSES, DOC_FIELD

PROFILE_FIELD = "id_file"
# Reservation.id_document_source of a picture nobody took on that stay
FROM_PROFILE = "Profile"
STAYED = ("Checked In", "Checked Out")


def _kept(property: str) -> bool:
	return frappe.db.get_value("Property", property, "id_retention") != "Verify & Discard"


def _due_to_go(guest: str) -> bool:
	"""Will the profile's picture be discarded when the guest leaves a property
	on Verify & Discard?"""
	return any(not _kept(p) for p in frappe.get_all(
		"Reservation", filters={"guest": guest, "status": ["in", ACTIVE_STATUSES]},
		pluck="property", distinct=True))


def _unchecked(stay) -> bool:
	"""Sent by the guest online, and not verified by the desk yet."""
	return stay.id_document_source == "Guest" and stay.precheckin_status != "Verified"


def _nights(stay) -> tuple:
	"""The first day, and the day the guest leaves; a day-use stay takes its day."""
	start = getdate(stay.check_in_date)
	return start, max(getdate(stay.check_out_date), getdate(add_days(start, 1)))


def _left_before(a, b) -> bool:
	"""Had the guest checked out of `a` when they checked in to `b`? Then it is
	one stay after the other, whatever the booked dates say."""
	return bool(a.status == "Checked Out" and a.actual_check_out and b.actual_check_in
	            and get_datetime(a.actual_check_out) <= get_datetime(b.actual_check_in))


def _shares_nights(stay, stays) -> bool:
	"""Is the same guest on another stay at the same time?"""
	start, end = _nights(stay)
	return any(s.name != stay.name and start < _nights(s)[1] and _nights(s)[0] < end
	           and not _left_before(s, stay) and not _left_before(stay, s) for s in stays)


def _guest_stays(guest: str, *fields) -> list:
	return frappe.get_all("Reservation", filters={"guest": guest, "status": ["in", ("Confirmed", *STAYED)]},
	                      fields=["name", "status", "check_in_date", "check_out_date",
	                              "actual_check_in", "actual_check_out", *fields])


def _file(doctype: str, name: str, url: str | None, field: str):
	"""The File record behind the picture a record shows, if there is one. An
	older upload recorded only its address, not the field."""
	if not url:
		return None
	rows = frappe.get_all("File", fields=["name", "attached_to_field"], filters={
		"attached_to_doctype": doctype, "attached_to_name": name, "file_url": url})
	row = next((r for f in (field, None, "") for r in rows if r.attached_to_field == f), None)
	return frappe.get_doc("File", row.name) if row else None


def _profile_picture(guest: str):
	return _file("Guest", guest, frappe.db.get_value("Guest", guest, PROFILE_FIELD), PROFILE_FIELD)


def _put(picture, doctype: str, name: str, field: str) -> None:
	"""Hang the picture on this record too, in place of the one in that field."""
	old = frappe.get_all("File", pluck="name", filters={
		"attached_to_doctype": doctype, "attached_to_name": name, "attached_to_field": field})
	shown = _file(doctype, name, frappe.db.get_value(doctype, name, field), field)
	if shown and not shown.attached_to_field:  # an older upload recorded only its address
		old.append(shown.name)
	# Administrator owns the copy: whoever owns a File may always open it
	with act_as("Administrator"):
		picture.create_attachment_copy(doctype, name, field, ignore_permissions=True)
	frappe.db.set_value(doctype, name, field, picture.file_url, update_modified=False)
	for row in old:
		frappe.delete_doc("File", row, force=True, ignore_permissions=True, delete_permanently=True)


def _to_profile(picture, guest: str, taken) -> None:
	keep_for_its_stay(guest)
	_put(picture, "Guest", guest, PROFILE_FIELD)
	if taken:  # the date the next picture is compared with
		frappe.db.set_value("File", {"attached_to_doctype": "Guest", "attached_to_name": guest,
		                             "attached_to_field": PROFILE_FIELD}, "creation", taken,
		                    update_modified=False)


def _to_stay(picture, res, source: str) -> None:
	_put(picture, "Reservation", res.name, DOC_FIELD)
	# db_set: a later save of the same document must not write the old values back
	res.db_set({DOC_FIELD: picture.file_url, "id_document_source": source,
	            "id_document_on": picture.creation, "id_document_discarded": 0},
	           update_modified=False)


def _safely(what: str, fn, *args) -> None:
	"""A picture that cannot be carried is logged; it never stops a check-in,
	a new picture or an update."""
	savepoint = "kamra_id_carry"
	frappe.db.savepoint(savepoint)
	try:
		fn(*args)
	except Exception:
		frappe.db.rollback(save_point=savepoint)
		frappe.log_error(title=f"ID picture not carried: {what}")


def carry(res) -> None:
	"""The guest is in house: the stay's ID picture becomes the profile's,
	unless the profile holds a newer one. A stay without a picture keeps the
	profile's, the ID it was checked in on. `res` as it is saved now."""
	_safely(res.name, _carry, res)


def _carry(res) -> None:
	if res.status != "Checked In" or not res.guest or not _kept(res.property):
		return
	if _shares_nights(res, _guest_stays(res.guest)):
		return
	on_stay = _file("Reservation", res.name, res.get(DOC_FIELD), DOC_FIELD)
	on_profile = _profile_picture(res.guest)
	if not on_stay:
		if on_profile and not _due_to_go(res.guest):
			_to_stay(on_profile, res, FROM_PROFILE)
		return
	if res.id_document_source == FROM_PROFILE or _unchecked(res):
		return
	taken = res.id_document_on and get_datetime(res.id_document_on)
	if on_profile and (on_profile.file_url == on_stay.file_url or (taken and on_profile.creation > taken)):
		return
	_to_profile(on_stay, res.guest, taken)


def ask_whose(res) -> dict:
	"""The desk just took an ID picture on this stay. With another stay at the
	same time it is not carried by itself, so the desk is asked whether it is
	the guest's own ID. `res` as it is saved now."""
	ask = bool(res.guest and res.status in ("Confirmed", "Checked In") and _kept(res.property)
	           and _shares_nights(res, _guest_stays(res.guest)))
	on_profile = ask and frappe.db.get_value("Guest", res.guest, PROFILE_FIELD)
	if on_profile == res.get(DOC_FIELD):  # the profile has this very picture
		ask = False
	return {"ask_own_id": ask, "replaces_id": bool(ask and on_profile)}


def save_as_own(res) -> None:
	"""The desk says the stay's ID picture is the guest's own: the profile
	takes it, whatever other stays there are."""
	if not res.guest or res.status not in ("Confirmed", "Checked In"):
		frappe.throw(_("This booking is over, or has no guest profile."))
	if not _kept(res.property):
		frappe.throw(_("This property does not keep ID images. Verify the ID at check-in instead."))
	if _unchecked(res):
		frappe.throw(_("The guest sent this ID online. Press Verify identity first."))
	picture = _file("Reservation", res.name, res.get(DOC_FIELD), DOC_FIELD)
	if not picture:
		frappe.throw(_("There is no ID picture on this booking."))
	if frappe.db.get_value("Guest", res.guest, PROFILE_FIELD) != picture.file_url:
		_to_profile(picture, res.guest, res.id_document_on and get_datetime(res.id_document_on))
	if res.status == "Confirmed":
		# the booking may still move to someone else: this ID is the guest's
		# own, so it stays on their profile then (api.change_booking_guest)
		res.db_set("id_document_source", FROM_PROFILE, update_modified=False)


def keep_on_stay(res) -> None:
	"""The profile's ID picture was just taken on this stay's registration
	card: the stay keeps it as well. A booking gets it at check-in, for it may
	still move to someone else, and a stay that is over keeps the one it had."""
	picture = _profile_picture(res.guest)
	if res.status == "Checked Out" and res.get(DOC_FIELD):
		return
	if picture and res.status in STAYED and _kept(res.property):
		_to_stay(picture, res, "Desk")


def keep_for_its_stay(guest: str) -> None:
	"""The profile's ID picture is about to be replaced. One added there while
	the guest was in house is that stay's ID, so the stay keeps it, when there
	is exactly one such stay and it has no picture of its own."""
	_safely(guest, _keep_for_its_stay, guest)


def _keep_for_its_stay(guest: str) -> None:
	picture = _profile_picture(guest)
	if not picture or _due_to_go(guest):
		return
	stays = frappe.get_all("Reservation", filters={"guest": guest, "status": ["in", STAYED]}, fields=[
		"name", "property", DOC_FIELD, "id_document_discarded",
		"actual_check_in", "actual_check_out", "check_in_date", "check_out_date"])
	if any(s[DOC_FIELD] == picture.file_url for s in stays):
		return
	day = getdate(picture.creation)
	then = [s for s in stays if getdate(s.actual_check_in or s.check_in_date) <= day
	        <= getdate(s.actual_check_out or s.check_out_date)]
	if len(then) == 1 and not then[0][DOC_FIELD] and not then[0].id_document_discarded \
			and _kept(then[0].property):
		_to_stay(picture, frappe.get_doc("Reservation", then[0].name), FROM_PROFILE)


def drop_from_profile(guest: str | None, url: str | None) -> None:
	"""This stay's ID picture goes because it is the wrong card: the same
	picture on the profile goes with it. Another one there stays."""
	if guest and url and frappe.db.get_value("Guest", guest, PROFILE_FIELD) == url:
		from kamra.guest_documents import _drop
		_drop(guest, PROFILE_FIELD)
		frappe.db.set_value("Guest", guest, PROFILE_FIELD, None, update_modified=False)


def newest_to_profile(guest: str) -> None:
	"""The one-time update (patches.v50.latest_id_picture_on_profile): the
	newest ID picture among the guest's stays becomes the profile's, if the
	profile has none or an older one."""
	_safely(guest, _newest_to_profile, guest)


def _newest_to_profile(guest: str) -> None:
	from kamra.guest_documents import _retention

	if _retention(guest) == "Verify & Discard":
		return
	every = _guest_stays(guest, "property", DOC_FIELD, "id_document_on", "id_document_source", "precheckin_status")
	stays = sorted((s for s in every if s.status in STAYED and s[DOC_FIELD]),
	               key=lambda s: str(s.id_document_on or ""), reverse=True)
	picture, taken = next(((f, s.id_document_on) for s in stays
	                       if _kept(s.property) and not _unchecked(s) and not _shares_nights(s, every)
	                       and (f := _file("Reservation", s.name, s[DOC_FIELD], DOC_FIELD))), (None, None))
	if not picture:
		return
	if frappe.db.get_value("Guest", guest, PROFILE_FIELD):
		on_profile = _profile_picture(guest)
		# not known which is newer: the profile stays as it is
		if not on_profile or not taken or on_profile.creation >= taken:
			return
	_to_profile(picture, guest, taken)
