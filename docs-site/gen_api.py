#!/usr/bin/env python3
"""Generate the REST API reference + Postman collection from the source.

Walks the whitelisted functions in kamra's API modules (pure ast - no
frappe import needed) and emits:

  - api-reference.md                      the docs page
  - public/kamra.postman_collection.json  Postman v2.1, with {{base_url}},
                                          {{api_key}}, {{api_secret}} vars

Run from docs-site/:  python3 gen_api.py
Keep this in sync by re-running it whenever endpoints change; CI-friendly
(deterministic output).
"""

from __future__ import annotations


def _ascii_dashes(text: str) -> str:
	"""Docs CI rejects Unicode em/en dashes in published markdown."""
	return (
		text.replace("\u2014", " - ")
		.replace("\u2013", "-")
		.replace(" — ", " - ")
		.replace("—", " - ")
		.replace(" – ", " - ")
		.replace("–", "-")
	)

import ast
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(HERE, "..", "kamra")

# module -> (Postman folder, note)
MODULES = [
    ("api", "Core (front desk, folios, guests, rooms)", ""),
    ("card_surcharge", "Card surcharge (overseas cards)",
     "The quote shown on the payment form. The payment itself (add_folio_payment with overseas_card) works the surcharge out again."),
    ("booking_requests", "Request to Book (accept / decline)", ""),
    ("pos", "Restaurant POS & kitchen", ""),
    ("pos_refunds", "POS refunds (money back on a paid outlet bill)",
     "Refunds need the approve right, or an approver's user and cashier PIN; AI agents are refused. A repeated idempotency_key pays once."),
    ("onboarding", "Setup checklist (finish setting up a property)", ""),
    ("rates", "Rates (rate calendar, what moves a rate)", "These explain a price; they never set one. The quote is the only source of a charge."),
    ("rate_sheet", "Rate sheet (the Rate calendar as Excel)",
     "Export prices and stay restrictions to .xlsx; import shows every change first, and writes all or none."),
    ("tickets", "Service tickets (assign, resolve, timeline)", ""),
    ("notifications", "Notification bell (what each department should know)",
     "Each person sees only the modules their roles open; their own actions are left out."),
    ("id_scan", "ID scanner (passport strip, Aadhaar QR)", "Read only: turns what a scanner or camera read into guest fields. Nothing is saved."),
    ("guest_documents", "Guest documents (photo, ID and address proof images)", "Stored privately and served as data URLs to the desk. A property on Verify & Discard keeps no ID images."),
    ("foreign_guests", "Report on foreign guests (India: Form III)", "The country pack decides the questions and the printed layout. Kamra fills in the form; the hotel sends it to the authorities."),
    ("printing", "Kitchen printers (routing, print stations, print queue)", ""),
    ("laundry", "Laundry (housekeeping)", ""),
    ("housekeeping", "Housekeeping (room status cases, inspection pass rate)", "Each part is behind its Housekeeping setting; switched off, the endpoints refuse or report enabled: false."),
    ("extra_bed", "Guest count and extra beds of a booking",
     "Preview the new total first, then save with it. An extra bed asks housekeeping; the guest pays the room type's extra adult or child price."),
    ("room_assets", "Room assets (rooms x items sheet, housekeeping counts, missing items at checkout)",
     "Items carry no price: the desk types the amount when it charges a missing item, and the charge posts through post_stay_charge."),
    ("banquet", "Banquets (functions, quotations, event orders)", ""),
    ("recreation", "Recreation (gym, pool, spa: visits, memberships, bookings, passes)",
     "Walk-in and membership money goes in the till with a receipt; a guest's paid access is on the folio."),
    ("recreation_reports", "Recreation reports (attendance, utilisation, revenue, memberships, visit history)",
     "Each money line names its receipt or the guest folio it was posted to."),
    ("experiences", "Experiences (tours, excursions, classes: sessions, bookings, the operator report)",
     "A hotel guest's booking goes on the room bill when they turn up; a walk-in pays into the till."),
    ("whats_new", "What's new tour (which tours a staff user has seen)", ""),
    ("migrate", "Migration (CSV import)", ""),
    ("golive", "Go-live data (companies, opening balances, reconciliation)", ""),
    ("inventory", "Inventory & recipes", ""),
    ("menu_import", "Menu bulk import", ""),
    ("id_documents", "Guest ID documents", ""),
    ("crs", "Central reservations (chain)", ""),
    ("channel_manager", "Channel manager (mapping, ARI push, rate parity, content push)",
     "Rate parity and content push work where the provider has an API for them (Channex); the others answer supported: false."),
    ("guest_booking", "AI guest booking (guest.booking scope)",
     "Only a service account with the guest.booking scope may call these; it sees only the bookings it made."),
    ("guest_inbox", "Guest reviews and channel messages (through the channel manager)",
     "Channex only today. A review reply is drafted by draft_review_reply and sent only by send_review_reply, which the Kamra Agent may not call."),
    ("guest_email", "Guest email inbox (the property's own mailbox)",
     "A hotel admin connects the mailbox (mailbox, save_mailbox, test_mailbox, disconnect_mailbox); the password is never returned. Emails are read and answered with the guest inbox rights."),
    ("dashboards", "Dashboards", ""),
    ("reports", "Reports", ""),
    ("audit_report", "Night audit report (day, MTD, YTD)", "Read only. Food and beverage come from the restaurant bills; the year starts where the country pack says."),
    ("custom_reports", "Custom reports (builder, save, email)",
     "Whitelisted datasets only - no Desk Query Reports or free SQL. "
     "Saved definitions live on Kamra Custom Report; staff use Finance → Reports."),
    ("ledger", "Ledgers (trial balance, city ledger / AR, FX desk)", ""),
    ("folio_tabs", "Folio notes, documents and audit",
     "Documents are Frappe Files attached to the Folio: upload them with Frappe's upload_file (doctype Folio, is_private 1)."),
    ("credit", "Company credit (payment terms, credit limit, overdue check)",
     "Credit control is enforced inside check_out, create_booking and city_ledger_transfer; these endpoints explain and configure it."),
    ("statements", "Company statements (print, email; daily payment reminders)", ""),
    ("guest_outreach", "Post-stay and come-back messages (review list)",
     "Only guests who agreed to marketing; one message per guest, kind and stay. Approving a draft sends it."),
    ("receivables", "Accounts receivable (account setup, invoices on an account, transfers)",
     "Bills land on the city ledger above; credit control runs on every new invoice."),
    ("payables", "Accounts payable (vendors, supplier bills, approval, payments)",
     "Finance and Hotel Admin enter vendors and bills; only Hotel Admin approves and pays."),
    ("erpnext_bridge", "ERPNext bridge (daily journal, supplier bills, HR employee link)",
     "Opt-in, and only when ERPNext (and Frappe HR for the employee link) is on the same site."),
    ("books", "Management books (next days of cash, P&L, balance sheet)",
     "Read-only management views. Not statutory accounts."),
    ("night_audit", "Night audit (End of Day checklist, audit pack)", ""),
    ("agents_api", "Activity ledger", ""),
    ("settings", "Settings hub (module settings)", ""),
    ("enquiries", "Room enquiries (keep a guest's details without holding the room)",
     "New booking reads enquiry_clashes before booking a room someone asked about; any booking that takes it marks the enquiry Room given away."),
    ("desk_extras", "Desk extras (turnaways, house accounts, loyalty points, express check-out)",
     "Each is refused while its setting is off (Settings > Front Desk > Desk extras)."),
    ("languages", "UI languages (which languages sign-in, staff and guests are offered)",
     "The list is the whole site. English stays on. Nothing saved means every shipped language is on."),
    ("rooms", "Rooms (room board, room detail and history, insights)",
     "Read-only. Room changes go through set_housekeeping_status, the room block endpoints, check_in / check_out and move_reservation."),
    ("floors", "Floors (Admin > Rooms: Add rooms)",
     "Hotel Admin. add_rooms with preview=1 only reports what it would create."),
    ("today_layout", "Today layout (per-user widgets, hotel default)", ""),
    ("keyboard_shortcuts", "Keyboard shortcuts (each person's own keys)", ""),
    ("sop", "Desk procedures (check-out, check-in and other SOPs)", ""),
    ("checkin", "Guided check-in (steps, who did each, room-charges permission)",
     "kamra.api.check_in refuses until every check-in step the property marks required is done. check_in_readiness says what is missing."),
    ("staff", "Staff & access", ""),
    ("webhooks", "Outbound webhooks (subscriptions, delivery log)",
     "Hotel Admin / System Manager. Events are signed with HMAC-SHA256 - see the Integrations page."),
    ("pos_interface", "External POS (room charges from a third-party POS)",
     "For a POS Integrator service user. ticket_id makes every posting idempotent."),
    ("phones", "Hotel phones (Phone board, wake-up calls, call charges, rates, extensions, emergency calls)",
     "The desk's side of the phone module. Numbers show partly hidden unless the user may settle calls."),
    ("pbx_api", "Hotel phones: what the phone system reports (calls, wake-up results, emergency calls, do not disturb)",
     "For a PBX Integrator service user. A call is keyed by the phone system's call id, so a repeat posts nothing."),
    ("service_accounts", "Service accounts (scoped keys for connected apps)",
     "IT only. A key reaches only its scopes and properties; see Connected apps."),
    ("apps", "Connected apps (connect, pair, disconnect, property profile)",
     "pair is the one allow_guest endpoint here, rate-limited and logged; see Connected apps."),
    ("public_api", "Public (no auth - booking page, check-in)",
     "These are allow_guest endpoints: no token needed, rate-limited."),
]

