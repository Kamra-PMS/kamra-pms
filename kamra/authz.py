"""Endpoint authorization - Frappe checks doctype permissions on ORM
paths, but raw-SQL reads and db.set_value writes sail past them. Every
whitelisted Kamra endpoint therefore declares who may call it - and,
for staff restricted to some properties, which properties it may touch."""

import inspect
import json
from collections.abc import Set
from contextlib import contextmanager
from functools import wraps

import frappe
from frappe import _
from frappe.utils import cint, now_datetime

ADMIN = ("System Manager", "Administrator", "Hotel Admin")

# IT / site admins only - deliberately EXCLUDES the Hotel Admin business role.
# For user management, developer settings and API keys.
IT_ADMIN = ("System Manager", "Administrator")

# defaults - each property can change them in Settings -> Finance
PIN_MAX_ATTEMPTS = 5
PIN_LOCK_MINUTES = 15


def _pin_policy(property: str | None) -> tuple[int, int]:
	"""(max wrong attempts, lock / unlock-window minutes) for a property."""
	from kamra.settings import get_setting
	return (int(get_setting(property, "pin_max_attempts", PIN_MAX_ATTEMPTS)),
	        int(get_setting(property, "pin_lock_minutes", PIN_LOCK_MINUTES)))


@contextmanager
def act_as(user: str):
	"""Run a block as another user (e.g. the governed agent@kamra.local) and
	hand the caller's own session back untouched afterwards.

	Switching user rewrites the live session in place - sid becomes the
	user name and session.data (csrf_token, expiry, ...) is wiped. A plain
	set_user(me) afterwards keeps the user but not the rest, and Frappe's
	after-request Session.update() then caches that wiped record under the
	real sid: the staff member's next call resolves to "User None" and the
	SPA drops to the login screen. Snapshot and restore the session instead.

	A switched-off (or deleted) user is refused: nothing runs as them."""
	from kamra.session_guard import user_is_active
	if not user_is_active(user):
		frappe.throw(_("User {0} is disabled").format(user), frappe.AuthenticationError)
	session = frappe.local.session
	saved = dict(session)
	form_dict = frappe.local.form_dict
	# who the block runs for: a payment taken inside goes on that person's
	# own till (cashier._till_owner). The outermost caller wins when nested.
	on_behalf = frappe.flags.kamra_on_behalf_of
	frappe.flags.kamra_on_behalf_of = on_behalf or saved.get("user")
	frappe.set_user(user)  # nosemgrep: frappe-setuser -- callers authorize first and scope what runs as this user
	try:
		yield
	finally:
		frappe.flags.kamra_on_behalf_of = on_behalf
		frappe.set_user(saved.get("user"))  # nosemgrep: frappe-setuser -- restoring the caller's own user
		session.clear()
		session.update(saved)
		frappe.local.form_dict = form_dict


# Frappe's background jobs that save records the way a Desk edit does
GENERIC_EDIT_JOBS = frozenset({
	"frappe.desk.doctype.bulk_update.bulk_update._bulk_action",
	"frappe.core.doctype.data_import.data_import.start_import",
})


def generic_edit() -> bool:
	"""True while the request being served is Frappe's own document API - a
	Desk save, /api/resource, /api/v2/document, frappe.client.* - and not a
	Kamra endpoint. A controller asks this to keep what only Kamra's code may
	write (the money on a bill, the till's records) out of reach of a plain
	edit, whatever DocPerm the role holds. Frappe's bulk edit (20+ records)
	and Data Import run as background jobs and are one too; Kamra's own jobs,
	the console and tests are not."""
	# execute_job sets frappe.local.job for every RQ job, with the dotted name
	# of the function it runs; frappe.destroy() clears it after the job.
	job = getattr(frappe.local, "job", None)
	if job:
		return job.get("method") in GENERIC_EDIT_JOBS
	request = getattr(frappe.local, "request", None)
	if not request:
		return False
	path = str(getattr(request, "path", "") or "")
	cmd = str(frappe.form_dict.get("cmd") or "")
	if cmd == "run_doc_method":
		# a Desk form button; the Bulk Update tool edits under 20 records this way
		docs = frappe.form_dict.get("docs")
		docs = frappe.parse_json(docs) if isinstance(docs, str) else docs
		return (frappe.form_dict.get("dt") or (docs or {}).get("doctype")) == "Bulk Update"
	# /api/v2/method/<name> does not set cmd, so the path is read as well
	return (cmd.startswith("frappe.")
	        or "/method/frappe." in path
	        or path.startswith(("/api/resource/", "/api/v1/resource/", "/api/v2/document/")))


