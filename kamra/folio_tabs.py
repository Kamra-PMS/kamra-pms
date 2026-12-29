"""The folio screen's Notes, Documents and Audit tabs.

Notes are Frappe Comments on the Folio, Documents are Frappe Files attached
to it (uploaded with Frappe's upload_file, so the Folio's own read and write
permissions decide who sees and adds them), and Audit is read-only history:
the activity log (Agent Action Log) rows about this folio, and the folio's
own saved changes (Version) for lines posted with no log row, such as the
night audit's room nights."""

import html
import json

import frappe
from frappe import _
from frappe.utils import get_datetime

from kamra.activity import log_row
from kamra.authz import require_perm

# Version rows this close to a logged action by the same user are that action
_SAME_ACTION_SECONDS = 5


@frappe.whitelist()
@require_perm("Folio", "view_folio")
def folio_tabs(folio: str):
	"""Notes, documents and audit trail of one folio, newest first."""
	frappe.get_doc("Folio", folio)  # 404 for a folio that isn't there
	notes = frappe.get_all(
		"Comment",
		filters={"reference_doctype": "Folio", "reference_name": folio,
		         "comment_type": "Comment"},
		fields=["name", "content", "comment_email", "comment_by", "creation"],
		order_by="creation desc")
	documents = frappe.get_all(
		"File",
		filters={"attached_to_doctype": "Folio", "attached_to_name": folio},
		fields=["name", "file_name", "file_url", "file_size", "owner", "creation"],
		order_by="creation desc")
	return {
		"notes": [{"name": n.name, "note": html.unescape(frappe.utils.strip_html(n.content or "")),
		           "by": n.comment_by or n.comment_email, "at": str(n.creation)}
		          for n in notes],
		"documents": [{**d, "creation": str(d.creation)} for d in documents],
		"audit": _audit(folio),
	}


@frappe.whitelist(methods=["POST"])
@require_perm("Folio", "bill")
def add_folio_note(folio: str, note: str):
	"""A staff note on the folio, kept with who wrote it and when."""
	note = (note or "").strip()
	if not note:
		frappe.throw(_("Write the note first."))
	frappe.get_doc("Folio", folio).add_comment("Comment", frappe.utils.escape_html(note))
	log_row("folio_note", "Folio", folio, None, note[:500])
	return {"ok": True}


def _audit(folio: str) -> list[dict]:
	logged = frappe.get_all(
		"Agent Action Log",
		filters={"reference_doctype": "Folio", "reference_name": folio},
		fields=["actor", "action_type", "rationale", "approver", "approval_status",
		        "creation"],
		order_by="creation asc")
	events = [{"at": str(a.creation), "by": a.actor, "what": a.action_type,
	           "detail": a.rationale or "", "approver": a.approver,
	           "status": a.approval_status} for a in logged]
	for v in frappe.get_all(
			"Version", filters={"ref_doctype": "Folio", "docname": folio},
			fields=["owner", "creation", "data"], order_by="creation asc"):
		# ponytail: matched to a log row by user and time; a version saved in
		# the same seconds by the same user for another reason is folded in too
		if any(a.actor == v.owner and abs(
				(get_datetime(a.creation) - get_datetime(v.creation)).total_seconds())
				<= _SAME_ACTION_SECONDS for a in logged):
			continue
		events += _version_events(v)
	events.sort(key=lambda e: e["at"], reverse=True)
	return events


def _version_events(v) -> list[dict]:
	try:
		data = json.loads(v.data or "{}")
	except ValueError:
		return []
	out = []
	at, by = str(v.creation), v.owner
	for table, row in data.get("added") or []:
		if table == "charges":
			out.append({"at": at, "by": by, "what": "line_posted",
			            "detail": f"{row.get('charge_type')}: {row.get('description') or ''} "
			                      f"{row.get('amount')}".strip()})
		elif table == "payments":
			out.append({"at": at, "by": by, "what": "payment_added",
			            "detail": f"{row.get('mode') or ''} {row.get('amount')}".strip()})
	for table, row in data.get("removed") or []:
		if table in ("charges", "payments"):
			out.append({"at": at, "by": by, "what": "line_moved",
			            "detail": f"{row.get('charge_type') or row.get('mode') or ''}: "
			                      f"{row.get('description') or ''} {row.get('amount')}".strip()})
	for field, old, new in data.get("changed") or []:
		if field == "status":
			out.append({"at": at, "by": by, "what": "status",
			            "detail": f"{old} → {new}"})
	return out
