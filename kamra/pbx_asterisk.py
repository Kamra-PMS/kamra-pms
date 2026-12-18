"""The Asterisk connector for hotel phones (kamra.pbx), over ARI - Asterisk's
REST interface - on the hotel's own network.

What Kamra gives Asterisk:
    - a room or staff extension: PJSIP auth, aor and endpoint objects through
      ARI's dynamic configuration (`/asterisk/config/dynamic/res_pjsip/...`),
      kept in Asterisk's own database so they survive a restart; every
      endpoint is in Kamra's context (kamra-phones), and the Phone System
      record adds media options from an allow-list (ENDPOINT_OPTION_KEYS);
    - what the dialplan decides with: global variables KAMRA_LEVEL_<ext>
      (call permission 0-3), KAMRA_DND_<ext> (1/0), KAMRA_GROUP_<ext> (rooms
      of one booking share it; "staff" for staff), KAMRA_DEPT_<ext> (a
      department's members, 101&102) and KAMRA_DEPT_ORDER_<ext> (1: ring them
      one after the other),
      KAMRA_EMERGENCY (the emergency numbers as an alternation, 9999|112) and
      KAMRA_ROOM_TO_ROOM (Same booking | Allow | Deny);
    - a wake-up attempt: an originate of Local/<ext>@kamra-wakeup, which rings
      the room and reports the result to kamra.pbx_api.wakeup_result.

The dialplan that reads these, reports finished calls and emergency calls,
and the Asterisk files it needs are in docs-site/phones-asterisk.md.
"""

from __future__ import annotations

import re

import frappe
import requests

from kamra.pbx import (
	ExtensionLine,
	PbxAdapter,
	PbxResult,
	PropertyLine,
	RoomLine,
	WakeupRing,
	private_allowed,
	url_problem,
)

TIMEOUT = 10
# the dialplan context of every extension Kamra makes: its call permission
# levels, emergency numbers and departments are there, so it is never a
# hotel's option
CONTEXT = "kamra-phones"
DEFAULT_ENDPOINT_OPTIONS = (
	"disallow=all\n"
	"allow=opus,ulaw,alaw\n"
	"webrtc=yes\n"
	"dtls_auto_generate_cert=yes"
)
# the PJSIP endpoint options a hotel may set: codecs, media, NAT, WebRTC and
# the phone's language. Not the context, caller ID, auth, set_var, groups or
# anything else that changes who may call what.
ENDPOINT_OPTION_KEYS = frozenset({
	"allow", "disallow", "webrtc", "dtls_auto_generate_cert", "media_encryption", "direct_media",
	"rtp_symmetric", "force_rport", "rewrite_contact", "ice_support", "use_avpf", "rtcp_mux", "bundle",
	"dtmf_mode", "media_use_received_transport", "timers", "language", "tone_zone",
	"max_audio_streams", "max_video_streams",
})
OPTION_VALUE_RE = re.compile(r"^[A-Za-z0-9_.,:-]{1,100}$")
# what an extension number may be: ARI resource names and dialplan variable names use it as is
EXTENSION_RE = re.compile(r"^[0-9]{1,10}$")


class AsteriskError(Exception):
	def __init__(self, message: str, status: int | None = None):
		super().__init__(message)
		self.status = status


def endpoint_options(text: str | None) -> list[tuple[str, str]]:
	"""The endpoint options every extension gets: Kamra's context, then the
	Phone System's options (one key=value a line, ; for a comment), or the
	defaults when it has none. An option outside ENDPOINT_OPTION_KEYS
	raises AsteriskError."""
	out = [("context", CONTEXT)]
	for row in (text or DEFAULT_ENDPOINT_OPTIONS).splitlines():
		row = row.strip()
		if not row or row.startswith(";"):
			continue
		key, _sep, value = (part.strip() for part in row.partition("="))
		if key not in ENDPOINT_OPTION_KEYS:
			raise AsteriskError(f"phone option {key!r} is not one Kamra sets; allowed: "
			                    + ", ".join(sorted(ENDPOINT_OPTION_KEYS)))
		if not OPTION_VALUE_RE.match(value):
			raise AsteriskError(f"phone option {key}: {value!r} is not a value Kamra sets")
		out.append((key, value))
	return out


