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
import copy
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(HERE, "..", "kamra")

# module -> (Postman folder, note)
MODULES = [
    ("tm30", "Thailand TM30 review", "Read-only actual-arrival review. Explicit Property User Permission, Guest.handle_guests and Reservation.view_stays required; sensitive details also need Guest.verify_id. No government file or filing. Export gate is always closed."),
    ("channel_room_pool_config", "Explicit channel room allocation", "IT administrators only. Opt-in exact Daily room pools; scoped stopped-connection configuration only. No provider call or implicit synchronization."),
    ("manual_payout", "Manual payouts", "Property-scoped requests and externally paid evidence. Vendor Bill capabilities control entry, approval and payment; operational work approval does not approve expenditure. No bank transfer or payment-provider call."),
    ("rr4", "Thailand RR4 manual preparation", "Property-scoped real-person register, revisions and manager-attested outcomes. No live filing. Official Excel export remains closed until the current template and matching codebooks are verified."),
    ("apartment", "Apartment contracts and handover", "Staff only. Explicit Property permissions; inventory stays held until inspected handover. Schedules do not post invoices."),
    ("apartment_deposit", "Apartment deposit evidence", "Append-only recorded facts. No bank transfer, Folio payment or GL posting."),
    ("apartment_meters", "Apartment meter readings", "Readings and unit deltas only; no tariff or automatic charge."),
    ("apartment_work_orders", "Apartment work approval and inspection", "Operational approval never approves expenditure or marks it paid. Workers see assigned/requested objects only."),
    ("apartment_billing", "Apartment bills and externally received money", "Requires an explicit existing payer-account binding; delegates to the existing Folio and City Ledger writers."),
    ("apartment_import", "Apartment migration checkpoint", "Dry-run and reconciliation precede supported facts; unsupported financial opening balances block the complete batch."),
    ("apartment_portal", "Apartment tenant portal readiness", "Tenant access remains closed until verified identity and object authorization exist; no public access link is issued."),
    ("ttlock", "Guest PIN delivery", "Scoped service authentication and independent verified guest proof required. Outcome only; disabled by default."),
    ("ttlock_settings", "TTLock settings", "IT-only, property-scoped metadata and write-only credentials. No provider calls."),
    ("counter_income", "Counter income", "Standalone bills and explicitly confirmed receipts; no bank or payment-provider call."),
    ("ota_finance", "Manual OTA receivables", "Explicit collection evidence and noncash transfers; unsupported source corrections remain gated."),
    ("ota_finance_reconciliation", "Manual OTA statement reconciliation", "Private Travigo CSV evidence, review and allocations; no live Agoda or bank connection."),
    ("hotel_finance_reports", "Hotel Finance close and exports", "Business-date review workpapers; not a verified accounting-package import format."),
    ("api", "Core (front desk, folios, guests, rooms)", ""),
    ("booking_requests", "Request to Book (accept / decline)", ""),
    ("pos", "Restaurant POS & kitchen", ""),
    ("onboarding", "Setup checklist (finish setting up a property)", ""),
    ("rates", "Rates (rate calendar, what moves a rate)", "These explain a price; they never set one. The quote is the only source of a charge."),
    ("tickets", "Service tickets (assign, resolve, timeline)", ""),
    ("notifications", "Notification bell (what each department should know)",
     "Each person sees only the modules their roles open; their own actions are left out."),
    ("id_scan", "ID scanner (passport strip, Aadhaar QR)", "Read only: turns what a scanner or camera read into guest fields. Nothing is saved."),
    ("guest_documents", "Guest documents (photo, ID and address proof images)", "Stored privately and served as data URLs to the desk. A property on Verify & Discard keeps no ID images."),
    ("printing", "Kitchen printers (routing, print stations, print queue)", ""),
    ("laundry", "Laundry (housekeeping)", ""),
    ("housekeeping", "Housekeeping (room status cases, inspection pass rate)", "Each part is behind its Housekeeping setting; switched off, the endpoints refuse or report enabled: false."),
    ("banquet", "Banquets (functions, quotations, event orders)", ""),
    ("recreation", "Recreation (gym, pool, spa: visits, memberships, bookings, passes)",
     "Walk-in and membership money goes in the till with a receipt; a guest's paid access is on the folio."),
    ("migrate", "Migration (CSV import)", ""),
    ("golive", "Go-live data (companies, opening balances, reconciliation)", ""),
    ("inventory", "Inventory & recipes", ""),
    ("menu_import", "Menu bulk import", ""),
    ("id_documents", "Guest ID documents", ""),
    ("crs", "Central reservations (chain)", ""),
    ("guest_booking", "AI guest booking (guest.booking scope)",
     "Only a service account with the guest.booking scope may call these; it sees only the bookings it made."),
    ("dashboards", "Dashboards", ""),
    ("reports", "Reports", ""),
    ("audit_report", "Night audit report (day, MTD, YTD)", "Read only. Food and beverage come from the restaurant bills; the year starts where the country pack says."),
    ("custom_reports", "Custom reports (builder, save, email)",
     "Whitelisted datasets only - no Desk Query Reports or free SQL. "
     "Saved definitions live on Kamra Custom Report; staff use Finance → Reports."),
    ("ledger", "Ledgers (trial balance, city ledger / AR, FX desk)", ""),
    ("credit", "Company credit (payment terms, credit limit, overdue check)",
     "Credit control is enforced inside check_out, create_booking and city_ledger_transfer; these endpoints explain and configure it."),
    ("statements", "Company statements (print, email; daily payment reminders)", ""),
    ("receivables", "Accounts receivable (account setup, invoices on an account, transfers)",
     "Bills land on the city ledger above; credit control runs on every new invoice."),
    ("payables", "Accounts payable (vendors, supplier bills, approval, payments)",
     "Supplier bill actions follow the configured Vendor Bill entry, approval and payment capabilities. Finance approval is distinct from operational work approval."),
    ("erpnext_bridge", "ERPNext bridge (daily journal, supplier bills, HR employee link)",
     "Opt-in, and only when ERPNext (and Frappe HR for the employee link) is on the same site."),
    ("books", "Management books (next days of cash, P&L, balance sheet)",
     "Read-only management views. Not statutory accounts."),
    ("night_audit", "Night audit (End of Day checklist, audit pack)", ""),
    ("agents_api", "Activity ledger", ""),
    ("settings", "Settings hub (module settings)", ""),
    ("beds24_setup", "Beds24 (scoped connection preflight)",
     "System / site administrators (IT) only, with a valid Company and Property binding. "
     "Only Beds24 GETs are made; verified currency metadata is saved locally."),
    ("beds24_import", "Beds24 DEV (minimized snapshot staging)",
     "Isolated DEV only: exact configured Company and Property, Beds24 property 370692, "
     "bounded dates and separate staging opt-in. No operational PMS records are imported."),
    ("beds24_onboarding", "Beds24 OTA onboarding (mock only)",
     "Permission-scoped Agoda and Booking.com request previews. The reserved .invalid "
     "recipient is never contacted; no mail, job or request record is created."),
    ("beds24_bookings", "Beds24 booking webhook",
     "POST with the saved X-Webhook-Secret header. Queues IDs for canonical reads; "
     "requires an active, explicitly enabled and correctly bound Beds24 connection."),
    ("languages", "UI languages (which languages sign-in, staff and guests are offered)",
     "The list is the whole site. English stays on. Nothing saved means every shipped language is on."),
    ("rooms", "Rooms (room board, room detail and history, insights)",
     "Read-only. Room changes go through set_housekeeping_status, the room block endpoints, check_in / check_out and move_reservation."),
    ("floors", "Floors (Admin > Rooms: Add rooms)",
     "Hotel Admin. add_rooms with preview=1 only reports what it would create."),
    ("today_layout", "Today layout (per-user widgets, hotel default)", ""),
    ("sop", "Desk procedures (check-out, check-in and other SOPs)", ""),
    ("checkin", "Guided check-in (steps, who did each, room-charges permission)",
     "kamra.api.check_in refuses until every check-in step the property marks required is done. check_in_readiness says what is missing."),
    ("staff", "Staff & access", ""),
    ("webhooks", "Outbound webhooks (subscriptions, delivery log)",
     "Hotel Admin / System Manager. Events are signed with HMAC-SHA256 - see the Integrations page."),
    ("pos_interface", "External POS (room charges from a third-party POS)",
     "For a POS Integrator service user. ticket_id makes every posting idempotent."),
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


class _ConstantNames(ast.NodeTransformer):
    """Substitute known source literals without importing or executing the module."""

    def __init__(self, constants):
        self.constants = constants

    def visit_Name(self, node):
        if node.id in self.constants:
            return ast.copy_location(ast.Constant(self.constants[node.id]), node)
        return node


def _literal_value(node):
    if isinstance(node, (ast.Tuple, ast.List)):
        values = []
        for item in node.elts:
            if isinstance(item, ast.Starred):
                expanded = _literal_value(item.value)
                if not isinstance(expanded, (tuple, list)):
                    raise ValueError("Only literal role sequences can be expanded")
                values.extend(expanded)
            else:
                values.append(_literal_value(item))
        return tuple(values) if isinstance(node, ast.Tuple) else values
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _literal_value(node.left), _literal_value(node.right)
        if type(left) is type(right) and isinstance(left, (str, tuple, list)):
            return left + right
        raise ValueError("Only matching literal sequences can be concatenated")
    return ast.literal_eval(node)


def literal(node, constants=None):
    if constants:
        node = _ConstantNames(constants).visit(copy.deepcopy(node))
    try:
        return _literal_value(node)
    except (ValueError, TypeError, SyntaxError):
        return None


class _ModuleBindings(ast.NodeVisitor):
    """Find module rebindings while ignoring function/class-local assignments."""

    def __init__(self):
        self.names = set()

    def visit_Name(self, node):
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            self.names.add(node.id)

    def visit_FunctionDef(self, node):
        self.names.add(node.name)

    visit_AsyncFunctionDef = visit_FunctionDef
    visit_ClassDef = visit_FunctionDef

    def visit_Lambda(self, node):
        pass

    def visit_Import(self, node):
        self.names.update(alias.asname or alias.name.split(".")[0] for alias in node.names)

    def visit_ImportFrom(self, node):
        self.names.update(alias.asname or alias.name for alias in node.names)


def source_constants(module, cache):
    """Read named constants from local app source; never import Python modules."""
    if not module or not module.startswith("kamra."):
        return {}
    if module in cache:
        return cache[module]  # An in-progress cycle stays unresolved, not guessed.
    cache[module] = {}
    path = os.path.join(APP, *module.split(".")[1:]) + ".py"
    try:
        with open(path) as source:  # nosemgrep: frappe-security-file-traversal -- module is an AST import in the app source tree, not user input
            tree = ast.parse(source.read())
    except OSError:
        return {}
    constants = {}
    for node in tree.body:
        update_constants(node, constants, cache)
    cache[module] = constants
    return constants


def update_constants(node, constants, import_cache=None):
    """Track source strings and string sequences at decorator-definition time."""
    if isinstance(node, ast.AnnAssign) and node.value is None:
        return  # An annotation alone does not rebind an existing Python value.
    imported = {}
    if isinstance(node, ast.ImportFrom) and node.level == 0 and import_cache is not None:
        exports = source_constants(node.module, import_cache)
        imported = {
            alias.asname or alias.name: exports[alias.name]
            for alias in node.names if alias.name != "*" and alias.name in exports
        }
    bindings = _ModuleBindings()
    bindings.visit(node)
    value = literal(node.value, constants) if isinstance(node, (ast.Assign, ast.AnnAssign)) else None
    for name in bindings.names:
        constants.pop(name, None)
    if "*" in bindings.names:
        constants.clear()
    constants.update(imported)
    if isinstance(value, str) or (
        isinstance(value, (tuple, list)) and all(isinstance(item, str) for item in value)
    ):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        for target in targets:
            if isinstance(target, ast.Name):
                constants[target.id] = value


def permission_string(node, constants):
    value = literal(node, constants)
    if not isinstance(value, str) or not value:
        raise ValueError(
            f"Cannot resolve permission/role argument {ast.unparse(node)!r} "
            f"at line {node.lineno}; use a literal or module-level string constant."
        )
    return value


def static_arguments(args, constants, *, kind):
    """Expand only source-verified string arguments and literal string sequences."""
    values = []
    for arg in args:
        if isinstance(arg, ast.Starred):
            expanded = literal(arg.value, constants)
            if not isinstance(expanded, (tuple, list)) or any(
                not isinstance(value, str) or not value for value in expanded
            ):
                raise ValueError(
                    f"Cannot resolve {kind} sequence {ast.unparse(arg)!r} at line {arg.lineno}"
                )
            values.extend(expanded)
        else:
            values.append(permission_string(arg, constants))
    return values


def perm_roles(doctype, ptype):
    """Default roles for a permission type: the doctype JSON's DocPerm."""
    slug = doctype.replace(" ", "_").lower()
    path = os.path.join(APP, "kamra", "doctype", slug, slug + ".json")
    try:
        with open(path) as f:  # nosemgrep: frappe-security-file-traversal -- path is derived from the app source tree, not from user input
            perms = json.load(f).get("permissions", [])
    except OSError:
        return []
    return [p["role"] for p in perms if p.get(ptype) and not p.get("permlevel")]


def decorators(fn, constants=None, required_permissions=None):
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
                    if kw.arg == "allow_guest" and literal(kw.value, constants):
                        guest = True
                    if kw.arg == "methods":
                        methods = literal(kw.value, constants) or methods
        elif name.endswith("require_perm") and isinstance(d, ast.Call):
            args = static_arguments(d.args, constants, kind="permission")
            if len(args) != 2:
                raise ValueError(f"require_perm needs exactly a doctype and permission at line {d.lineno}")
            dt, pt = args
            defaults = perm_roles(dt, pt)
            if required_permissions is not None:
                required_permissions.append({
                    "doctype": dt, "permission": pt, "default_roles": defaults,
                })
            # Preserve the legacy field for existing consumers. The additive
            # required_permissions records retain every stacked capability.
            roles = [f"{dt}: {pt}", *defaults]
        elif name.endswith("require_roles") and isinstance(d, ast.Call):
            roles = static_arguments(d.args, constants, kind="role")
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
    modules, import_cache = [], {}
    for mod, folder, note in MODULES:
        path = os.path.join(APP, f"{mod}.py")
        with open(path) as src:  # nosemgrep: frappe-security-file-traversal -- path is derived from the app source tree, not from user input
            tree = ast.parse(src.read())
        eps, constants = [], {}
        for node in tree.body:
            if not isinstance(node, ast.FunctionDef):
                update_constants(node, constants, import_cache)
                continue
            required_permissions = []
            wl, guest, methods, roles = decorators(node, constants, required_permissions)
            update_constants(node, constants, import_cache)
            if not wl or node.name.startswith("_"):
                continue
            doc = ast.get_docstring(node) or ""
            eps.append({
                "module": mod, "name": node.name, "guest": guest,
                "method": "POST" if methods == ["POST"] else "GET/POST",
                "roles": roles, "doc": doc.strip(),
                "required_permissions": required_permissions,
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


def permission_label(check):
    return f"{check['doctype']}: {check['permission']}"


def code_span(value):
    return chr(96) + value + chr(96)


def permission_details(endpoint):
    checks = endpoint.get("required_permissions", [])
    if len(checks) < 2:
        return ""
    lines = [
        "| Required capability (all required) | Default roles granting this capability |",
        "| --- | --- |",
    ]
    for check in checks:
        roles = ", ".join(code_span(role) for role in check["default_roles"]) or "None in default DocPerms"
        lines.append(f"| {code_span(permission_label(check))} | {roles} |")
    lines.extend([
        "",
        "Every listed capability is required. Default roles are shown per capability; "
        "a user may qualify through multiple or customized roles. Runtime property and "
        "object checks still determine access.",
    ])
    return "\n".join(lines)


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
            if len(e.get("required_permissions", [])) > 1:
                meta.append("required permissions: " + " and ".join(
                    code_span(permission_label(check)) for check in e["required_permissions"]
                ))
            elif e["roles"] and ": " in e["roles"][0]:
                meta.append(f"permission: `{e['roles'][0]}`")
                meta.append("default roles: " + ", ".join(f"`{r}`" for r in e["roles"][1:]))
            elif e["roles"]:
                meta.append("roles: " + ", ".join(f"`{r}`" for r in e["roles"]))
            out.append(" · ".join(meta) + "\n")
            details = permission_details(e)
            if details:
                out.append(details + "\n")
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
            description = (m["note"] + "\n\n" + e["doc"]
                           if e["module"] == "beds24_setup" else e["doc"])
            details = permission_details(e)
            if details:
                description += "\n\n" + details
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
                    "description": description,
                },
            }
            if e["module"] == "beds24_bookings" and e["name"] == "webhook":
                req["request"]["header"].append({
                    "key": "X-Webhook-Secret", "value": "{{beds24_webhook_secret}}"})
                req["request"]["url"]["raw"] += "?connection={{beds24_connection}}"
                req["request"]["url"]["query"] = [
                    {"key": "connection", "value": "{{beds24_connection}}"}]
                body = {"booking": {"id": "{{beds24_booking_id}}"}}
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
            {"key": "beds24_connection", "value": ""},
            {"key": "beds24_booking_id", "value": ""},
            {"key": "beds24_webhook_secret", "value": ""},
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