def require_it_admin(fn):
	"""Stricter than require_roles: System / site administrators only, not the
	Hotel Admin (GM) business role. Place below @frappe.whitelist()."""

	@wraps(fn)
	def guarded(*args, **kwargs):
		if not set(IT_ADMIN) & set(frappe.get_roles()):
			frappe.throw(
				"Needs a System / site administrator (IT).", frappe.PermissionError)
		return fn(*args, **kwargs)

	return guarded


# Endpoint argument name -> the doctype(s) it names. Each carries a
# `property` link, so the guard can tell which hotel a call reaches into.
# Several candidates are tried in order (their naming series don't collide).
SCOPED_ARGS = {
	"reservation": ("Reservation", "POS Table Reservation"),
	"to_reservation": ("Reservation",),
	"folio": ("Folio",), "from_folio": ("Folio",), "to_folio": ("Folio",),
	"folios": ("Folio",), "to_folios": ("Folio",),
	"allowance_request": ("Allowance Request",),
	"vendor": ("Vendor",),
	"group_booking": ("Group Booking",), "group": ("Group Booking",),
	"order": ("POS Order", "Laundry Order"),
	"outlet": ("POS Outlet",),
	"room": ("Room",), "new_room": ("Room",),
	"task": ("Housekeeping Task", "Banquet Function Task"),
	"function": ("Venue Booking",),
	"venue": ("Venue",),
	"menu": ("Banquet Menu",),
	"menu_item": ("Menu Item",),
	"service_item": ("Banquet Service Item",),
	"ingredient": ("Ingredient",),
	"session": ("Cashier Session",),
	"cashier_terminal": ("Cashier Terminal",), "to_terminal": ("Cashier Terminal",),
	"cash_office": ("Cashier Terminal",), "transfer": ("Cash Transfer",),
	"ticket": ("Service Ticket",),
	"account": ("City Ledger Account",),
	"decision": ("Agent Decision",),
	"connection": ("Channel Manager Connection", "Channel Provider Connection"),
	# hotel phones (kamra.phones)
	"wakeup": ("Wake-up Call",), "phone_call": ("Phone Call",), "phone_rate": ("Phone Rate",),
	"phone_extension": ("Phone Extension",), "emergency_call": ("Phone Emergency Call",),
	# chain-wide: checked by stay history (assert_guest_access), not a link
	"guest": ("Guest",),
}


def restricted_properties(user: str | None = None) -> set[str] | None:
	"""The properties the user (default: current) is limited to by Frappe
	User Permissions, or None when they aren't restricted (they see them all).
	Opt-in strict scope requires everyone but Administrator / System Manager
	to have explicit Property permissions."""
	from frappe.core.doctype.user_permission.user_permission import get_user_permissions
	user = user or frappe.session.user
	perms = get_user_permissions(user).get("Property")
	if perms:
		return {p.get("doc") for p in perms}
	if _strict_scope() and not (user == "Administrator" or "System Manager" in frappe.get_roles(user)):
		return set()
	return None


def _strict_scope() -> bool:
	return bool(cint(frappe.conf.get("kamra_strict_property_scope")))


# Housekeeping reads bookings to prepare rooms where the property allows it
# (setting hk_sees_bookings, on by default). The guest's ID scan, signature,
# key cards and check-in link are permlevel 1 and never theirs.
HOUSEKEEPING = frozenset({"Housekeeping", "Housekeeping Supervisor"})


def _housekeeping_only(user: str | None = None) -> bool:
	"""The user reads bookings through a housekeeping role and no other."""
	roles = set(frappe.get_roles(user))
	return bool(roles & HOUSEKEEPING) and not (roles & perm_roles("Reservation", "read")) - HOUSEKEEPING


def housekeeping_sees_bookings(property: str | None) -> bool:
	from kamra.settings import get_setting
	return bool(cint(get_setting(property, "hk_sees_bookings")))


def property_query_conditions(user: str | None = None, doctype: str | None = None) -> str:
	"""permission_query_conditions hook for property-linked doctypes. Only
	under strict scope: a user without Property permissions then lists none,
	not every hotel. Otherwise Frappe's own User Permissions apply as before.
	A role that holds only `select` on Reservation (Frappe wants it on the row
	of a Permission Type) lists no booking; housekeeping lists none at a
	property that keeps bookings from it (hk_sees_bookings off)."""
	scope = _property_scope(user, doctype)
	if doctype != "Reservation":
		return scope
	if frappe.only_has_select_perm(doctype, user=user):
		return "1=0"
	if not _housekeeping_only(user):
		return scope
	# ponytail: one settings read per property; fine for a chain's handful of hotels
	shut = [p for p in frappe.get_all("Property", pluck="name") if not housekeeping_sees_bookings(p)]
	if not shut:
		return scope
	hidden = f"`tabReservation`.`property` NOT IN ({', '.join(frappe.db.escape(p) for p in shut)})"
	return f"{hidden} AND {scope}" if scope else hidden