SAMPLE = {
    "property": "Your Property",
    "room_type": "Your Property-DLX",
    "room": "Your Property-101",
    "reservation": "RES-2026-00001",
    "folio": "FOLIO-2026-00001",
    "guest": "G-00001",
    "guest_name": "A. Guest",
    "full_name": "A. Guest",
    "outlet": "Your Property-Restaurant",
    "order": "ORD-2026-00001",
    "check_in_date": "2026-08-01",
    "check_out_date": "2026-08-03",
    "from_date": "2026-08-01",
    "to_date": "2026-08-31",
    "start_date": "2026-08-01",
    "end_date": "2026-08-31",
    "date": "2026-08-01",
    "business_date": "2026-08-01",
    "email": "guest@example.com",
    "phone": "+91 90000 00000",
    "amount": 1000,
    "adults": 2,
    "children": 0,
    "function": "EVT-2026-0001",
    "venue": "Your Property-Grand Ballroom",
    "menu": "BMENU-00001",
    "service_item": "BSVC-00001",
    "event_date": "2026-12-12",
    "customer_name": "A. Customer",
}


def literal(node):
    try:
        return ast.literal_eval(node)
    except Exception:
        return None


def perm_roles(doctype, ptype):
    """Default roles for a permission type: the doctype JSON's DocPerm."""
    import os
    slug = doctype.replace(" ", "_").lower()
    path = os.path.join(os.path.dirname(__file__), "..", "kamra", "kamra", "doctype",
                        slug, slug + ".json")
    try:
        with open(path) as f:  # nosemgrep: frappe-security-file-traversal -- path is derived from the app source tree, not from user input
            perms = json.load(f).get("permissions", [])
    except OSError:
        return []
    return [p["role"] for p in perms if p.get(ptype) and not p.get("permlevel")]


