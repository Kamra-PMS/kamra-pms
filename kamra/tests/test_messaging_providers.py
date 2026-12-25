"""Messaging providers (kamra.messaging): Meta by default, a hooked gateway when named."""

import unittest
from unittest.mock import patch

from kamra import messaging, whatsapp


class Acme(messaging.MessagingProvider):
	kind, key = "whatsapp", "acme"
	sent = []

	def send(self, conn, payload):
		self.sent.append(payload)
		return True, "acme-1"


class Sms(messaging.MessagingProvider):
	kind, key = "sms", "acme"


def hooks(name):
	return {"acme": ["kamra.tests.test_messaging_providers.Acme"]} if name == "kamra_messaging_providers" else []


def get_attr(path):
	return {"kamra.tests.test_messaging_providers.Acme": Acme}[path]


class MessagingProvidersTest(unittest.TestCase):
	def test_meta_is_the_default_and_still_goes_through_post_graph(self):
		with patch("frappe.get_hooks", return_value={}), \
				patch.object(whatsapp, "_post_graph", return_value=(True, "wamid-1")) as post:
			self.assertIsInstance(messaging.provider("whatsapp"), messaging.MetaWhatsApp)
			self.assertEqual(whatsapp._send("conn", {"to": "1"}), (True, "wamid-1"))
		post.assert_called_once_with("conn", {"to": "1"})

	def test_a_hooked_provider_is_used_when_named(self):
		with patch("frappe.get_hooks", side_effect=hooks), patch("frappe.get_attr", side_effect=get_attr):
			p = messaging.provider("whatsapp", "acme")
			self.assertEqual(p.send("conn", {"to": "1"}), (True, "acme-1"))
			self.assertIn("meta", messaging.registered_providers("whatsapp"))
			self.assertIsNone(messaging.provider("sms", "acme"))  # a WhatsApp gateway is not an SMS one
			self.assertIsNone(messaging.provider("whatsapp", "missing"))
