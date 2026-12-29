"""Give the demo hotel its sales side: travel agents, company accounts,
rate plans, a priced calendar, offers, targets, suppliers and bookings for
the coming weeks.

Runs after seed_history (its companies and past stays come first). Every
booking, price, budget and bill goes through the same function the screens
call, so rate guardrails, taxes, commissions and logs are the real ones.

    bench --site <demo> execute kamra.scripts.seed_commercial.execute

Only for the demo property, and idempotent: rows already there are left alone.
"""

from __future__ import annotations

import frappe
from frappe.utils import add_days, add_months, getdate, nowdate

PROPERTY = "Kamra Demo Palace"
CALENDAR_DAYS = 45

# (name, type, commission %, contact)
AGENTS = [
	("Palm Route Travels", "Travel Agent", 10, "Meera Pillai"),
	("Coastline Holidays", "Tour Operator", 12, "Arjun Nair"),
	("Deccan Trails", "Tour Operator", 15, "Sunita Rao"),
	("Silver Compass Tours", "Travel Agent", 8, "Imran Sheikh"),
	("Meridian Corporate Desk", "Corporate Desk", 5, "Leena Thomas"),
]

# (name, contact, credit limit, credit days); the first three are seed_history's
COMPANIES = [
	("Northwind Logistics", "Rakesh Menon", 150000, 15),
	("Bluepeak Software", "Divya Krishnan", 300000, 30),
	("Sahyadri Pharma", "Vikram Patil", 100000, 7),
	("Lotus Textiles", "Kiran Shah", 200000, 30),
	("Harbour Engineering", "Joel D'Souza", 250000, 45),
	("Greenleaf Foods", "Asha Hegde", 80000, 15),
]

# (code, name, percent off BAR, cancellation policy)
RATE_PLANS = [
	("ADV", "Advance purchase", -15, "Full payment at booking. Non-refundable."),
	("WEEK", "Weekly stay", -18, "Free cancellation up to 7 days before arrival."),
	("AGENT", "Travel agent rate", -12, "Free cancellation up to 3 days before arrival."),
	("FLEX", "Fully flexible", 8, "Free cancellation until 6 pm on the day of arrival."),
]

# best available rate by weekday, as a share of the base price (Mon=0)
WEEKDAY = [0.95, 0.92, 0.95, 1.0, 1.18, 1.28, 1.08]

# (guest, days ahead, nights, room type, source, agent, company, plan, segment)
BOOKINGS = [
	("Ritu Malhotra", 2, 2, "DLX", "Phone", "Palm Route Travels", None, "AGENT", "Leisure"),
	("Stefan Keller", 3, 4, "STD", "Manual", "Coastline Holidays", None, "AGENT", "Leisure"),
	("Prakash Iyer", 4, 1, "STD", "Phone", None, "Lotus Textiles", "CORP", "Corporate"),
	("Fatima Noor", 5, 3, "DLX", "Website", None, None, "BAR", "Leisure"),
	("Oliver Grant", 6, 2, "STD", "Manual", "Silver Compass Tours", None, "AGENT", "Leisure"),
	("Nandini Rao", 8, 2, "DLX", "Phone", None, "Harbour Engineering", "CORP", "Corporate"),
	("Hiroshi Mori", 9, 3, "STD", "Manual", "Deccan Trails", None, "AGENT", "Leisure"),
	("Geeta Menon", 11, 2, "STD", "Website", None, None, "ADV", "Leisure"),
	("Samuel Osei", 12, 1, "DLX", "Phone", "Meridian Corporate Desk", "Greenleaf Foods", "CORP", "Corporate"),
	("Laura Bianchi", 23, 7, "STD", "Website", None, None, "WEEK", "Long Stay"),
	("Arvind Shenoy", 25, 2, "DLX", "Phone", "Palm Route Travels", None, "AGENT", "Leisure"),
	("Claire Dubois", 29, 3, "DLX", "Website", None, None, "FLEX", "Leisure"),
]

# (vendor, category, terms, bill amount before tax, tax %, days since the bill, approve)
VENDORS = [
	("Fresh Basket Supplies", "Food & Beverage Supplies", 15, 42600, 5, 24, True),
	("Pearl Linen Services", "Linen & Laundry", 30, 18900, 18, 12, True),
	("City Power Company", "Utilities", 10, 63400, 18, 8, True),
	("Cool Air Maintenance", "Repairs & Maintenance", 30, 11500, 18, 3, False),
]


def _new(doctype: str, keys: dict, **values) -> str:
	"""Insert the row unless one with these keys is there."""
	name = frappe.db.get_value(doctype, keys)
	return name or frappe.get_doc(
		{"doctype": doctype, **keys, **values}).insert(ignore_permissions=True).name


def _agents() -> None:
	for i, (name, kind, pct, contact) in enumerate(AGENTS):
		_new("Travel Agent", {"agent_name": name}, agent_type=kind, commission_pct=pct,
		     contact_name=contact, contact_phone=f"+91 98450 1100{i}",
		     contact_email=f"bookings{i + 1}@example.com")


def _rate_plans() -> None:
	for code, name, pct, policy in RATE_PLANS:
		_new("Rate Plan", {"property": PROPERTY, "code": code}, rate_plan_name=name,
		     modifier_type="Percent", modifier_value=pct, cancellation_policy=policy)


def _companies() -> None:
	plan = frappe.db.get_value("Rate Plan", {"property": PROPERTY, "code": "CORP"})
	for i, (name, contact, limit, days) in enumerate(COMPANIES):
		company = _new("Corporate Account", {"company_name": name}, credit_allowed=1)
		frappe.db.set_value("Corporate Account", company, {
			"contact_name": contact, "contact_phone": f"+91 98860 2200{i}",
			"contact_email": f"accounts{i + 1}@example.com", "negotiated_rate_plan": plan})
		account = _new("City Ledger Account", {"property": PROPERTY, "company": company},
		               account_number=f"AR-{name[:20]}", use_default_credit_days=0,
		               credit_days=days, balance=0)
		frappe.db.set_value("City Ledger Account", account, "credit_limit", limit)