def decorators(fn):
    """(is_whitelisted, allow_guest, methods, roles)"""
    wl = guest = False
    methods, roles = ["GET", "POST"], []
    for d in fn.decorator_list:
        target = d.func if isinstance(d, ast.Call) else d
        name = ast.unparse(target)
        if name.endswith("whitelist"):
            wl = True
            if isinstance(d, ast.Call):
                for kw in d.keywords:
                    if kw.arg == "allow_guest" and literal(kw.value):
                        guest = True
                    if kw.arg == "methods":
                        methods = literal(kw.value) or methods
        elif name.endswith("require_perm") and isinstance(d, ast.Call):
            dt, pt = (literal(a) for a in d.args[:2])
            # the permission, then who holds it by default (Role Permission Manager)
            roles = [f"{dt}: {pt}", *perm_roles(dt, pt)]
        elif name.endswith("require_roles") and isinstance(d, ast.Call):
            roles = [literal(a) for a in d.args if literal(a)]
        elif name.endswith("require_it_admin"):
            roles = ["System Manager", "Administrator"]
    return wl, guest, methods, roles


def params(fn):
    """[(name, default-or-None, required)]"""
    args = [a for a in fn.args.args if a.arg not in ("self", "cls")]
    defaults = fn.args.defaults
    pad = [None] * (len(args) - len(defaults))
    out = []
    for a, d in zip(args, pad + list(defaults)):
        default = None if d is None else ast.unparse(d)
        out.append((a.arg, default, d is None))
    return out


def sample_value(name, default, required):
    if name in SAMPLE:
        return SAMPLE[name]
    if default not in (None, "None"):
        try:
            return ast.literal_eval(default)
        except Exception:
            return default
    if required:
        return f"<{name}>"
    return None


def collect():
    modules = []
    for mod, folder, note in MODULES:
        path = os.path.join(APP, f"{mod}.py")
        with open(path) as src:  # nosemgrep: frappe-security-file-traversal -- path is derived from the app source tree, not from user input
            tree = ast.parse(src.read())
        eps = []
        for node in tree.body:
            if not isinstance(node, ast.FunctionDef):
                continue
            wl, guest, methods, roles = decorators(node)
            if not wl or node.name.startswith("_"):
                continue
            doc = ast.get_docstring(node) or ""
            eps.append({
                "module": mod, "name": node.name, "guest": guest,
                "method": "POST" if methods == ["POST"] else "GET/POST",
                "roles": roles, "doc": doc.strip(),
                "params": params(node),
            })
        modules.append({"module": mod, "folder": folder, "note": note,
                        "endpoints": eps})
    return modules


def esc(text):
    """VitePress compiles markdown as Vue templates: raw `<placeholder>` and
    `{{ }}` in prose break the compiler. Escape them; code spans stay valid
    because we escape the raw chars, not backticked content semantics."""
    text = re.sub(r"<(?=[^`>]*>)", "&lt;", text)
    text = text.replace("{{", "&#123;&#123;")
    return text


