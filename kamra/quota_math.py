"""Bounded, conservative nightly admission math (no Frappe or side effects).

Intervals are half open; day-use occupies one night. The list-degree test is
sufficient, not necessary: refusal means assignment was not proved, not that
every possible physical assignment is exhausted. No room is assigned here.
"""

from collections import deque
from datetime import date, datetime, timedelta

LIVE = frozenset(("Confirmed", "Checked In", "Held", "Pending Payment"))
MAX_DAYS = 730
MAX_COMPONENT = 120
MAX_RESERVATIONS = 2000
MAX_ROOMS = 1000


class QuotaError(ValueError):
	def __init__(self, code):
		self.code = code
		super().__init__(code)


def day(value):
	if isinstance(value, datetime):
		return value.date()
	if isinstance(value, date):
		return value
	try:
		return date.fromisoformat(str(value)[:10])
	except (TypeError, ValueError):
		raise QuotaError("invalid_dates") from None


def span(row):
	start, end = day(row.get("check_in_date")), day(row.get("check_out_date"))
	if end < start:
		raise QuotaError("invalid_dates")
	end = max(end, start + timedelta(days=1))
	if (end - start).days > MAX_DAYS:
		raise QuotaError("window_bound_exceeded")
	return start, end


def overlaps(a, b):
	return a[0] < b[1] and b[0] < a[1]


def nights(row):
	start, end = span(row)
	return [start + timedelta(days=i) for i in range((end - start).days)]


def purpose(row):
	value = row.get("inventory_purpose") or "Nightly"
	if value not in ("Nightly", "Resident"):
		raise QuotaError("unknown_inventory_purpose")
	return value


def cap(policy, room_type, date_value):
	"""Explicit zero and absent type remain closed; overrides are [from,to)."""
	d = day(date_value)
	global_cap = policy["global_limit"]
	type_cap = policy.get("types", {}).get(room_type, 0)
	for override in policy.get("overrides", []):
		if day(override["from_date"]) <= d < day(override["to_date"]):
			if override["scope"] == "Global":
				global_cap = override["nightly_limit"]
			elif override.get("room_type") == room_type:
				type_cap = override["nightly_limit"]
	return global_cap, type_cap


def business_counts(rows, room_type, date_value, exclude=None):
	d = day(date_value)
	global_used = type_used = 0
	for row in rows:
		if row.get("name") == exclude or row.get("status") not in LIVE:
			continue
		if purpose(row) == "Resident":
			continue
		start, end = span(row)
		if start <= d < end:
			global_used += 1
			type_used += int(row.get("room_type") == room_type)
	return global_used, type_used


def remaining_business(policy, room_type, date_value, rows, exclude=None):
	limits = cap(policy, room_type, date_value)
	used = business_counts(rows, room_type, date_value, exclude)
	return max(0, min(limits[0] - used[0], limits[1] - used[1]))


def check_business(policy, candidate, rows, previous=None):
	"""Check only newly consumed dimensions; preserve replay/shortening at 0."""
	if candidate.get("status") not in LIVE or purpose(candidate) == "Resident":
		return
	old_live = bool(previous and previous.get("status") in LIVE
	                and purpose(previous) == "Nightly")
	old_span = span(previous) if old_live else None
	for d in nights(candidate):
		gc, tc = cap(policy, candidate.get("room_type"), d)
		gu, tu = business_counts(rows, candidate.get("room_type"), d,
		                         exclude=candidate.get("name"))
		old_global = old_live and old_span[0] <= d < old_span[1]
		old_type = old_global and previous.get("room_type") == candidate.get("room_type")
		if not old_global and gu + 1 > gc:
			raise QuotaError("global_quota_exhausted")
		if not old_type and tu + 1 > tc:
			raise QuotaError("type_quota_exhausted")


def eligible(candidate, rooms, reservations, blocks, exclude=None):
	window = span(candidate)
	available = {r["name"] for r in rooms
	             if r.get("room_type") == candidate.get("room_type")
	             and r.get("housekeeping_status") != "Out of Order"}
	for row in reservations:
		if row.get("name") == exclude or row.get("status") not in LIVE or not row.get("room"):
			continue
		if overlaps(window, span(row)):
			available.discard(row["room"])
	for block in blocks:
		if block.get("block_status", "Active") == "Active" and overlaps(
			window, (day(block["from_date"]), day(block["to_date"]))):
			available.discard(block["room"])
	return available


def check_physical(candidate, rooms, reservations, blocks):
	"""Prove affected flexible components can keep one unit for each full stay.

	Complete bounded property data must be supplied. Assigned candidate stays
	also re-check affected flexible components, so late assignment cannot take
	away the only room on which an existing flexible stay depends.
	"""
	if len(reservations) > MAX_RESERVATIONS or len(rooms) > MAX_ROOMS:
		raise QuotaError("snapshot_bound_exceeded")
	if candidate.get("status") not in LIVE:
		return
	span(candidate)
	rows = [r for r in reservations if r.get("name") != candidate.get("name")
	        and r.get("status") in LIVE] + [candidate]
	for row in rows:
		if purpose(row) == "Resident" and not row.get("room"):
			raise QuotaError("resident_requires_room")
	if candidate.get("room") and candidate["room"] not in eligible(
		candidate, rooms, rows, blocks, exclude=candidate.get("name")):
		raise QuotaError("physical_room_unavailable")
	flexible = [r for r in rows if not r.get("room")
	            and r.get("room_type") == candidate.get("room_type")]
	# Every directly affected flexible stay, then full transitive overlap closure.
	component = [r for r in flexible if overlaps(span(r), span(candidate))]
	seen = {r["name"] for r in component}
	pending = deque(component)
	while pending:
		current = pending.popleft()
		for row in flexible:
			if row["name"] not in seen and overlaps(span(current), span(row)):
				seen.add(row["name"])
				component.append(row)
				pending.append(row)
		if len(component) > MAX_COMPONENT:
			raise QuotaError("component_bound_exceeded")
	if component:
		start = min(span(r)[0] for r in component)
		end = max(span(r)[1] for r in component)
		if (end - start).days > MAX_DAYS:
			raise QuotaError("window_bound_exceeded")
	for row in component:
		degree = sum(other["name"] != row["name"] and overlaps(span(row), span(other))
		             for other in component)
		if len(eligible(row, rooms, rows, blocks, exclude=row["name"])) < degree + 1:
			raise QuotaError("assignment_not_proven")
