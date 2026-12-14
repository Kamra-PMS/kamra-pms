"""Recreation reads that used to query per slot or per membership.

treatment_availability reads the day once and works the half hours out
in Python; it must give exactly what the old per-slot queries gave. The
membership lists read plans in one go.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, time, timedelta

import frappe
from frappe.utils import add_days, cint, getdate, nowdate

from kamra import recreation
from kamra.tests.audit_fixtures import PROP_A, TODAY, d
from kamra.tests.test_recreation import RecreationBase


# ── the implementation before this change, kept as the reference ────────────

def _old_therapist_problem(therapist, starts, ends, treatment=None):
	starts, ends = recreation._dt(starts), recreation._dt(ends)
	name = frappe.db.get_value("Recreation Therapist", therapist, "therapist_name") or therapist
	if treatment:
		skills = set(frappe.get_all("Recreation Treatment Item", pluck="treatment", filters={
			"parent": therapist, "parenttype": "Recreation Therapist", "parentfield": "skills"}))
		inside = set(frappe.get_all("Recreation Treatment Item", pluck="treatment", filters={
			"parent": treatment, "parenttype": "Recreation Treatment", "parentfield": "includes"}))
		if skills and treatment not in skills and not (inside and inside <= skills):
			return f"{name} does not give that treatment."
	limited, rows = recreation._hours_on(therapist, starts.date())
	if any(r.kind == "Day off" for r in rows):
		return f"{name} is off that day."
	s = starts.time()
	e = ends.time() if ends.date() == starts.date() else time(23, 59, 59)
	win = recreation._window
	if limited and not any(win(r)[0] <= s and e <= win(r)[1] for r in rows if r.kind == "Work"):
		return f"{name} is not working then."
	for r in rows:
		if r.kind == "Break" and win(r)[0] < e and win(r)[1] > s:
			return f"{name} is on a break then."
	return None


def _old_treatment_availability(treatment, day=None, therapist=None):
	tr = frappe.get_doc("Recreation Treatment", treatment)
	fac = frappe.get_doc("Recreation Facility", tr.facility)
	day = getdate(day or nowdate())
	opens = recreation.as_time(fac.opens) or time(0, 0)
	closes = recreation.as_time(fac.closes) or time(23, 59, 59)
	start = datetime.combine(day, opens)
	last = datetime.combine(day if closes > opens else add_days(day, 1), closes)
	length = timedelta(minutes=max(cint(tr.duration), 5))
	staff = [therapist] if therapist else frappe.get_all(
		"Recreation Therapist", filters={"property": tr.property, "disabled": 0}, pluck="name")
	out = []
	while start + length <= last:
		end = start + length
		if recreation._overlapping("facility", fac.name, start, end, lock=False) < int(fac.capacity or 1):
			free = [t for t in staff
			        if not recreation._overlapping("therapist", t, start, end, lock=False)
			        and not _old_therapist_problem(t, start, end, treatment)]
			if free or not staff:
				out.append({"starts_at": str(start), "ends_at": str(end), "therapists": free})
		start += timedelta(minutes=30)
	return out


@contextmanager
def counted():
	"""Every SQL statement run inside, as a list."""
	seen = []
	orig = frappe.db.__class__.sql

	def sql(db, query, *a, **kw):
		seen.append(str(query))
		return orig(db, query, *a, **kw)
	frappe.db.__class__.sql = sql
	try:
		yield seen
	finally:
		frappe.db.__class__.sql = orig


class RecreationPerfTest(RecreationBase):

	def facility(self, name, **kw):
		return frappe.get_doc({
			"doctype": "Recreation Facility", "property": PROP_A, "facility_name": name,
			"category": "Spa", "capacity": 1, "access": "Paid", "price": 0, "status": "Open",
			"opens": "09:00:00", "closes": "21:00:00", **kw}).insert(ignore_permissions=True).name

	def booking(self, room, therapist, at, minutes, status="Confirmed"):
		starts = recreation._dt(at)
		frappe.get_doc({
			"doctype": "Recreation Booking", "property": PROP_A, "facility": room,
			"therapist": therapist, "starts_at": starts,
			"ends_at": starts + timedelta(minutes=minutes), "customer": self.who,
			"who": "UT Perf", "status": status, "price": 0}).insert(ignore_permissions=True)

	def test_availability_matches_the_old_queries_with_far_fewer_of_them(self):
		room = self.facility("UT Perf Room")
		other = self.facility("UT Perf Other", capacity=3)
		save_tr = recreation.save_treatment
		massage = save_tr(PROP_A, "UT Perf Massage", 60, 1500, room)["name"]
		facial = save_tr(PROP_A, "UT Perf Facial", 30, 900, room)["name"]
		package = save_tr(PROP_A, "UT Perf Day", 0, 2000, room, kind="Package",
		                  includes=[massage, facial])["name"]
		weekday = recreation.WEEKDAYS[getdate(d(1)).weekday()]
		th = recreation.save_therapist
		ana = th(PROP_A, "UT Ana", skills=[massage], hours=[
			{"kind": "Work", "starts": "09:00", "ends": "17:00"},
			{"kind": "Break", "starts": "13:00", "ends": "14:00"}])["name"]
		bo = th(PROP_A, "UT Bo")["name"]  # every treatment, no set hours
		cy = th(PROP_A, "UT Cy", skills=[facial])["name"]  # lacks massage
		di = th(PROP_A, "UT Di", hours=[{"kind": "Day off", "on_date": d(1)}])["name"]
		ed = th(PROP_A, "UT Ed", skills=[massage, facial], hours=[
			{"kind": "Work", "weekday": weekday, "starts": "12:00", "ends": "20:30"},
			{"kind": "Break", "on_date": d(1), "starts": "15:30", "ends": "16:00"},
			{"kind": "Work", "on_date": d(2), "starts": "09:00", "ends": "11:00"}])["name"]
		th(PROP_A, "UT Gone", disabled=1)
		self.who = recreation.register_customer(PROP_A, "UT Perf")["name"]
		self.booking(room, None, f"{d(1)} 10:00:00", 60)
		self.booking(room, ana, f"{d(1)} 15:00:00", 45, "Pending")
		self.booking(room, None, f"{d(1)} 18:00:00", 60, "Cancelled")  # holds nothing
		self.booking(other, bo, f"{d(1)} 11:00:00", 90, "Checked In")
		self.booking(other, ed, f"{d(1)} 19:00:00", 30, "No Show")  # holds nothing
		self.booking(other, ed, f"{d(1)} 17:00:00", 30, "Completed")

		cases = [(massage, d(1), None), (facial, d(1), None), (package, d(1), None),
		         (massage, d(1), ed), (massage, d(2), None), (facial, d(1), cy)]
		for case in cases:
			with counted() as before:
				old = _old_treatment_availability(*case)
			with counted() as after:
				new = recreation.treatment_availability(*case)
			self.assertEqual(new, old, case)
			self.assertLessEqual(len(after), 10, case)
			print(f"treatment_availability{case}: {len(before)} queries before, {len(after)} after")
		# the fixture does exercise each rule
		day = {s["starts_at"][11:16]: set(s["therapists"])
		       for s in recreation.treatment_availability(massage, d(1))}
		self.assertEqual(day["09:00"], {ana, bo})  # cy lacks it, di is off, ed starts at 12
		self.assertNotIn("10:00", day)  # room taken
		self.assertEqual(day["11:00"], {ana})  # bo is in the other room
		self.assertEqual(day["13:00"], {bo, ed})  # ana's break
		self.assertNotIn("15:00", day)  # ana's pending booking holds the room
		self.assertEqual(day["16:30"], {bo})  # ana stops at 17, ed's completed one
		self.assertIn("18:00", day)  # a cancelled booking holds nothing
		self.assertEqual(day["19:00"], {bo, ed})  # nor does a no-show
		self.assertEqual(max(day), "20:00")

	def test_free_times_without_queries(self):
		at = datetime(2031, 3, 13, 9)
		h = timedelta(hours=1)
		with counted() as seen:
			out = recreation.free_times(at, at + 2 * h, h, 2, [(at, at + h), (at, at + h)],
			                            [], [], {}, {})
		self.assertEqual(seen, [])
		self.assertEqual([s["starts_at"][11:16] for s in out], ["10:00"])  # 09:30 still overlaps

	def test_membership_lists_read_plans_once(self):
		gym = self.gym.name
		pool = self.facility("UT Perf Pool", category="Pool")
		plans = [
			recreation.save_plan(PROP_A, "UT All", "Month", 1000)["name"],
			recreation.save_plan(PROP_A, "UT Ten", "Month", 800, visit_limit=10)["name"],
			frappe.get_doc({"doctype": "Recreation Plan", "property": PROP_A, "plan_name": "UT Two",
			                "period": "Month", "price": 900, "visit_limit": 4, "facility": gym,
			                "facilities": [{"facility": pool}]}).insert(ignore_permissions=True).name,
		]
		who = recreation.register_customer(PROP_A, "UT Many")["name"]
		for plan in plans:
			recreation.sell_membership(who, plan, starts_on=TODAY)

		def plan_queries(fn, *a):
			with counted() as seen:
				out = fn(*a)
			return out, [q for q in seen if "tabRecreation Plan" in q]
		rows, q = plan_queries(recreation._memberships, who, pool)
		self.assertLessEqual(len(q), 2)
		got = {r["plan_name"]: (r["visits_left"], r["facilities"], r["opens_here"]) for r in rows}
		label = {gym: "UT Gym", pool: "UT Perf Pool"}
		self.assertEqual(got, {"UT All": (None, [], True), "UT Ten": (10, [], True),
		                       "UT Two": (4, [label[f] for f in sorted(label)], True)})
		from kamra.recreation_reports import get_report
		for report in ("expiring", "memberships", "revenue_facility"):
			out, q = plan_queries(get_report, PROP_A, report, TODAY, add_days(TODAY, 40), pool)
			self.assertLessEqual(len(q), 2, report)
		out = get_report(PROP_A, "expiring", TODAY, add_days(TODAY, 40), pool)
		self.assertEqual({r["plan_name"]: r["visits_left"] for r in out["rows"]},
		                 {"UT All": None, "UT Ten": 10, "UT Two": 4})
		out = get_report(PROP_A, "expiring", TODAY, add_days(TODAY, 40), self.facility("UT Perf Sauna"))
		self.assertEqual({r["plan_name"] for r in out["rows"]}, {"UT All", "UT Ten"})