def _property_scope(user: str | None, doctype: str | None) -> str:
	if not _strict_scope() or not doctype:
		return ""
	allowed = restricted_properties(user)
	if allowed is None:
		return ""
	if not allowed:
		return "1=0"
	props = ", ".join(frappe.db.escape(p) for p in sorted(allowed))
	return f"`tab{doctype}`.`property` IN ({props})"


def copilot_query_conditions(user: str | None = None, doctype: str | None = None) -> str:
	"""Copilot chats are their owner's (System Manager aside), as _own_convo
	says. Frappe's if_owner rows did this on lists until the Permission Type
	rows (which need `select`) arrived: any non-if_owner select drops the
	owner filter, so it is stated here instead (property scope is a
	separate hook alongside)."""
	user = user or frappe.session.user
	if user == "Administrator" or "System Manager" in frappe.get_roles(user):
		return ""
	return f"`tabCopilot Conversation`.`owner` = {frappe.db.escape(user)}"


def property_has_permission(doc, ptype: str | None = None, user: str | None = None,
                            debug: bool = False) -> bool:
	"""has_permission hook matching property_query_conditions for single
	records. Frappe treats a falsy return as a deny. Housekeeping opens no
	booking of a property that keeps bookings from it (select, the link's
	title, stays)."""
	if (doc.doctype == "Reservation" and ptype != "select" and _housekeeping_only(user)
	        and not housekeeping_sees_bookings(doc.get("property"))):
		return False
	if not _strict_scope():
		return True
	allowed = restricted_properties(user)
	return allowed is None or doc.get("property") in allowed


# A connection pushes and pulls one property's channel data; these doctypes
# hang from it and carry no property of their own.
_CONNECTION_DOCTYPES = ("Channel Manager Connection", "Channel Provider Connection")


def _connection_link(doctype: str) -> tuple[str, str] | None:
	"""(fieldname, connection doctype) of the doctype's link to a channel
	connection."""
	for df in frappe.get_meta(doctype).get("fields", {"fieldtype": "Link"}):
		if df.options in _CONNECTION_DOCTYPES:
			return df.fieldname, df.options
	return None


def connection_query_conditions(user: str | None = None, doctype: str | None = None) -> str:
	"""permission_query_conditions hook for doctypes that belong to a property
	through their channel connection (Channel ARI State, Channel Room
	Mapping...). Property User Permissions only bite on a Property link, so
	this applies the user's properties - restricted or strict scope - to the
	connection's: the rows of another hotel's connection are not listed."""
	allowed = restricted_properties(user)
	if allowed is None or not doctype:
		return ""
	link = _connection_link(doctype)
	if not allowed or not link:
		return "1=0"
	field, target = link
	props = ", ".join(frappe.db.escape(p) for p in sorted(allowed))
	return (f"`tab{doctype}`.`{field}` IN (SELECT `name` FROM `tab{target}`"
	        f" WHERE `property` IN ({props}))")


def connection_has_permission(doc, ptype: str | None = None, user: str | None = None,
                              debug: bool = False) -> bool:
	"""has_permission hook matching connection_query_conditions: read, write
	or create a row only if its connection is at a property the user may
	access (the connection it points to now, also on a save that moves it)."""
	allowed = restricted_properties(user)
	if allowed is None:
		return True
	link = _connection_link(doc.doctype)
	if not link:
		return False
	field, target = link
	connection = doc.get(field)
	if not connection:
		return True  # nothing to reach into yet; the link is mandatory on save
	return frappe.db.get_value(target, connection, "property") in allowed


def assert_property_access(property: str | None):
	"""Refuse a call aimed at a property the user isn't permitted for."""
	allowed = restricted_properties()
	if property and allowed is not None and property not in allowed:
		frappe.throw(f"You don't have access to {property}.",
		             frappe.PermissionError)


def assert_record_access(doctype: str, name: str | None):
	"""Same guard for a record: refuse it when it belongs to a property
	the user can't access."""
	if not name or restricted_properties() is None:
		return
	if frappe.get_meta(doctype).has_field("property"):
		assert_property_access(
			frappe.db.get_value(doctype, name, "property"))


def assert_guest_access(guest: str | None):
	"""Guest profiles are shared across the chain, so a guest has no single
	property. A restricted user may open one only if the guest has stayed
	(or is booked) at one of their properties, or has no stays yet."""
	allowed = restricted_properties()
	if not guest or allowed is None:
		return
	props = set(frappe.get_all("Reservation", filters={"guest": guest},
	                           pluck="property", distinct=True))
	if props and not props & allowed:
		frappe.throw("You don't have access to this guest.",
		             frappe.PermissionError)


