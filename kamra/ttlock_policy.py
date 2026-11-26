"""Pure TTLock PIN policy. No provider, database, credentials or guest contact access."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo


class PinDenied(Exception):
	"""Only fixed reason codes may cross an API/log boundary."""


def identity(*parts) -> str:
	return hashlib.sha256(json.dumps(parts, separators=(",", ":")).encode()).hexdigest()


def local_time(value, zone: str) -> datetime:
	try:
		dt = datetime.fromisoformat(str(value))
		tz = ZoneInfo(zone)
		if dt.tzinfo:
			return dt.astimezone(timezone.utc)
		first, second = dt.replace(tzinfo=tz, fold=0), dt.replace(tzinfo=tz, fold=1)
		# Ambiguous/nonexistent local times need staff resolution, never guess.
		if (
			first.utcoffset() != second.utcoffset()
			or first.astimezone(timezone.utc).astimezone(tz).replace(tzinfo=None) != dt
		):
			raise ValueError
		return first.astimezone(timezone.utc)
	except (TypeError, ValueError, KeyError):
		raise PinDenied("invalid_stay_window") from None


def _checkout_clock(value) -> str:
	# MariaDB Time columns arrive as timedelta; midnight is a valid zero.
	try:
		if isinstance(value, timedelta):
			if not timedelta() <= value < timedelta(days=1):
				raise ValueError
			value = (datetime.min + value).time()
		elif not isinstance(value, time):
			value = time.fromisoformat(str(value))
		if value.tzinfo is not None:
			raise ValueError
		return value.isoformat()
	except (TypeError, ValueError, OverflowError):
		raise PinDenied("invalid_stay_window") from None


def stay_window(res: dict, prop: dict, site_zone: str) -> tuple[int, int]:
	if (
		res.get("status") != "Checked In"
		or not res.get("guest")
		or not res.get("room")
		or not res.get("actual_check_in")
		or not res.get("checked_in_by")
	):
		raise PinDenied("stay_not_authorized")
	if prop.get("disabled") or not prop.get("company") or not prop.get("timezone"):
		raise PinDenied("property_not_authorized")
	start = local_time(res["actual_check_in"], site_zone)
	end_time = res.get("planned_check_out_time")
	if end_time is None or end_time == "":
		end_time = prop.get("checkout_time")
	if end_time is None or end_time == "" or not res.get("check_out_date"):
		raise PinDenied("invalid_stay_window")
	end = local_time(f"{res['check_out_date']} {_checkout_clock(end_time)}", prop["timezone"])
	# Custom PIN precision is a minute. Round inward, never expand access.
	if start.second or start.microsecond:
		start += timedelta(minutes=1)
	start = start.replace(second=0, microsecond=0)
	end = end.replace(second=0, microsecond=0)
	if start >= end:
		raise PinDenied("invalid_stay_window")
	return int(start.timestamp() * 1000), int(end.timestamp() * 1000)


def validate_guest(claims: dict, *, company, property, reservation, guest, service_user, now_ms):
	"""Claims must come from the trusted server verifier, never request JSON."""
	if (
		not isinstance(claims, dict)
		or claims.get("verified") is not True
		or claims.get("company") != company
		or claims.get("property") != property
		or claims.get("reservation") != reservation
		or claims.get("guest") != guest
		or claims.get("service_user") != service_user
		or not claims.get("binding_ref")
		or not claims.get("channel_ref")
		or not isinstance(claims.get("expires_ms"), int)
		or claims["expires_ms"] <= now_ms
	):
		raise PinDenied("guest_not_verified")


def in_window(start_ms, end_ms, now_ms):
	if not int(start_ms) <= now_ms < int(end_ms):
		raise PinDenied("outside_stay_window")
