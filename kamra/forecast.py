"""Occupancy and room revenue forecast.

Every Kamra gets a baseline worked out here from the property's own history: nights
on the books are the floor, plus what the same weekday sold over recent weeks and the
same night last year. No key, no network.

The AI time-series forecast (a Mistral model through OpenRouter) replaces the
baseline when there is an OpenRouter key; if the model call fails the baseline is
shown instead. The key comes from:
- Kamra Cloud sets `kamra_forecast_api_key` in each site's config (our key).
- A self-hosted Kamra sets that too, or uses the property's AI assistant key when
  the assistant points at OpenRouter (Settings -> AI assistant).

What leaves the hotel: daily totals only (date, rooms sold, room revenue, rooms
already booked ahead). No guest names, contacts or reservation ids.

The model's answer is checked before anyone sees it: one row per asked date,
occupancy within 0-100 and never below what is already booked, a low <= mid <= high
band, revenue not negative. Anything else is refused, not shown.
"""

import json

import frappe
import requests
from frappe.utils import add_days, cint, flt, getdate, nowdate

from kamra.authz import require_perm

OPENROUTER = "https://openrouter.ai/api/v1"
DEFAULT_MODEL = "mistralai/mistral-small-2603"
HISTORY_DAYS = 400  # a year back plus the weeks around it, for seasonality
MAX_DAYS = 90
CACHE_SECONDS = 6 * 3600
TIMEOUT = 90
WEEKS_BACK = 8  # same-weekday samples for the baseline


def _credentials(property: str) -> tuple[str | None, str]:
	key = frappe.conf.get("kamra_forecast_api_key")
	model = frappe.conf.get("kamra_forecast_model") or DEFAULT_MODEL
	if key:
		return key, model
	from kamra.assistant import _settings

	s = _settings(property)
	if s and "openrouter.ai" in (s.base_url or ""):
		return s.get_password("api_key", raise_exception=False), model
	return None, model


def _history(property: str, start, end) -> dict[str, dict]:
	"""Rooms sold and room revenue per posted day, from folios (as the flash)."""
	rows = frappe.db.sql(
		"""SELECT fc.posting_date AS d,
		          COUNT(DISTINCT COALESCE(fc.reservation, f.reservation)) AS sold,
		          COALESCE(SUM(fc.amount), 0) AS rev
		   FROM `tabFolio Charge` fc JOIN `tabFolio` f ON fc.parent = f.name
		   WHERE f.property = %(p)s AND fc.charge_type = 'Room'
		     AND fc.posting_date BETWEEN %(s)s AND %(e)s
		   GROUP BY fc.posting_date""",
		{"p": property, "s": str(start), "e": str(end)},
		as_dict=True,
	)
	return {str(r.d): {"sold": int(r.sold or 0), "rev": round(flt(r.rev))} for r in rows}


def _on_books(property: str, dates: list[str]) -> dict[str, int]:
	"""Rooms already booked for each future night."""
	if not dates:
		return {}
	rows = frappe.db.sql(
		"""SELECT check_in_date, check_out_date FROM `tabReservation`
		   WHERE property = %(p)s AND status IN ('Confirmed', 'Checked In')
		     AND check_in_date <= %(e)s AND check_out_date > %(s)s""",
		{"p": property, "s": dates[0], "e": dates[-1]},
		as_dict=True,
	)
	out = dict.fromkeys(dates, 0)
	for r in rows:
		for d in dates:
			if str(r.check_in_date) <= d < str(r.check_out_date):
				out[d] += 1
	return out


def _prompt(rooms: int, currency: str, history: dict, horizon: list[str], booked: dict) -> list[dict]:
	hist = "\n".join(
		f"{d},{getdate(d).strftime('%a')},{v['sold']},{v['rev']}" for d, v in sorted(history.items())
	)
	ahead = "\n".join(f"{d},{getdate(d).strftime('%a')},{booked[d]}" for d in horizon)
	system = (
		"You are a hotel revenue analyst. Forecast nightly occupancy and room revenue "
		"from the history given. Use the weekly pattern, the same dates last year and the "
		"recent trend. Rooms already booked are a floor: final occupancy is never below them. "
		"Answer with JSON only, no prose outside it."
	)
	user = (
		f"Hotel with {rooms} rooms. Currency {currency}.\n"
		"History, one row per night with any room sold (nights missing sold nothing):\n"
		f"date,weekday,rooms_sold,room_revenue\n{hist}\n\n"
		"Nights to forecast, with rooms already booked:\n"
		f"date,weekday,rooms_booked\n{ahead}\n\n"
		'Return {"days":[{"date":"YYYY-MM-DD","occupancy_pct":n,"occupancy_low":n,'
		'"occupancy_high":n,"room_revenue":n}],"summary":"two short sentences for the '
		'hotel owner"} with exactly one entry per night to forecast. Percentages 0-100.'
	)
	return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def check(raw: dict, horizon: list[str], booked: dict, rooms: int) -> dict:
	"""The model's JSON, checked and tidied; throws on anything unusable."""
	days = {str(d.get("date")): d for d in (raw.get("days") or []) if isinstance(d, dict)}
	if set(days) != set(horizon):
		frappe.throw("The forecast came back without every date asked for. Try again.")
	out = []
	for d in horizon:
		r = days[d]
		floor = round(100 * booked.get(d, 0) / rooms, 1) if rooms else 0
		mid = min(100.0, max(floor, flt(r.get("occupancy_pct"))))
		low = min(mid, max(floor, flt(r.get("occupancy_low"), mid)))
		high = min(100.0, max(mid, flt(r.get("occupancy_high"), mid)))
		out.append(
			{
				"date": d,
				"booked": booked.get(d, 0),
				"on_books_pct": floor,
				"occupancy_pct": round(mid, 1),
				"occupancy_low": round(low, 1),
				"occupancy_high": round(high, 1),
				"room_revenue": round(max(0.0, flt(r.get("room_revenue")))),
			}
		)
	return {"days": out, "summary": str(raw.get("summary") or "")[:600]}