def can_see_guest(guest: str | None) -> bool:
	"""assert_guest_access as a question: no error, and no message left behind
	for the screen."""
	try:
		assert_guest_access(guest)
	except frappe.PermissionError:
		frappe.clear_last_message()
		return False
	return True


def hidden_blacklist_message() -> str:
	"""The refusal for someone who may not see the blacklisted profile: neither
	who it is nor why they are listed."""
	return _("This phone number belongs to a blacklisted guest. Only a Hotel Admin "
	         "can book them, with a reason.")


def guest_scope_sql(alias: str = "g") -> tuple[str, dict]:
	"""SQL condition + params limiting a Guest query to the guests a
	restricted user may see (see assert_guest_access); ("1=1", {}) when
	the user isn't restricted."""
	allowed = restricted_properties()
	if allowed is None:
		return "1=1", {}
	return (
		f"(EXISTS (SELECT 1 FROM `tabReservation` gs WHERE gs.guest = {alias}.name"
		f" AND gs.property IN %(scope_properties)s)"
		f" OR NOT EXISTS (SELECT 1 FROM `tabReservation` gn"
		f" WHERE gn.guest = {alias}.name))",
		{"scope_properties": tuple(sorted(allowed)) or ("",)},
	)


def guest_query_conditions(user: str | None = None, doctype: str | None = None) -> str:
	"""permission_query_conditions hook for Guest. Guest has no property
	link, so User Permissions alone don't limit it: without this, Frappe's
	own REST (/api/resource/Guest, frappe.client.get_list) and Desk list
	every guest in the chain to a property-restricted user. Same rule as
	guest_scope_sql."""
	allowed = restricted_properties(user)
	if allowed is None:
		return ""
	props = ", ".join(frappe.db.escape(p) for p in sorted(allowed)) or "''"
	return (
		f"(EXISTS (SELECT 1 FROM `tabReservation` gs WHERE gs.guest = `tabGuest`.name"
		f" AND gs.property IN ({props}))"
		" OR NOT EXISTS (SELECT 1 FROM `tabReservation` gn"
		" WHERE gn.guest = `tabGuest`.name))"
	)


def guest_has_permission(doc, ptype: str | None = None, user: str | None = None,
                         debug: bool = False) -> bool:
	"""has_permission hook for Guest (single-document reads, writes and
	private ID-file downloads). Frappe treats any falsy return as a deny,
	so this must return True explicitly to allow."""
	allowed = restricted_properties(user)
	if allowed is None or not doc.name or doc.is_new():
		return True
	props = set(frappe.get_all("Reservation", filters={"guest": doc.name},
	                           pluck="property", distinct=True))
	return not props or bool(props & allowed)


# The permission that opens a guest's ID scans and photos on screen, by the
# record they hang from (api.id_document_image, guest_documents.guest_file).
_GUEST_FILES = {"Reservation": "handle_stays", "Guest": "handle_guests"}


class GuestFile:
	"""Mixed into Frappe's File (hooks.extend_doctype_class). Frappe gives a
	private file to whoever reads the record it hangs from; a guest's ID scan
	is only for who may open it on screen."""

	def is_downloadable(self):
		needs = self.is_private and _GUEST_FILES.get(self.attached_to_doctype)
		return bool(super().is_downloadable() and (not needs or frappe.has_permission(
			self.attached_to_doctype, needs, ignore_share_permissions=True)))

	def validate_private_file_access(self):
		"""A File row of one's own, with the address of the scan, is no way in."""
		super().validate_private_file_access()
		rows = self.file_url and frappe.get_all("File", pluck="name", filters={
			"file_url": self.file_url, "is_private": 1, "name": ["!=", self.name or ""]})
		if rows and not any(frappe.get_doc("File", row).is_downloadable() for row in rows):
			raise frappe.PermissionError


@frappe.whitelist()
def zip_files(files: str):
	"""Frappe's zip of several files, with only those the user may download."""
	from frappe.core.api.file import zip_files as frappe_zip
	names = [f for f in frappe.parse_json(files) if isinstance(f, str)]
	return frappe_zip(frappe.as_json([f for f in names if frappe.get_doc("File", f).is_downloadable()]))


def itinerary_query_conditions(user: str | None = None, doctype: str | None = None) -> str:
	"""permission_query_conditions hook for Itinerary. A trip has no property
	of its own; a restricted user sees it only when every leg is at a
	property they may access (kamra.crs._itinerary, same rule), and never
	while it has no leg at all (nothing says which hotel it belongs to)."""
	allowed = restricted_properties(user)
	if allowed is None:
		return ""
	props = ", ".join(frappe.db.escape(p) for p in sorted(allowed)) or "''"
	return (
		"EXISTS (SELECT 1 FROM `tabReservation` il0"
		" WHERE il0.itinerary = `tabItinerary`.name)"
		" AND NOT EXISTS (SELECT 1 FROM `tabReservation` il"
		" WHERE il.itinerary = `tabItinerary`.name"
		f" AND il.property NOT IN ({props}))"
	)


