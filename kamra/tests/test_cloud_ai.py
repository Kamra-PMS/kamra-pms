from unittest import TestCase
from unittest.mock import Mock, patch

import frappe

from kamra import assistant, cloud_billing
from kamra.cloud_billing import banner_from

PAY = "https://cloud.kamrapms.com/account"


class TestCloudAutopayBanner(TestCase):
	def test_shows_in_the_last_week_without_autopay(self):
		state = {"trial_ends": "2027-01-07", "autopay": False, "failed": False, "pay_url": PAY}
		self.assertIsNone(banner_from(state, today="2026-12-30"))        # 8 days left
		self.assertEqual(banner_from(state, today="2026-12-31")["trial_ends"], "2027-01-07")
		self.assertIsNone(banner_from({**state, "autopay": True}, today="2027-01-06"))

	def test_failed_charge_always_shows_and_bad_links_never(self):
		self.assertTrue(banner_from({"autopay": True, "failed": True, "pay_url": PAY})["failed"])
		self.assertIsNone(banner_from({"failed": True, "pay_url": "javascript:alert(1)"}))
		self.assertIsNone(banner_from(None))


class TestCloudAI(TestCase):
	def test_own_key_wins_then_cloud_then_nothing(self):
		own = frappe._dict(name="x", base_url="https://api.openai.com/v1/", model="m")
		own.get_password = lambda *a, **k: "sk-own"
		with patch("kamra.cloud_billing.hub", return_value=("https://hub.example", "tok")):
			base, model, headers, cloud = assistant._llm(own)
			self.assertEqual((base, cloud), ("https://api.openai.com/v1", False))
			base, model, headers, cloud = assistant._llm(assistant._CLOUD_DEFAULTS)
			self.assertTrue(cloud and base == "https://hub.example/api/method/kamra_hub.api.cloud_chat")
			self.assertEqual(headers["X-Kamra-Connect-Key"], "tok")
			self.assertNotIn("Authorization", headers)      # Frappe on the hub refuses it before our code runs
			self.assertTrue(headers["X-Kamra-Question"])
		with patch("kamra.cloud_billing.hub", return_value=None):
			self.assertIsNone(assistant._llm(assistant._CLOUD_DEFAULTS))

	def test_used_up_message_is_not_about_the_key(self):
		self.assertEqual(assistant._no_credit(True)["code"], "ai_questions_used_up")
		self.assertEqual(assistant._no_credit()["code"], "out_of_credit")


class TestPlanAndBilling(TestCase):
	STATE = {"state": "paid", "plan": "Growth", "addons": [], "amount": 2949, "currency": "INR", "pay_url": PAY, "extra": "no"}

	def _plan(self, conf, answer=None, admin=True):
		frappe.cache().delete_value("kamra-cloud-billing-state")
		reply = Mock(raise_for_status=lambda: None, json=lambda: {"message": answer})
		with patch.dict(frappe.local.conf, {"kamra_cloud_hub_url": None, "kamra_cloud_billing_token": None, **conf}), \
		     patch("kamra.cloud_billing._is_admin", return_value=admin), \
		     patch("kamra.cloud_billing.requests.post", return_value=reply) as post:
			try:
				return cloud_billing.plan(), post
			finally:
				frappe.cache().delete_value("kamra-cloud-billing-state")

	CLOUD = {"kamra_cloud_hub_url": "https://hub.example", "kamra_cloud_billing_token": "tok"}

	def test_self_hosted_has_no_plan_and_never_calls_the_hub(self):
		for conf in ({}, {"kamra_cloud_hub_url": "https://hub.example"}, {"kamra_cloud_billing_token": "tok"}):
			out, post = self._plan(conf)
			self.assertIsNone(out)
			post.assert_not_called()

	def test_cloud_shows_only_the_known_fields(self):
		out, post = self._plan(self.CLOUD, self.STATE)
		self.assertEqual((out["plan"], out["amount"]), ("Growth", 2949))
		self.assertNotIn("extra", out)
		post.assert_called_once()

	def test_no_answer_or_a_bad_link_is_empty(self):
		self.assertEqual(self._plan(self.CLOUD, None)[0], {})
		self.assertEqual(self._plan(self.CLOUD, {**self.STATE, "pay_url": "javascript:alert(1)"})[0], {})

	def test_staff_cannot_see_it(self):
		with self.assertRaises(frappe.PermissionError):
			self._plan(self.CLOUD, self.STATE, admin=False)