def write_markdown(modules):
    total = sum(len(m["endpoints"]) for m in modules)
    out = [f"""---
outline: 2
---

# REST API reference

Every endpoint below is a whitelisted function - the same governed layer
the UI and the AI use. **{total} endpoints**, generated from the source
(`docs-site/gen_api.py`), so this page always matches the code.

## Calling convention

```
POST https://<your-kamra>/api/method/kamra.<module>.<function>
Authorization: token <api_key>:<api_secret>
Content-Type: application/json
```

- Get keys from **Kamra Agent → Connect your AI** (Claude OAuth, role-scoped) or the
  dedicated agent user for services.
- Responses: `{{"message": <return value>}}`. Errors are HTTP 4xx with a
  readable reason.
- **Try it in Postman:** [download the collection](/kamra.postman_collection.json),
  set `base_url`, `api_key` and `api_secret` collection variables, go.
- Endpoints marked **public** are `allow_guest` (no token; rate-limited).
- What we promise not to break, and how a name is retired:
  [API stability](/api-stability) and the machine-readable
  [contract.json](/contract.json).
"""]
    for m in modules:
        out.append(f"\n## {m['folder']}\n")
        if m["note"]:
            out.append(f"> {m['note']}\n")
        for e in m["endpoints"]:
            badge = " <Badge type='tip' text='public' />" if e["guest"] else ""
            out.append(f"### `kamra.{e['module']}.{e['name']}`{badge}\n")
            meta = [f"**{e['method']}**"]
            if e["roles"] and ": " in e["roles"][0]:
                meta.append(f"permission: `{e['roles'][0]}`")
                meta.append("default roles: " + ", ".join(f"`{r}`" for r in e["roles"][1:]))
            elif e["roles"]:
                meta.append("roles: " + ", ".join(f"`{r}`" for r in e["roles"]))
            out.append(" · ".join(meta) + "\n")
            if e["doc"]:
                out.append(esc(e["doc"]) + "\n")
            if e["params"]:
                out.append("| Param | Required | Default |")
                out.append("| --- | --- | --- |")
                for n, d, req in e["params"]:
                    out.append(f"| `{n}` | {'yes' if req else 'no'} | "
                               f"{'' if d in (None,) else f'`{d}`'} |")
                out.append("")
    with open(os.path.join(HERE, "api-reference.md"), "w") as md:  # nosemgrep: frappe-security-file-traversal -- path is derived from the app source tree, not from user input
        md.write(_ascii_dashes("\n".join(out)))
    return total


def write_postman(modules):
    items = []
    for m in modules:
        folder = {"name": m["folder"], "item": []}
        for e in m["endpoints"]:
            body = {n: sample_value(n, d, req) for n, d, req in e["params"]}
            body = {k: v for k, v in body.items() if v is not None}
            req = {
                "name": e["name"],
                "request": {
                    "method": "POST",
                    "header": [
                        {"key": "Content-Type", "value": "application/json"}]
                    + ([] if e["guest"] else [
                        {"key": "Authorization",
                         "value": "token {{api_key}}:{{api_secret}}"}]),
                    "url": {
                        "raw": "{{base_url}}/api/method/kamra."
                               f"{e['module']}.{e['name']}",
                        "host": ["{{base_url}}"],
                        "path": ["api", "method",
                                 f"kamra.{e['module']}.{e['name']}"],
                    },
                    "description": e["doc"],
                },
            }
            if body:
                req["request"]["body"] = {
                    "mode": "raw",
                    "raw": json.dumps(body, indent=2),
                    "options": {"raw": {"language": "json"}},
                }
            folder["item"].append(req)
        items.append(folder)

    collection = {
        "info": {
            "name": "Kamra PMS API",
            "description":
                "The full Kamra REST surface. Set base_url (e.g. "
                "https://pms.yourhotel.com), api_key and api_secret in the "
                "collection variables, then call away. Docs: "
                "https://kamrapms.com/docs/api-reference",
            "schema": "https://schema.getpostman.com/json/collection/"
                      "v2.1.0/collection.json",
        },
        "variable": [
            {"key": "base_url", "value": "https://pms.yourhotel.com"},
            {"key": "api_key", "value": ""},
            {"key": "api_secret", "value": ""},
        ],
        "item": items,
    }
    path = os.path.join(HERE, "public", "kamra.postman_collection.json")
    with open(path, "w") as collection_file:  # nosemgrep: frappe-security-file-traversal -- path is derived from the app source tree, not from user input
        collection_file.write(json.dumps(collection, indent=1))


if __name__ == "__main__":
    modules = collect()
    n = write_markdown(modules)
    write_postman(modules)
    print(f"generated api-reference.md + kamra.postman_collection.json "
          f"({n} endpoints)")