def baseline(history: dict, horizon: list[str], booked: dict, rooms: int, today) -> dict:
	"""Forecast without a model: per night, the same weekday over the last weeks and the
	same night last year (364 days back, same weekday) give a low/mid/high; what is
	booked is the floor. Revenue is mid rooms at the history's average rate.

	Only nights from the first recorded sale on are compared: before it the hotel was
	not selling through Kamra yet. A night without a sale after it was empty."""
	today = getdate(today)
	sold = sum(v["sold"] for v in history.values())
	adr = sum(v["rev"] for v in history.values()) / sold if sold else 0
	first = min((d for d, v in history.items() if v["sold"]), default="")
	days = []
	for d in horizon:
		day = getdate(d)
		# ponytail: plain mean of past occupancy; weighting by recency would sharpen it
		back = [add_days(day, -7 * k) for k in range(1, 60) if add_days(day, -7 * k) < today][:WEEKS_BACK]
		back.append(add_days(day, -364))
		back = [b for b in back if str(b) >= first]
		occ = [100 * history.get(str(b), {}).get("sold", 0) / rooms for b in back if rooms]
		mid = sum(occ) / len(occ) if occ else 0
		mid_rooms = max(booked.get(d, 0), rooms * min(mid, 100) / 100)
		days.append(
			{
				"date": d,
				"occupancy_pct": mid,
				"occupancy_low": min(occ, default=0),
				"occupancy_high": max(occ, default=0),
				"room_revenue": mid_rooms * adr,
			}
		)
	return check(
		{
			"days": days,
			"summary": "Baseline from your own history: nights on the books plus what the same "
			"weekday sold in recent weeks and the same night last year.",
		},
		horizon,
		booked,
		rooms,
	)


def _model(key: str, model: str, rooms, currency, history, horizon, booked) -> dict:
	resp = requests.post(
		f"{OPENROUTER}/chat/completions",
		timeout=TIMEOUT,
		headers={
			"Authorization": f"Bearer {key}",
			"Content-Type": "application/json",
			"HTTP-Referer": "https://kamrapms.com",
			"X-Title": "Kamra PMS forecast",
		},
		json={
			"model": model,
			"temperature": 0,
			"response_format": {"type": "json_object"},
			"messages": _prompt(rooms, currency, history, horizon, booked),
		},
	)
	if resp.status_code != 200:
		frappe.throw(f"Forecast provider error ({resp.status_code}): {resp.text[:200]}")
	try:
		text = resp.json()["choices"][0]["message"]["content"] or ""
		raw = json.loads(text[text.find("{") : text.rfind("}") + 1])
	except (KeyError, IndexError, ValueError):
		frappe.throw("The forecast came back unreadable. Try again.")
	return check(raw, horizon, booked, rooms)


@frappe.whitelist()
@require_perm("Property", "view_flash")
def occupancy_forecast(property: str, days: int = 30, refresh: int = 0):
	"""Forecast the next `days` nights (1-90). Cached for six hours per property."""
	days = max(1, min(MAX_DAYS, cint(days) or 30))
	today = getdate(nowdate())
	ck = f"kamra:forecast:{property}:{today}:{days}"
	if not cint(refresh) and (hit := frappe.cache().get_value(ck)):
		return hit

	rooms = frappe.db.count("Room", {"property": property})
	if not rooms:
		frappe.throw("Add rooms to this property before forecasting.")

	horizon = [str(add_days(today, i)) for i in range(days)]
	history = _history(property, add_days(today, -HISTORY_DAYS), add_days(today, -1))
	booked = _on_books(property, horizon)
	currency = frappe.db.get_value("Property", property, "currency") or ""

	result = {
		"total_rooms": rooms,
		"currency": currency,
		"history_nights": len(history),
		"generated": frappe.utils.now(),
	}
	key, model = _credentials(property)
	if key:
		try:
			result.update(
				source="model", model=model, **_model(key, model, rooms, currency, history, horizon, booked)
			)
			frappe.cache().set_value(ck, result, expires_in_sec=CACHE_SECONDS)
			return result
		except Exception:
			frappe.clear_messages()
			frappe.log_error(title="Forecast model failed, baseline shown")
	result.update(source="baseline", reason="model_failed" if key else "no_key")
	return {**result, **baseline(history, horizon, booked, rooms, today)}