def itinerary_has_permission(doc, ptype: str | None = None, user: str | None = None,
                             debug: bool = False) -> bool:
	"""has_permission hook for Itinerary (Desk, /api/resource): same rule
	as itinerary_query_conditions. Must return True explicitly to allow."""
	allowed = restricted_properties(user)
	if allowed is None or not doc.name or doc.is_new():
		return True
	props = set(frappe.get_all("Reservation", filters={"itinerary": doc.name},
	                           pluck="property", distinct=True))
	return bool(props) and props <= allowed


def _values(value) -> list[str]:
	"""The record names in a scoped argument, read the way the endpoints read
	it (json.loads skips leading whitespace). Anything that is not a name or a
	list of names is refused: an item this guard skipped, the endpoint could
	still load (get_doc takes a filter dict too)."""
	if isinstance(value, str) and value.lstrip()[:1] in ("[", "{"):
		try:
			value = json.loads(value)
		except ValueError:
			return [value]
	if value is None:
		return []
	items = value if isinstance(value, (list, tuple)) else [value]
	# a number is a name too (a JSON body may send one); a dict, list or bool is not
	if not all(isinstance(v, (str, int, float)) and not isinstance(v, bool) for v in items):
		frappe.throw("Pass record names only.", frappe.PermissionError)
	return [str(v) for v in items]


def _enforce_property_scope(fn, args, kwargs, scope: dict):
	"""Check every argument that names a property-scoped record. A no-op
	for unrestricted users; unknown names are left for the endpoint's own
	not-found handling."""
	allowed = restricted_properties()
	if allowed is None:
		return
	try:
		bound = inspect.signature(fn).bind_partial(*args, **kwargs).arguments
	except TypeError:
		bound = kwargs
	for arg, value in bound.items():
		if arg == "property":
			assert_property_access(value if isinstance(value, str) else None)
			continue
		doctypes = scope.get(arg) or SCOPED_ARGS.get(arg)
		if not doctypes:
			continue
		if isinstance(doctypes, str):
			doctypes = (doctypes,)
		if doctypes == ("Guest",):
			for name in _values(value):
				assert_guest_access(name)
			continue
		for name in _values(value):
			for dt in doctypes:
				prop = frappe.db.get_value(dt, name, "property")
				if prop:
					assert_property_access(prop)
					break


def assert_args_in_property(kwargs: dict, property: str) -> None:
	"""An agent pinned to one property (an MCP grant) reaches only that
	property's records: a different `property`, or a record id (see
	SCOPED_ARGS) owned by another property, is refused even when the user
	may see that property elsewhere. Its admin's AI switches were never
	checked for it. Guests belong to the whole chain and are left alone."""
	def refuse(other):
		frappe.throw(f"This connection works for {property} only, not {other}.",
		             frappe.PermissionError)

	for arg, value in kwargs.items():
		if arg == "property":
			if value and value != property:
				refuse(value)
			continue
		if arg == "legs":  # a new trip: every leg at this property
			legs = frappe.parse_json(value) if isinstance(value, str) else value
			for leg in legs or []:
				if isinstance(leg, dict) and leg.get("property") not in (None, "", property):
					refuse(leg["property"])
			continue
		if arg == "itinerary":
			# a trip has no property of its own: in reach only when every leg
			# is here (as crs._itinerary for a user limited to some properties)
			for other in frappe.get_all("Reservation", filters={"itinerary": value},
			                            pluck="property", distinct=True):
				if other != property:
					frappe.throw(f"{value} has stays at another property, not only {property}.",
					             frappe.PermissionError)
			continue
		doctypes = SCOPED_ARGS.get(arg)
		if not doctypes or doctypes == ("Guest",):
			continue
		for name in _values(value):
			for dt in doctypes:
				owner = frappe.db.get_value(dt, name, "property")
				if owner:
					if owner != property:
						frappe.throw(f"{name} belongs to another property, not {property}.",
						             frappe.PermissionError)
					break


def perm_roles(doctype: str, ptype: str) -> frozenset:
	"""Roles granted `ptype` on `doctype` right now: DocPerm, or the site's
	Custom DocPerm when Role Permission Manager has edited the doctype."""
	return frozenset({p.role for p in frappe.get_meta(doctype).permissions
	                  if cint(p.get(ptype)) and not cint(p.permlevel)} | {"Administrator"})


