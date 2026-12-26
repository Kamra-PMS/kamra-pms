"""Remote MCP over Streamable HTTP, served in-process on the Frappe site.

Claude (and any MCP client) POSTs JSON-RPC to /mcp with a Bearer token
from mcp_oauth. Unattended agents that cannot do the browser sign-in send a
Frappe API key instead (`Authorization: token <api_key>:<api_secret>`).
Unauthenticated calls return 401 plus protected-resource metadata so the
client can start OAuth.
"""

from __future__ import annotations

import base64
import hmac
import json
from urllib.parse import unquote

import frappe
from werkzeug.wrappers import Response

from kamra.mcp_oauth import (
	authorization_server_doc,
	handle_authorize_get,
	handle_authorize_post,
	handle_register,
	handle_token,
	lookup_access_token,
	parse_form,
	protected_resource_doc,
	protected_resource_url,
)
from kamra.mcp_access import (
	access_refusal,
	grant_level,
	permitted_tools,
	property_policy,
	tool_refusal,
	touch_grant,
)
from kamra.mcp_tools import (
	BY_NAME,
	INSTRUCTIONS,
	TOOL_COUNT,
	allowed_tools,
	call_tool,
	mcp_tool_list,
)

# A personal connector key (kamra.api.my_connector_credentials) starts with
# this, and works on /mcp only: see connector_key_only_on_mcp.
CONNECTOR_KEY_PREFIX = "mcp-"
# ...and carries its last day, mcp-YYYYMMDD-<hash>, so the hook checks the
# expiry without a database read (the key itself is matched by Frappe)
CONNECTOR_KEY_DAYS = 90


def new_connector_key() -> str:
	from frappe.utils import add_days, getdate
	expires = add_days(getdate(), CONNECTOR_KEY_DAYS)
	return f"{CONNECTOR_KEY_PREFIX}{expires:%Y%m%d}-{frappe.generate_hash(length=15)}"


def connector_key_expired(api_key: str, today=None) -> bool:
	"""True once the key's last day has passed, or when it carries no date."""
	from datetime import date, datetime
	stamp = api_key[len(CONNECTOR_KEY_PREFIX):].partition("-")[0]
	try:
		last_day = datetime.strptime(stamp, "%Y%m%d").date()
	except ValueError:
		return True
	return (today or date.today()) > last_day


CONNECTOR_KEY_EXPIRED = (f"This connector key has expired (they last {CONNECTOR_KEY_DAYS} "
                         "days). Make a new one in Settings.")

PROTOCOL_VERSIONS = ("2025-11-25", "2025-03-26", "2024-11-05")
CORS_HEADERS = {
	"Access-Control-Allow-Origin": "*",
	"Access-Control-Allow-Methods": "GET, POST, DELETE, OPTIONS",
	"Access-Control-Allow-Headers": (
		"Authorization, Content-Type, Accept, MCP-Protocol-Version, Mcp-Session-Id, "
		"X-Kamra-Property"
	),
	"Access-Control-Expose-Headers": "Mcp-Session-Id, WWW-Authenticate",
}


class MCPPageRenderer:
	"""Intercept /mcp and /mcp/oauth/* before the SPA catch-all."""

	def __init__(self, path, http_status_code=None):
		self.path = (path or "").lstrip("/")
		self.http_status_code = http_status_code

	def can_render(self):
		return self.path == "mcp" or self.path.startswith("mcp/")

	def render(self):
		return dispatch(self.path, frappe.request)


def mcp_disabled() -> bool:
	"""Site config `kamra_mcp_disabled` turns remote MCP off (demo sites)."""
	return bool(frappe.conf.get("kamra_mcp_disabled"))


def authenticate():
	"""Recognize Kamra bearer tokens before Frappe rejects unknown OAuth tokens."""
	request = getattr(frappe.local, "request", None)
	if not request or request.path != "/mcp" or mcp_disabled():
		return
	if frappe.form_dict.get("cmd"):
		# Frappe would run `cmd` as an endpoint and never reach the MCP
		# dispatcher: the token is good for MCP calls and nothing else
		return
	grant = _bearer(request)
	if grant and frappe.db.get_value("User", grant.user, "enabled"):
		frappe.set_user(grant.user)  # nosemgrep: frappe-setuser -- validated Kamra OAuth bearer, scoped to /mcp; Frappe still enforces the user's IP restrictions


