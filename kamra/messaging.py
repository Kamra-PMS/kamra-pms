"""Guest messaging providers - the seam a WhatsApp, SMS or email gateway plugs into.

Kamra ships one: "meta", WhatsApp over Meta's Cloud API (kamra.whatsapp).
Another gateway is a separate Frappe app that subclasses MessagingProvider
and registers it:

    class AcmeWhatsApp(MessagingProvider):
        kind = "whatsapp"
        key = "acme"
        label = "Acme WhatsApp"

        def send(self, conn, payload) -> tuple[bool, str]: ...

    # in your app's hooks.py
    kamra_messaging_providers = {"acme": "acme_kamra.messaging.AcmeWhatsApp"}

send() gets the Channel Provider Connection and a WhatsApp Cloud API message
body, and returns (ok, provider message id or error). It must not raise:
a booking never fails because a gateway is down. Kamra logs every send.
See docs-site/write-a-messaging-plugin.md.
"""

from __future__ import annotations

import frappe

KINDS = ("whatsapp", "sms", "email")


class MessagingProvider:
	kind = ""
	key = ""
	label = ""

	def send(self, conn, payload: dict) -> tuple[bool, str]:
		raise NotImplementedError


class MetaWhatsApp(MessagingProvider):
	kind = "whatsapp"
	key = "meta"
	label = "Meta WhatsApp Cloud API"

	def send(self, conn, payload):
		from kamra import whatsapp
		return whatsapp._post_graph(conn, payload)  # looked up per call: tests and the eval harness patch it


_BUILTIN: dict[str, type[MessagingProvider]] = {MetaWhatsApp.key: MetaWhatsApp}
DEFAULT = {"whatsapp": "meta"}


def registered_providers(kind: str) -> dict[str, type[MessagingProvider]]:
	"""Built-in providers of this kind, then every app's `kamra_messaging_providers` hook."""
	out = {k: c for k, c in _BUILTIN.items() if c.kind == kind}
	hooks = frappe.get_hooks("kamra_messaging_providers") or {}
	# dict hooks merge across apps as {key: [path, ...]}; the last app wins
	for key, paths in (hooks.items() if isinstance(hooks, dict) else []):
		path = paths[-1] if isinstance(paths, (list, tuple)) else paths
		try:
			cls = frappe.get_attr(path)
		except Exception:
			frappe.log_error(title=f"Messaging provider {key} failed to load")
			continue
		if isinstance(cls, type) and issubclass(cls, MessagingProvider) and cls.kind == kind:
			out[key] = cls
	return out


def provider(kind: str, name: str | None = None) -> MessagingProvider | None:
	"""The named provider of this kind, or the built-in default when none is named."""
	if kind not in KINDS:
		frappe.throw(f"Unknown messaging kind {kind}")
	cls = registered_providers(kind).get(name or DEFAULT.get(kind, ""))
	return cls() if cls else None
