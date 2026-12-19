"""Give the docs site a few weeks of past, for the shots that need one:
Booking window and Group performance (#931).

seed_demo only seeds today, so every booking is "Same day" and no night
audit has run. This replays five weeks at all three sample properties
through kamra.scripts.seed_history, which uses the real booking, check-in
and audit functions on a movable clock: bookings made 0-30 days ahead, the
corporate group (it arrives 26 days ago) and a night audit every day.

Run it once on a throwaway site, after seed_demo and before the shots:
    echo 'exec(open("../apps/kamra/frontend/scripts/docs-shots/seed-history.py").read(), {})' \\
      | bench --site docs.localhost console
"""

from kamra.scripts import seed_history

# long enough for the group, which arrives 26 days ago
DAYS = 35


def replay():
	real = seed_history.PROPERTY
	try:
		for n, prop in enumerate(("Kamra Demo Palace", "Kamra Lakeside Villa", "Kamra Beach Homestay")):
			seed_history.PROPERTY = prop
			# booking keys carry this number and must not repeat across properties
			seed_history.History._seq = n * 100_000
			seed_history.execute(DAYS)
	finally:
		seed_history.PROPERTY = real
		seed_history.History._seq = 0


replay()