def _header_api_key(request) -> str:
	"""The API key in the Authorization header, read the way Frappe reads
	it (token key:secret, or Basic base64(key:secret)); "" for anything else."""
	kind, _, token = (request.headers.get("Authorization") or "").strip().partition(" ")
	if kind.lower() == "basic":
		try:
			token = base64.b64decode(token).decode()
		except (ValueError, UnicodeDecodeError):
			return ""
	elif kind.lower() != "token":
		return ""
	return token.strip().partition(":")[0]


def connector_key_only_on_mcp():
	"""auth_hooks: a personal connector key is refused everywhere but /mcp.
	It is issued to Front Desk, Housekeeping and the other staff roles with
	no two-step code and no expiry, so on Frappe's REST API it would be a
	way round two-step sign-in; on /mcp it meets the MCP roles and the
	property's MCP switches."""
	request = getattr(frappe.local, "request", None)
	api_key = _header_api_key(request) if request else ""
	if not api_key.startswith(CONNECTOR_KEY_PREFIX):
		return
	if connector_key_expired(api_key):
		raise frappe.AuthenticationError(CONNECTOR_KEY_EXPIRED)
	# Frappe runs `cmd` in place of the path (see authenticate)
	if request.path == "/mcp" and not frappe.form_dict.get("cmd"):
		return
	raise frappe.PermissionError("This key works only on Kamra MCP (/mcp).")


def after_request(request, response):
	"""Keep MCP discovery separate from Frappe's site-wide OAuth server."""
	path = request.path
	metadata = {
		"/.well-known/oauth-authorization-server/mcp/oauth": authorization_server_doc,
		"/.well-known/oauth-protected-resource/mcp": protected_resource_doc,
	}
	if (path != "/mcp" and path not in metadata) or response is None or mcp_disabled():
		return
	if path in metadata:
		if request.method == "GET":
			# Frappe handles /.well-known/* before page renderers. These scoped
			# RFC 8414/9728 paths belong to Kamra; the root documents stay Frappe's.
			response.set_data(json.dumps(metadata[path]()))
			response.status_code = 200
			response.content_type = "application/json"
			_apply_cors(response)
		return
	if response.status_code not in (401, 403):
		return
	challenge = _auth_challenge()
	response.headers["WWW-Authenticate"] = challenge
	# Frappe applies these headers after its own set_authenticate_headers().
	frappe.local.response_headers["WWW-Authenticate"] = challenge


def _auth_challenge() -> str:
	return ('Bearer realm="Kamra", '
	        f'resource_metadata="{protected_resource_url()}", '
	        'scope="kamra.mcp"')


def dispatch(path: str, request) -> Response:
	if mcp_disabled():
		return _json({"error": "mcp_disabled",
		              "error_description": "MCP is turned off on this site."}, 404)
	method = (request.method or "GET").upper()
	if method == "OPTIONS":
		return _response("", 204)

	if path == "mcp/.well-known/oauth-protected-resource":
		return _json(protected_resource_doc())
	if path in (
		"mcp/oauth/.well-known/oauth-authorization-server",
		"mcp/oauth/metadata",
	):
		return _json(authorization_server_doc())

	if path == "mcp/oauth/register":
		if method != "POST":
			return _json({"error": "method_not_allowed"}, 405)
		body = _read_json(request)
		status, payload = handle_register(body)
		return _json(payload, status)

	if path == "mcp/oauth/token":
		if method != "POST":
			return _json({"error": "method_not_allowed"}, 405)
		form = parse_form(request.get_data() or b"")
		if not form and getattr(request, "form", None):
			form = {k: request.form.get(k) for k in request.form}
		status, payload = handle_token(form)
		return _json(payload, status)

	if path == "mcp/oauth/authorize":
		return _authorize(method, request)

	if path == "mcp/guest":      # no key: the hotel's public rooms and prices
		from kamra.agent_ready import guest_mcp
		payload, status = guest_mcp(method, _read_json(request) if method == "POST" else None)
		return _json(payload, status)

	if path == "mcp":
		return _mcp_endpoint(method, request)

	return _json({"error": "not_found"}, 404)