class PermRoles(Set):
	"""`fn._kamra_roles` for a require_perm endpoint: a live, read-only view
	of perm_roles, so the MCP tool list, the in-app copilot and the tests
	follow Role Permission Manager edits without knowing about them."""

	__slots__ = ("doctype", "ptype")

	def __init__(self, doctype: str, ptype: str):
		self.doctype, self.ptype = doctype, ptype

	@classmethod
	def _from_iterable(cls, it):
		return frozenset(it)

	def __contains__(self, role):
		return role in perm_roles(self.doctype, self.ptype)

	def __iter__(self):
		return iter(perm_roles(self.doctype, self.ptype))

	def __len__(self):
		return len(perm_roles(self.doctype, self.ptype))

	def __repr__(self):
		return f"PermRoles({self.doctype!r}, {self.ptype!r})"


def require_perm(doctype: str, ptype: str, scope: dict | None = None):
	"""Allow a whitelisted action to whoever holds permission `ptype` on
	`doctype` - Frappe's own role permissions (DocPerm / Custom DocPerm),
	so a hotel changes who may do it in Role Permission Manager. Usage -
	below the whitelist decorator:

	    @frappe.whitelist()
	    @require_perm("Reservation", "check_in_out")
	    def check_in(...): ...

	`ptype` is usually a custom Permission Type (kamra/kamra/permission_type)
	named for the action. The check is at doctype level, ignoring shares
	(sharing one folio must not unlock an action on every folio); record
	access is property scope, enforced exactly as require_roles does (see
	_enforce_property_scope and `scope`). Administrator always passes.
	"""
	scope = scope or {}

	def deco(fn):
		@wraps(fn)
		def guarded(*args, **kwargs):
			if not frappe.has_permission(doctype, ptype,
			                             ignore_share_permissions=True):
				# every role that holds it; IT always may, so it isn't listed
				shown = sorted(perm_roles(doctype, ptype) - set(IT_ADMIN))
				frappe.throw(
					f"Not permitted - needs one of: {', '.join(shown)}."
					if shown else "Not permitted - needs IT (System Manager).",
					frappe.PermissionError)
			_enforce_property_scope(fn, args, kwargs, scope)
			return fn(*args, **kwargs)
		guarded._kamra_perm = (doctype, ptype)
		# introspectable RBAC: Kamra Agent filters its tool list by this
		guarded._kamra_roles = PermRoles(doctype, ptype)
		return guarded
	return deco


def require_roles(*roles, scope: dict | None = None):
	"""Legacy: a fixed role list that a hotel can't change. Use require_perm
	for new endpoints (kamra/tests/test_rbac.py fails on any left in Kamra).
	Allow the listed roles (plus admins). Usage - below the
	whitelist decorator so the registered function is the guarded one:

	    @frappe.whitelist()
	    @require_roles("Front Desk", "Kamra Agent")
	    def check_in(...): ...

	It also enforces property scope: a user restricted to some properties
	can't pass a `property`, or a record id (see SCOPED_ARGS), that belongs
	to another one. `scope` adds endpoint-specific arguments, e.g.
	scope={"name": "Hurdle Rate"}. A "Guest" scope checks guest visibility
	(assert_guest_access) instead, since guests belong to the whole chain.
	"""
	allowed = set(roles) | set(ADMIN)
	scope = scope or {}
	# a housekeeping supervisor can do everything an attendant can
	if "Housekeeping" in allowed:
		allowed.add("Housekeeping Supervisor")

	def deco(fn):
		@wraps(fn)
		def guarded(*args, **kwargs):
			if not allowed & set(frappe.get_roles()):
				frappe.throw(
					f"Not permitted - needs one of: {', '.join(sorted(roles))}."
					if roles else "Not permitted - needs Hotel Admin.",
					frappe.PermissionError)
			_enforce_property_scope(fn, args, kwargs, scope)
			return fn(*args, **kwargs)
		# introspectable RBAC: Kamra Agent filters its tool list by this
		guarded._kamra_roles = allowed
		return guarded
	return deco


def _pin_locked(doc) -> bool:
	if not doc.get("locked_until"):
		return False
	return now_datetime() < doc.locked_until


def is_agent_identity() -> bool:
	"""The caller IS an agent (the Kamra Agent role, e.g. agent@kamra.local
	under act_as), Administrator, or a gated replay. Not a human working
	through the copilot or MCP: those calls only carry
	frappe.flags.kamra_agent_call, and still need the human's PIN and till."""
	if getattr(frappe.flags, "kamra_gate_bypass", False):
		return True
	return frappe.session.user == "Administrator" or "Kamra Agent" in frappe.get_roles()


