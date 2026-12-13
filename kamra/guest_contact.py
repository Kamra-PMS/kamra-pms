"""Hide guest phone and email from staff whose roles lack Guest: View Contact.

The permission is a Permission Type like every other Kamra action, so a hotel
sets it per role in Role Permission Manager (or when it copies a role on
Settings > Staff & access). Everything a staff member reads leaves the server
through one of three doors, and each one masks:

- every /api response (Kamra endpoints, Frappe's REST and Desk calls), in
  `mask_response` (after_request);
- MCP tool results, inside a JSON string, in `kamra.mcp_tools.call_tool`;
- Kamra Agent tool results, before the model sees them, in
  `kamra.assistant._run_tool`.

Masking is by key name (phone, mobile, whatsapp, email, ...), so a new
endpoint is covered without knowing about this. The server keeps the real
numbers: sending a message or a payment link still reaches the guest.

A masked value sent back (a form saved as it was loaded) must never replace
the real one: `drop_masked_input` removes it from the request and
`keep_hidden_contact` puts the stored value back on any document save.
Desk exports are files, not JSON, so a masked user is refused them.
"""

from __future__ import annotations

import json
import re

import frappe

MASK = "•"  # the bullet the desk already shows for a masked ID or phone
PERM = ("Guest", "view_contact")

_KEY_RE = re.compile(r"(?:^|_)(?:phone|mobile|whatsapp|email|contact_no)s?(?:_|$)")
# WhatsApp Message rows and mail logs name the guest's address differently
_KEYS = frozenset({"to_number", "from_number", "recipient", "recipients", "sender"})

# Desk downloads are files, not JSON, so they cannot be masked on the way out
_DESK_EXPORTS = frozenset({
	"frappe.desk.reportview.export_query",
	"frappe.desk.query_report.export_query",
	"frappe.core.doctype.data_export.exporter.export_data",
})


def is_contact_key(key) -> bool:
	if not isinstance(key, str):
		return False
	# Desk list columns come as `tabGuest`.`phone`
	k = key.rsplit(".", 1)[-1].strip("`").strip().lower().replace("-", "_").replace(" ", "_")
	return k in _KEYS or bool(_KEY_RE.search(k))


def mask_value(value):
	"""+91 98765 43221 -> +91 98••• •••21, asha@gmail.com -> a••••@gmail.com.
	Anything that is neither an email nor a number of 6+ digits (a template
	name, a yes/no) is left as it is."""
	if not isinstance(value, str) or MASK in value:
		return value
	s = value.strip()
	if "@" in s:
		local, _, domain = s.rpartition("@")
		return f"{local[:1]}{MASK * 4}@{domain}" if local and domain else value
	n = sum(c.isdigit() for c in s)
	if n < 6:
		return value
	head = 4 if n >= 10 else 0
	out, i = [], 0
	for c in s:
		if c.isdigit():
			out.append(c if i < head or i >= n - 2 else MASK)
			i += 1
		else:
			out.append(c)
	return "".join(out)


def _column_name(col) -> str:
	if isinstance(col, dict):
		return str(col.get("fieldname") or col.get("id") or col.get("key") or col.get("label") or "")
	return str(col).split(":")[0]


def _mask_rows(rows, cols: list) -> list:
	hide = {i for i, c in enumerate(cols) if is_contact_key(_column_name(c))}
	if not hide:
		return [mask_data(r) for r in rows]
	return [[mask_value(v) if i in hide else mask_data(v) for i, v in enumerate(r)]
	        if isinstance(r, list) else mask_data(r) for r in rows]


def mask_data(data, under: bool = False):
	"""A copy of `data` with every value under a contact key masked."""
	if isinstance(data, dict):
		out = {k: mask_data(v, is_contact_key(k)) for k, v in data.items()}
		# list rows by position: Desk lists ({keys, values}) and reports
		# ({columns, result})
		for cols_key, rows_key in (("keys", "values"), ("columns", "result"),
		                           ("columns", "values"), ("columns", "rows"), ("columns", "data")):
			cols, rows = data.get(cols_key), data.get(rows_key)
			if isinstance(cols, list) and isinstance(rows, list) and \
					any(isinstance(r, list) for r in rows):
				out[rows_key] = _mask_rows(rows, cols)
		return out
	if isinstance(data, list):
		return [mask_data(v, under) for v in data]
	return mask_value(data) if under else data


def can_view_contact(user: str | None = None) -> bool:
	user = user or frappe.session.user
	if user == "Administrator":
		return True
	# a public page or a guest's own login shows the hotel's or their own
	# contact; the rule is for staff, who always hold a role
	if not set(frappe.get_roles(user)) - {"Guest", "All", "Desk User"}:
		return True
	return bool(frappe.has_permission(*PERM, user=user, ignore_share_permissions=True))


def for_viewer(data):
	"""`data` as the signed-in user may see it."""
	return data if can_view_contact() else mask_data(data)


def mask_response(request, response):
	"""after_request: mask the JSON going back to a user without the right,
	and refuse them a Desk export (a file, which can't be masked)."""
	user = getattr(getattr(frappe.local, "session", None), "user", None)
	if response is None or not user:
		return
	path = getattr(request, "path", "") or ""
	cmd = (getattr(frappe.local, "form_dict", None) or {}).get("cmd")
	export = path.rsplit("/", 1)[-1] in _DESK_EXPORTS or cmd in _DESK_EXPORTS
	if not export and not (response.content_type or "").startswith("application/json"):
		return
	try:
		if can_view_contact(user):
			return
		if export:
			_refuse(response, 403, "Your role hides guest phone and email, so it can't export from Desk.")
			return
		body = response.get_data()
		if body:
			response.set_data(json.dumps(mask_data(json.loads(body)), ensure_ascii=False))
	except Exception:
		# Frappe swallows a failing after_request hook and sends the
		# response as it was: never let that be the unmasked one
		frappe.log_error(title="Guest contact masking failed")
		_refuse(response, 500, "Could not hide guest contact details.")


def _refuse(response, status: int, message: str):
	response.set_data(json.dumps({"exc_type": "PermissionError", "message": message}))
	response.content_type = "application/json"
	response.headers.pop("Content-Disposition", None)
	response.status_code = status


def is_masked(key, value) -> bool:
	return is_contact_key(key) and isinstance(value, str) and MASK in value


def drop_masked(args: dict) -> dict:
	"""`args` without masked contact values: one sent back means "unchanged",
	and Kamra endpoints and tools read a missing field the same way."""
	return {k: v for k, v in args.items() if not is_masked(k, v)}


def drop_masked_input():
	"""before_request: drop_masked on the request's own fields."""
	form = frappe.local.form_dict
	for key in [k for k, v in form.items() if is_masked(k, v)]:
		form.pop(key)


def keep_hidden_contact(doc, method=None):
	"""before_validate on every doctype: a contact field holding a masked
	value keeps what is stored (nothing, on a new record)."""
	for d in (doc, *doc.get_all_children()):
		for df in d.meta.get("fields", {"fieldtype": ("in", ("Data", "Small Text"))}):
			value = d.get(df.fieldname)
			if is_masked(df.fieldname, value):
				stored = None if d.is_new() else frappe.db.get_value(d.doctype, d.name, df.fieldname)
				d.set(df.fieldname, stored)