def _authorize(method: str, request) -> Response:
	if method == "GET":
		params = {k: request.args.get(k) for k in request.args}
		status, ctype, body = handle_authorize_get({k: v or "" for k, v in params.items()})
	elif method == "POST":
		form = parse_form(request.get_data() or b"")
		if not form and getattr(request, "form", None):
			form = {k: request.form.get(k) for k in request.form}
		status, ctype, body = handle_authorize_post(form)
	else:
		return _json({"error": "method_not_allowed"}, 405)
	if status == 302:
		resp = Response("", status=302)
		resp.headers["Location"] = body
		_apply_cors(resp)
		return resp
	resp = Response(body, status=status, content_type=f"{ctype}; charset=utf-8")
	_apply_cors(resp)
	return resp


def _mcp_endpoint(method: str, request) -> Response:
	grant, refused = _identity(request)
	if refused is not None:
		return refused
	if method == "DELETE":
		if not grant:
			return _unauthorized()
		return _response("", 204)
	if method == "GET":
		# SSE not implemented; Claude's JSON POST path is enough.
		if not grant:
			return _unauthorized()
		return _response("", 405)
	if method != "POST":
		return _json({"error": "method_not_allowed"}, 405)
	if not grant:
		return _unauthorized()

	frappe.set_user(grant.user)  # nosemgrep: frappe-setuser -- OAuth bearer or API key already validated; impersonate its owner for role-filtered MCP tools
	# MCP roles and the property switches are read on every request, so a
	# change made by an admin applies to the next call, not the next sign-in
	refusal = access_refusal(grant.user, grant.property)
	if refusal:
		return _forbidden(refusal)
	if grant.get("via") != "api_key":
		touch_grant(grant)
	body = _read_json(request)
	if body is None:
		return _rpc_error(None, -32700, "Parse error", 400)
	if isinstance(body, list):
		replies = [_handle_rpc(item, grant) for item in body]
		replies = [r for r in replies if r is not None]
		return _json(replies if replies else None, 200 if replies else 202)
	reply = _handle_rpc(body, grant)
	if reply is None:
		return _response("", 202)
	return _json(reply)


def _identity(request):
	"""(grant, refusal) for this request. The grant carries who is acting and
	for which property: an OAuth bearer, or else a Frappe API key. A refusal
	is a ready response for a valid key that cannot be pinned to a property."""
	grant = _bearer(request)
	if grant:
		return grant, None
	return _api_key(request)


def _bearer(request):
	header = request.headers.get("Authorization") or ""
	if not header.lower().startswith("bearer "):
		return None
	return lookup_access_token(header.split(" ", 1)[1].strip())


def _api_key(request):
	"""A Frappe API key for agents that run unattended - a voice agent on a
	live call has nobody to click Allow, and OAuth access tokens last an
	hour. The agent acts as the key's user, with that user's roles, for one
	property: the one their User Permissions limit them to, or the one named
	in X-Kamra-Property. It is the same reach the key already has on
	Frappe's REST API, so it opens nothing new; regenerating the key under
	Developers revokes it."""
	header = request.headers.get("Authorization") or ""
	if not header.lower().startswith("token "):
		return None, None
	key, _, secret = header.split(" ", 1)[1].strip().partition(":")
	user = _key_user(key, secret)
	if not user:
		return None, None
	if key.startswith(CONNECTOR_KEY_PREFIX) and connector_key_expired(key):
		return None, _json({"error": "invalid_token",
		                    "error_description": CONNECTOR_KEY_EXPIRED}, 401)

	from kamra.authz import restricted_properties
	allowed = restricted_properties(user)
	wanted = unquote((request.headers.get("X-Kamra-Property") or "").strip()).strip()
	if wanted:
		if (allowed is not None and wanted not in allowed) or \
				not frappe.db.exists("Property", wanted):
			return None, _forbidden(f"This key cannot act for {wanted}.")
		prop = wanted
	elif allowed and len(allowed) == 1:
		prop = next(iter(allowed))
	else:
		return None, _forbidden(
			"Name the property in the X-Kamra-Property header: this key's "
			"user is not limited to a single property.")
	return frappe._dict(user=user, property=prop, via="api_key"), None


def _key_user(key: str, secret: str) -> str | None:
	"""The enabled user this key and secret belong to, or None."""
	if not key or not secret:
		return None
	user = frappe.db.get_value("User", {"api_key": key, "enabled": 1}, "name")
	if not user:
		return None
	from frappe.utils.password import get_decrypted_password
	stored = get_decrypted_password("User", user, "api_secret",
	                                raise_exception=False)
	return user if stored and hmac.compare_digest(stored, secret) else None


