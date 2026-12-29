import importlib.util
import sys
import types
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from kamra.assistant_privacy import processor_disclosure as d
from kamra.assistant_privacy import same_provider


class TestProcessorDisclosure(TestCase):
	def test_matches_by_host(self):
		self.assertIn("Ollama", d("http://127.0.0.1:11434/v1"))
		self.assertIn("Ollama", d("http://gpu-box:11434/v1"))
		self.assertIn("OpenAI", d("https://api.openai.com/v1"))
		self.assertIn("OpenAI", d("https://acme.openai.azure.com/openai"))
		self.assertIn("Gemini", d("https://generativelanguage.googleapis.com/v1beta/openai"))
		self.assertIn("Groq", d("https://api.groq.com/openai/v1"))
		self.assertIn("OpenRouter", d("https://openrouter.ai/api/v1"))
		self.assertIn("TrustedRouter", d("https://api.trustedrouter.com/v1"))

	def test_lookalike_hosts_are_not_trusted(self):
		for url in (
			"https://openai.com.evil.example/v1",
			"https://evil.example/?openrouter.ai",
			"https://notgroq.com",
			"https://api.trustedrouter.com.evil.example/v1",
			None,
			"::bad",
		):
			self.assertNotIn("OpenAI", d(url))
			self.assertNotIn("OpenRouter", d(url))
			self.assertNotIn("Groq", d(url))
			self.assertNotIn("TrustedRouter", d(url))


OPENROUTER = "https://openrouter.ai/api/v1"
TRUSTEDROUTER = "https://api.trustedrouter.com/v1"


class TestKeyStaysWithItsProvider(TestCase):
	def test_same_provider_goes_by_host(self):
		self.assertTrue(same_provider(OPENROUTER, "https://OpenRouter.ai/api/v1/"))
		self.assertTrue(same_provider(None, "https://api.openai.com/v1"))
		self.assertFalse(same_provider(OPENROUTER, TRUSTEDROUTER))
		self.assertFalse(same_provider("::bad", "::bad"))

	def _save(self, old, new, key):
		"""Validate a settings row whose saved base URL was ``old`` (None: a new row)."""
		class Document:
			def __init__(self):
				self.base_url, self.api_key = new, key

			def has_value_changed(self, field):
				return old is None or old != new

			def get_doc_before_save(self):
				return types.SimpleNamespace(base_url=old) if old else None

			def is_dummy_password(self, pwd):
				return "".join(set(pwd)) == "*"

		def throw(msg):
			raise ValueError(msg)

		stubs = {
			"frappe": types.SimpleNamespace(throw=throw, _=lambda s: s),
			"frappe.model": types.ModuleType("frappe.model"),
			"frappe.model.document": types.SimpleNamespace(Document=Document),
			"kamra.assistant": types.SimpleNamespace(check_base_url=lambda url: None),
		}
		path = (Path(__file__).parents[1] / "kamra" / "doctype" / "ai_assistant_settings"
		        / "ai_assistant_settings.py")
		with patch.dict(sys.modules, stubs):
			spec = importlib.util.spec_from_file_location("ai_assistant_settings_under_test", path)
			module = importlib.util.module_from_spec(spec)
			spec.loader.exec_module(module)
			module.AIAssistantSettings().validate()

	def test_a_new_provider_needs_its_own_key(self):
		with self.assertRaisesRegex(ValueError, "Paste the new provider's API key"):
			self._save(OPENROUTER, TRUSTEDROUTER, "*****")

	def test_other_saves_go_through(self):
		self._save(OPENROUTER, TRUSTEDROUTER, "sk-tr-new")  # a key was pasted
		self._save(OPENROUTER, OPENROUTER + "/", "*****")  # still the same host
		self._save(OPENROUTER, TRUSTEDROUTER, "")  # no key is saved
		self._save(None, TRUSTEDROUTER, "sk-tr-new")  # the first save
