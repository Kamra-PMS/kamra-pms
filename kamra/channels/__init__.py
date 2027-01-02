"""Channel-manager seam - provider-agnostic OTA connectivity.

Kamra never talks to an OTA directly; a channel manager does (Channex,
STAAH, AioSell, Nestiz, ...). Every provider adapter is one module implementing
two functions:

    push_ari(conn, snapshot) -> (ok: bool, detail: str)
        Deliver availability + rates to the provider. `snapshot` is
        Kamra's normalized shape (see channel_manager.ari_snapshot):
        [{room_type, external_room_id, external_rate_id, days: [
            {date, available, rate}]}]

    parse_webhook(conn, payload) -> list[dict]
        Turn the provider's booking webhook into normalized events:
        [{event: "book"|"modify"|"cancel", ota_ref, channel,
          room_type_external_id, check_in, check_out, adults, children,
          guest_name, phone, email, total, currency, notes}]

A provider whose webhook only announces a booking (Channex) also offers
booking_feed(conn) and ack_booking(conn, revision_id);
channel_manager.pull_bookings reads, saves and acknowledges.

A provider that reads guest reviews and messages (#537, Channex) also offers
fetch_reviews, reply_review, fetch_threads, fetch_thread, fetch_messages,
fetch_attachment, send_message,
booking_reference and parse_inbox_webhook; kamra.guest_inbox stores and
answers them. Without these the inbox says the provider does not offer it.

Optional, only where the provider documents an API for it (Channex):
    fetch_rates(conn, date_from, date_to) -> {external_rate_id: {date: rate}}
        The rates the provider holds, for channel_manager.rate_parity.
    push_content(conn, content) -> [{target, item, status, detail}]
        Descriptions, photos and amenities (channel_manager.channel_content),
        with what the provider accepted or rejected.
A provider without them is reported as not supported; never guess an API.

Optional, for a provider that does not speak in Kamra's terms (Nestiz):
    ari_cells(conn, kind, cells) -> cells
        The outbox's cells in the provider's terms, before they are compared
        with what was last sent (kamra.channel_ari).
    keep_booking(conn, event)
        Remember the booking an event came from, in the transaction that
        saves its stay. parse_webhook then answers None for a booking that
        was saved already.

Adapters hold ONLY protocol translation. Booking creation, validation,
availability math and pricing stay in kamra.channel_manager - an OTA
booking obeys exactly the rules a front-desk booking does.

Like the localization packs, the registry is a plain dict so a future
external app can claim a provider via the kamra_channel_providers hook.
"""

import importlib

import frappe

_BUILTIN = {
	"Channex": "kamra.channels.channex",
	"STAAH": "kamra.channels.staah",
	"AioSell": "kamra.channels.aiosell",
	"Nestiz": "kamra.channels.nestiz",
}


def provider_for(name: str):
	mapping = dict(_BUILTIN)
	for hooked in frappe.get_hooks("kamra_channel_providers") or []:
		if isinstance(hooked, dict):
			mapping.update(hooked)
	target = mapping.get(name)
	if not target:
		frappe.throw(f"No channel-manager provider registered for {name}.")
	return importlib.import_module(target)
