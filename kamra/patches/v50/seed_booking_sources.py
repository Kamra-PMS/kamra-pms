"""Fill the new Booking sources list with what "Booked via" offered: the
common OTAs and every site the bookings came from, with the commission kept
on Travel Agents. Safe to run again."""

from kamra.booking_sources import seed


def execute():
	seed()