def _forbidden(message: str) -> Response:
	return _json({"error": "forbidden", "error_description": message}, 403)


def _unauthorized() -> Response:
	resp = _json(
		{
			"error": "invalid_token",
			"error_description": (
				"Sign in with OAuth, or send a Kamra API key "
				"(Authorization: token <api_key>:<api_secret>), to use Kamra MCP."),
		},
		401,
	)
	resp.headers["WWW-Authenticate"] = _auth_challenge()
	return resp


def _handle_rpc(msg: dict, grant) -> dict | None:
	if not isinstance(msg, dict):
		return _rpc_error_body(None, -32600, "Invalid Request")
	rpc_id = msg.get("id", _MISSING)
	method = msg.get("method") or ""
	params = msg.get("params") or {}
	notification = rpc_id is _MISSING
	try:
		result = _dispatch_method(method, params, grant)
	except Exception as exc:
		if notification:
			return None
		return _rpc_error_body(msg.get("id"), -32000, str(exc)[:400])
	if notification:
		return None
	return {"jsonrpc": "2.0", "id": msg.get("id"), "result": result}


_MISSING = object()


def _dispatch_method(method: str, params: dict, grant) -> dict:
	if method == "initialize":
		requested = (params.get("protocolVersion") or PROTOCOL_VERSIONS[0])
		version = requested if requested in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[1]
		return {
			"protocolVersion": version,
			"capabilities": {"tools": {"listChanged": False}},
			"serverInfo": {"name": "kamra", "version": str(TOOL_COUNT), "title": "Kamra PMS"},
			"instructions": INSTRUCTIONS,
		}
	if method in ("notifications/initialized", "notifications/cancelled"):
		return {}
	if method == "ping":
		return {}
	if method == "tools/list":
		tools = permitted_tools(allowed_tools(property=grant.property),
		                        grant_level(grant), property_policy(grant.property))
		return {"tools": mcp_tool_list(tools)}
	if method == "tools/call":
		return _tools_call(params, grant)
	raise ValueError(f"Unknown method: {method}")


def _tools_call(params: dict, grant) -> dict:
	name = params.get("name") or ""
	arguments = params.get("arguments") or {}
	spec = BY_NAME.get(name)
	if not spec:
		return {
			"content": [{"type": "text", "text": f"Unknown tool: {name}"}],
			"isError": True,
		}
	refused = tool_refusal(spec, grant_level(grant), property_policy(grant.property))
	if refused:
		return {"content": [{"type": "text", "text": refused}], "isError": True}
	try:
		result = call_tool(spec, arguments, grant.property)
		text = frappe.as_json(result)
		out = {"content": [{"type": "text", "text": text}], "isError": False}
		# MCP requires structuredContent to be an object; list or scalar results
		# (find_reservations, None) only go in the text block.
		if isinstance(result, dict):
			out["structuredContent"] = json.loads(text)
		return out
	except Exception as exc:
		msg = str(exc)[:800]
		return {
			"content": [{"type": "text", "text": msg}],
			"isError": True,
		}


def _read_json(request):
	raw = request.get_data() or b""
	if not raw:
		return {}
	try:
		return json.loads(raw)
	except ValueError:
		return None


def _json(payload, status: int = 200) -> Response:
	body = "" if payload is None else json.dumps(payload)
	resp = Response(
		body,
		status=status if payload is not None else 202,
		content_type="application/json",
	)
	_apply_cors(resp)
	return resp


def _response(body: str, status: int) -> Response:
	resp = Response(body, status=status)
	_apply_cors(resp)
	return resp


def _rpc_error(rpc_id, code: int, message: str, http: int = 200) -> Response:
	return _json(_rpc_error_body(rpc_id, code, message), http)


def _rpc_error_body(rpc_id, code: int, message: str) -> dict:
	return {
		"jsonrpc": "2.0",
		"id": rpc_id,
		"error": {"code": code, "message": message},
	}


def _apply_cors(resp: Response) -> None:
	resp.headers["Cache-Control"] = "no-store"
	for key, value in CORS_HEADERS.items():
		resp.headers[key] = value