class AsteriskAdapter(PbxAdapter):
	key = "asterisk"
	label = "Asterisk (ARI)"

	# --- transport -------------------------------------------------------------------------------

	@classmethod
	def check_system(cls, system) -> None:
		try:
			endpoint_options(system.endpoint_options)
		except AsteriskError as exc:
			frappe.throw(str(exc))

	def _base(self) -> str:
		url = (self.system.url if self.system else "") or ""
		if not url:
			raise AsteriskError("The Phone System has no ARI address (http://<asterisk>:8088/ari).")
		if problem := url_problem(url, resolve=False):
			raise AsteriskError(problem)
		return url.rstrip("/")

	def _auth(self):
		user = self.system.username or ""
		password = self.system.get_password("password", raise_exception=False) or ""
		return (user, password)

	def _req(self, method: str, path: str, params: dict | None = None, body: dict | None = None):
		"""One ARI call. Each connect is checked like the address (an internal
		address is refused even after DNS changes), redirects are not
		followed, and a refusal says its status alone: what came back is
		never shown, in the test or in the last error."""
		from kamra.webhooks import _guarded_adapter
		url = self._base() + path
		try:
			with requests.Session() as s:
				guard = _guarded_adapter(private_ok=private_allowed())
				s.mount("http://", guard)
				s.mount("https://", guard)
				r = s.request(method, url, params=params, json=body, auth=self._auth(), timeout=TIMEOUT,
				              allow_redirects=False)
		except requests.RequestException as exc:
			raise AsteriskError(f"Asterisk did not answer: {exc.__class__.__name__}") from exc
		if r.status_code >= 300:
			raise AsteriskError(f"Asterisk refused {method} {path.split('?')[0]}: {r.status_code}", r.status_code)
		return r.json() if r.content and "json" in r.headers.get("Content-Type", "") else None

	def _var(self, name: str, value) -> None:
		self._req("POST", "/asterisk/variable", params={"variable": name, "value": "" if value is None else str(value)})

	def _object(self, kind: str, ext: str, fields: list[tuple[str, str]]) -> None:
		self._req("PUT", f"/asterisk/config/dynamic/res_pjsip/{kind}/{ext}",
		          body={"fields": [{"attribute": a, "value": v} for a, v in fields]})

	def _account(self, ext: str, name: str, secret: str) -> None:
		"""The extension's SIP account: auth, aor, endpoint. Without a secret
		the account is left as it is (made by hand on the phone system)."""
		if not secret:
			return
		options = endpoint_options(self.system.endpoint_options if self.system else "")
		self._object("auth", ext, [("auth_type", "userpass"), ("username", ext), ("password", secret)])
		self._object("aor", ext, [("max_contacts", "5"), ("remove_existing", "yes"), ("qualify_frequency", "30")])
		shown = name.replace('"', "'")
		self._object("endpoint", ext, [*options, ("auth", ext), ("aors", ext),
		                               ("callerid", f'"{shown}" <{ext}>')])

	def _run(self, what: str, fn) -> PbxResult:
		try:
			fn()
		except AsteriskError as exc:
			return PbxResult(False, self.key, f"{what}: {exc}")
		return PbxResult(True, self.key, f"{what}: applied")

	@staticmethod
	def _check(ext: str):
		if not EXTENSION_RE.match(ext or ""):
			raise AsteriskError(f"extension {ext!r} must be digits only")

	# --- the seam --------------------------------------------------------------------------------

	def apply_room(self, line: RoomLine) -> PbxResult:
		def go():
			self._check(line.extension)
			self._account(line.extension, line.display_name, line.secret)
			if not line.secret:  # a hand-made account still shows the right name
				self._var(f"KAMRA_NAME_{line.extension}", line.display_name)
			self._var(f"KAMRA_LEVEL_{line.extension}", line.level)
			self._var(f"KAMRA_DND_{line.extension}", 1 if line.dnd else 0)
			self._var(f"KAMRA_GROUP_{line.extension}", line.room_group or line.extension)
			self._var(f"KAMRA_MWI_{line.extension}", 1 if line.message_waiting else 0)
		return self._run(f"Room {line.room_number}", go)

	def apply_extension(self, line: ExtensionLine) -> PbxResult:
		def go():
			self._check(line.extension)
			if line.kind == "Department":
				members = [m for m in line.members if EXTENSION_RE.match(m or "")]
				self._var(f"KAMRA_DEPT_{line.extension}", "&".join(members) if line.enabled else "")
				self._var(f"KAMRA_DEPT_ORDER_{line.extension}", "1" if line.ring_strategy == "In order" else "")
				return
			self._account(line.extension, line.display_name, line.secret if line.enabled else "")
			self._var(f"KAMRA_LEVEL_{line.extension}", line.level if line.enabled else 0)
			self._var(f"KAMRA_DND_{line.extension}", 0)
			self._var(f"KAMRA_GROUP_{line.extension}", "staff")
		return self._run(f"Extension {line.extension}", go)

	def remove_extension(self, property: str, extension: str) -> PbxResult:
		def go():
			self._check(extension)
			for kind in ("endpoint", "aor", "auth"):
				try:
					self._req("DELETE", f"/asterisk/config/dynamic/res_pjsip/{kind}/{extension}")
				except AsteriskError as exc:
					if exc.status != 404:
						raise
			for var in ("LEVEL", "DND", "GROUP", "MWI", "NAME", "DEPT", "DEPT_ORDER"):
				self._var(f"KAMRA_{var}_{extension}", "")
		return self._run(f"Extension {extension} removed", go)

	def apply_property(self, line: PropertyLine) -> PbxResult:
		def go():
			numbers = [n for n in line.emergency_numbers if re.fullmatch(r"[0-9]{2,8}", n)]
			self._var("KAMRA_EMERGENCY", "|".join(numbers))
			self._var("KAMRA_ROOM_TO_ROOM", line.room_to_room)
		return self._run("Property", go)

	def ring_wakeup(self, ring: WakeupRing) -> PbxResult:
		def go():
			self._check(ring.extension)
			self._req("POST", "/channels", params={
				"endpoint": f"Local/{ring.extension}@kamra-wakeup", "context": "kamra-wakeup-hold",
				"extension": "s", "priority": 1, "timeout": ring.ring_seconds + 15, "callerId": "Wake-up call",
			}, body={"variables": {"__KAMRA_WAKEUP": ring.wakeup, "__KAMRA_RING": str(ring.ring_seconds)}})
		return self._run(f"Wake-up call to {ring.extension}", go)

	def status(self, property: str) -> dict:
		try:
			rows = self._req("GET", "/endpoints/PJSIP") or []
		except AsteriskError:
			return {}
		return {r.get("resource"): {"online": r.get("state") == "online", "in_call": bool(r.get("channel_ids"))}
		        for r in rows if isinstance(r, dict)}

	def health(self, property: str) -> PbxResult:
		try:
			info = self._req("GET", "/asterisk/info") or {}
		except AsteriskError as exc:
			return PbxResult(False, self.key, str(exc))
		version = (info.get("system") or {}).get("version", "")
		return PbxResult(True, self.key, f"Asterisk {version} answers".strip(), data=info.get("status") or {})

	def started_at(self, property: str) -> str:
		try:
			info = self._req("GET", "/asterisk/info") or {}
		except AsteriskError:
			return ""
		return str((info.get("status") or {}).get("startup_time") or "")