def _calendar() -> None:
	"""A price of its own for every night, the way a revenue manager sets BAR."""
	from kamra.rates import set_night_prices

	today = nowdate()
	if frappe.db.exists("Season", {"property": PROPERTY, "adjustment_type": "Absolute",
	                               "start_date": add_days(today, CALENDAR_DAYS - 1)}):
		return
	by_price: dict[int, list] = {}
	for rt in frappe.get_all("Room Type", filters={"property": PROPERTY, "disabled": 0},
	                         fields=["name", "base_price"]):
		# the nights before these stay free for the pricing advice, which
		# leaves a night someone priced by hand alone
		for n in range(8, CALENDAR_DAYS):
			day = add_days(today, n)
			price = int(round(float(rt.base_price) * WEEKDAY[getdate(day).weekday()] / 50) * 50)
			by_price.setdefault(price, []).append({"room_type": rt.name, "date": day})
	for price, nights in by_price.items():
		_step(set_night_prices, PROPERTY, nights, price=price)


def _offers() -> None:
	today = nowdate()
	for rule, days, pct in (("Early bird", 30, 12), ("Last minute", 1, 8)):
		_new("Booking Window Discount", {"property": PROPERTY, "rule": rule},
		     days=days, discount_type="Percent", value=pct)
	for nights, pct in ((5, 8), (10, 15)):
		_new("Long Stay Discount", {"property": PROPERTY, "min_nights": nights},
		     discount_percent=pct)
	_new("Holiday Package", {"property": PROPERTY, "package_name": "Garden City Weekend"},
	     room_type=f"{PROPERTY}-DLX", start_date=add_days(today, 30),
	     end_date=add_days(today, 75), package_nights=2, price_1_pax=9800,
	     price_2_pax=11500, extra_adult_price=2400, child_price=1200,
	     extra_night_percent=90, advance_percent=30, ota_strategy="None",
	     inclusions="Breakfast and one dinner for two, a Lalbagh garden walk, late check-out")
	_new("Rate Restriction", {"property": PROPERTY, "restriction_name": "Suites: two nights at weekends"},
	     room_type=f"{PROPERTY}-STE", start_date=today, end_date=add_days(today, 60),
	     days_of_week="fri, sat", min_nights=2)


def _pricing_advice() -> None:
	"""Dynamic pricing in Manual: it recommends, the GM approves or rejects."""
	from kamra.engines import run_engine, set_engine_config
	from kamra.engines.builtin import ENGINES

	engine = next(e for e in ENGINES.values() if e.label == "Demand pricing")
	set_engine_config(PROPERTY, engine.id, "manual")
	run_engine(PROPERTY, engine.id)


def _budgets() -> None:
	from kamra.reports import save_budget

	for n, revenue, occupancy, adr in (
			(-2, 1850000, 64, 3900), (-1, 2050000, 68, 4100), (0, 2350000, 74, 4400),
			(1, 2150000, 70, 4200), (2, 2000000, 67, 4100)):
		period = str(getdate(add_months(nowdate(), n)))[:7]
		if not frappe.db.exists("Revenue Budget", {"property": PROPERTY, "period": period}):
			save_budget(PROPERTY, period, revenue, occupancy, adr, round(adr * occupancy / 100))


def _bookings() -> None:
	from kamra.api import create_booking

	for i, (guest, ahead, nights, rt, source, agent, company, plan, segment) in enumerate(BOOKINGS):
		arrive = add_days(nowdate(), ahead)
		_step(create_booking, PROPERTY, f"{PROPERTY}-{rt}", arrive, add_days(arrive, nights),
		      guest, phone=f"+91 97400 330{i:02d}", source=source, travel_agent=agent,
		      company=company, rate_plan=f"{PROPERTY}-{plan}", market_segment=segment,
		      idempotency_key=f"seed-commercial-{i}")


def _suppliers() -> None:
	from kamra.payables import approve_vendor_bill, create_vendor_bill, save_vendor

	for name, category, terms, amount, tax, ago, approve in VENDORS:
		if frappe.db.exists("Vendor", {"property": PROPERTY, "vendor_name": name}):
			continue
		save_vendor(PROPERTY, name, category, terms, contact_name="Accounts desk")
		vendor = frappe.db.get_value("Vendor", {"property": PROPERTY, "vendor_name": name})
		create_vendor_bill(PROPERTY, vendor, add_days(nowdate(), -ago), amount, tax,
		                   bill_number=f"{name[:3].upper()}-{1040 + ago}")
		if approve:
			approve_vendor_bill(frappe.db.get_value("Vendor Bill", {"vendor": vendor}))


def _step(fn, *args, **kwargs) -> bool:
	"""One part that fails is logged and leaves the others standing."""
	try:
		fn(*args, **kwargs)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- each seeded part is kept on its own
		return True
	except Exception:
		frappe.db.rollback()
		frappe.log_error(title=f"seed_commercial: {fn.__name__}")
		return False


def execute() -> dict:
	if not frappe.db.exists("Property", PROPERTY):
		return {"skipped": "no demo property"}
	# bookings before offers, so an agent's guest keeps the agent's price
	done = {fn.__name__.strip("_"): _step(fn) for fn in (
		_agents, _rate_plans, _companies, _calendar, _bookings, _offers, _budgets,
		_suppliers, _pricing_advice)}
	print(f"seed_commercial: {done}")
	return done