def require_cashier_pin(property: str, pin=None, always: bool = False):
	"""The walk-up-to-an-unlocked-terminal guard: money actions re-confirm
	WHO is acting with a personal PIN, even inside a valid session.

	Skipped for agent identities (is_agent_identity) - their identity and
	accountability come from the autonomy gate + action log, not a keypad.
	A human asking the copilot or an MCP client needs an open unlock window.
	Off unless the property enables require_cashier_pin, or the caller
	passes always=True for an action that needs the PIN everywhere.

	Supports a short unlock window via frappe.cache (set by verify_cashier_pin).
	"""
	if not property or not (always or frappe.db.get_value(
			"Property", property, "require_cashier_pin")):
		return
	if is_agent_identity():
		return
	user = frappe.session.user
	lock_minutes = _pin_policy(property)[1]

	# Sliding unlock window (set after a successful PinPad entry)
	cache_key = f"kamra_cashier_unlock:{user}"
	if frappe.cache.get_value(cache_key):
		# refresh sliding window
		frappe.cache.set_value(cache_key, 1, expires_in_sec=lock_minutes * 60)
		return
	if getattr(frappe.flags, "kamra_agent_call", False):
		# a PIN is never typed to an AI; the human unlocks on screen
		frappe.throw("PIN_REQUIRED: this money action needs your cashier PIN. "
		             "Unlock with your PIN on the Kamra screen, then ask again.")
	_check_user_pin(user, pin, property)
	frappe.cache.set_value(cache_key, 1, expires_in_sec=lock_minutes * 60)


# Who may approve what a captain cannot do alone (voiding food the kitchen
# has already started, say): permission "approve" on Folio, so a hotel
# picks its approvers in Role Permission Manager. Defaults: Hotel Admin
# and Finance. The same rule the reason-code supervisor check uses
# (kamra.ledger.require_reason).
APPROVE = ("Folio", "approve")
SUPERVISOR_ROLES = ("Hotel Admin", "Finance", "System Manager", "Administrator")  # the defaults
# At the POS only (void approvals): POS Order "approve_voids". The F&B
# Manager runs the floor too, but never approves folio corrections.
POS_APPROVE = ("POS Order", "approve_voids")
POS_SUPERVISOR_ROLES = SUPERVISOR_ROLES + ("F&B Manager",)  # the defaults
_HUMAN_SUPERVISOR = {"Hotel Admin", "Finance", "System Manager", "F&B Manager"}


def supervisor_roles(perm=APPROVE) -> list[str]:
	"""Roles that may approve now (Role Permission Manager), Administrator aside."""
	return sorted(perm_roles(*perm) - {"Administrator"})


def is_supervisor(user: str | None = None, perm=APPROVE) -> bool:
	user = user or frappe.session.user
	if user == "Administrator":
		return True
	roles = set(frappe.get_roles(user))
	# hard rule: an AI agent's own identity never approves, whatever a
	# site grants the Kamra Agent role (an agent that is also a human
	# supervisor's account keeps that account's rights, as before)
	if "Kamra Agent" in roles and not roles & _HUMAN_SUPERVISOR:
		return False
	return frappe.has_permission(*perm, user=user, ignore_share_permissions=True)


def supervisors_for(property: str, perm=APPROVE, roles=None) -> list[dict]:
	"""Who can approve on a till at this property: enabled users holding
	`perm` (or one of `roles`, when a property setting names them), with
	access to the property and a cashier PIN set. Names only."""
	if roles is not None:
		users = set(frappe.get_all(
			"Has Role", filters={"role": ["in", [r for r in roles if r != "Administrator"]],
			                     "parenttype": "User"},
			pluck="parent", distinct=True))
	else:
		users = {u for u in frappe.get_all(
			"Has Role", filters={"role": ["in", supervisor_roles(perm) or [""]],
			                     "parenttype": "User"},
			pluck="parent", distinct=True) if is_supervisor(u, perm)}
	users &= set(frappe.get_all("Cashier PIN", pluck="name"))
	out = []
	for u in frappe.get_all("User", filters={"name": ["in", list(users) or [""]],
	                                         "enabled": 1, "user_type": "System User"},
	                        fields=["name", "full_name"], order_by="full_name"):
		allowed = restricted_properties(u.name)
		if allowed is None or property in allowed:
			out.append({"user": u.name, "full_name": u.full_name or u.name})
	return out


def verify_supervisor(property: str, supervisor: str | None, pin,
                      perm=APPROVE) -> str:
	"""A supervisor approves at someone else's till with their user id and
	their own cashier PIN. The PIN is always required here, whatever the
	property's PIN setting, because it is the only proof the supervisor was
	there. Wrong PINs count against the supervisor's lock like any other
	entry. Returns the approving user."""
	supervisor = (supervisor or "").strip()
	if not supervisor or not frappe.db.exists("User", supervisor):
		frappe.throw("SUPERVISOR_REQUIRED: pick the supervisor who approves this.",
		             frappe.PermissionError)
	if not frappe.db.get_value("User", supervisor, "enabled") or \
			not is_supervisor(supervisor, perm):
		frappe.throw(f"{supervisor} cannot approve this. It needs one of: "
		             f"{', '.join(supervisor_roles(perm))}.", frappe.PermissionError)
	allowed = restricted_properties(supervisor)
	if property and allowed is not None and property not in allowed:
		frappe.throw(f"{supervisor} has no access to {property}.",
		             frappe.PermissionError)
	if not frappe.db.exists("Cashier PIN", supervisor):
		frappe.throw(f"PIN_NOT_SET: {supervisor} has no cashier PIN yet. They "
		             "set one the first time a money action asks for it.")
	if not pin:
		frappe.throw("SUPERVISOR_PIN_REQUIRED: the supervisor enters their PIN.")
	_check_user_pin(supervisor, pin, property)
	return supervisor


def _pin_fails_key(user: str) -> str:
	# ponytail: the old supervisor-only key name, kept so tests and the eval
	# harness that clear it still reset the one counter every PIN check uses
	return f"kamra_supervisor_pin_fails:{user}"


def _check_user_pin(user: str, pin, property: str | None):
	"""Check `user`'s cashier PIN; wrong tries count towards the lock.

	The wrong-try counter lives in the cache, not on the Cashier PIN record:
	a refused request rolls its own database writes back, so a counter saved
	there never reached the lock."""
	max_attempts, lock_minutes = _pin_policy(property)
	fails_key = _pin_fails_key(user)
	if not frappe.db.exists("Cashier PIN", user):
		frappe.throw("PIN_NOT_SET: set your cashier PIN first (ask for it on "
		             "this screen), then retry.")
	doc = frappe.get_doc("Cashier PIN", user)
	if doc.get("must_reset"):
		frappe.throw("PIN_MUST_RESET: your PIN was reset by an admin - "
		             "enroll a new PIN first.")
	if _pin_locked(doc) or cint(frappe.cache.get_value(fails_key)) >= max_attempts:
		frappe.throw("PIN_LOCKED: too many wrong attempts - try again later.")
	if not pin:
		frappe.throw("PIN_REQUIRED: this action needs your cashier PIN.")
	from frappe.utils.password import get_decrypted_password
	stored = get_decrypted_password("Cashier PIN", user, "pin",
	                                raise_exception=False)
	if not stored or str(pin).strip() != str(stored):
		attempts = cint(frappe.cache.get_value(fails_key)) + 1
		frappe.cache.set_value(fails_key, attempts, expires_in_sec=lock_minutes * 60)
		if attempts >= max_attempts:
			frappe.throw("PIN_LOCKED: too many wrong attempts - locked for "
			             f"{lock_minutes} minutes.")
		frappe.throw("Wrong cashier PIN.")
	# success
	frappe.cache.delete_value(fails_key)
	if doc.pin_attempts or doc.locked_until:
		doc.pin_attempts = 0
		doc.locked_until = None
		doc.save(ignore_permissions=True)


def unlock_cashier_session(property: str, pin: str, always: bool = False) -> dict:
	"""Explicit PinPad verify: validates PIN and opens the unlock window."""
	# Clear any existing unlock so we always re-validate
	frappe.cache.delete_value(f"kamra_cashier_unlock:{frappe.session.user}")
	require_cashier_pin(property, pin, always=always)
	return {"ok": True, "unlocked_minutes": _pin_policy(property)[1]}


def cashier_unlock_status(property: str) -> dict:
	required = bool(property and frappe.db.get_value(
		"Property", property, "require_cashier_pin"))
	user = frappe.session.user
	has_pin = bool(frappe.db.exists("Cashier PIN", user))
	must_reset = False
	locked = False
	if has_pin:
		doc = frappe.get_doc("Cashier PIN", user)
		must_reset = bool(doc.get("must_reset"))
		locked = _pin_locked(doc) or cint(frappe.cache.get_value(
			_pin_fails_key(user))) >= _pin_policy(property)[0]
	unlocked = bool(frappe.cache.get_value(f"kamra_cashier_unlock:{user}"))
	return {
		"required": required,
		"has_pin": has_pin,
		"must_reset": must_reset,
		# may approve at someone else's till, so setting a PIN is worth offering
		# even where the property asks no PIN of its own staff
		"approves": any(is_supervisor(user, perm) for perm in (
			APPROVE, POS_APPROVE, ("POS Order", "approve_refunds"))),
		"locked": locked,
		"unlocked": unlocked or not required or user == "Administrator",
		# how long an unlock lasts here (Settings -> Finance, pin_lock_minutes)
		"unlock_minutes": _pin_policy(property)[1] if property else PIN_LOCK_MINUTES,
	}
