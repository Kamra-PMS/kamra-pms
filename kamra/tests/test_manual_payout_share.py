"""Bounded DocShare guard regressions; no Frappe site, shares or network."""

from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Denied(Exception):
	pass


class Row(dict):
	def __getattr__(self, key):
		if key.startswith("__"):
			raise AttributeError(key)
		return self.get(key)


class Share(Row):
	def is_new(self):
		return self.get("_new", False)

	def get_doc_before_save(self):
		return self.get("_old")


class ManualPayoutShareTests(unittest.TestCase):
	def setUp(self):
		import importlib.util
		path = ROOT / "tests/test_manual_payout_file.py"
		spec = importlib.util.spec_from_file_location("share_proof_boundary", path)
		module = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(module)
		self.fixture = module.ManualPayoutFileTests()
		self.fixture.setUp()
		self.addCleanup(self.fixture.doCleanups)
		self.fixture.bills.clear()
		self.fixture.bills.update({"MANUAL": 1, "ORDINARY-BILL": 0})
		self.fixture.files.clear()
		self.fixture.files.update({
			"PROOF": Row(name="PROOF", attached_to_doctype="Vendor Bill", attached_to_name="MANUAL",
			 file_url="/private/files/payout-proof.jpg", content_hash="protected-proof", is_private=1),
			"ORDINARY": Row(name="ORDINARY", attached_to_doctype="Property", attached_to_name="HOTEL",
			 file_url="/private/files/ordinary.jpg", content_hash="ordinary", is_private=1),
			"URL-ALIAS": Row(name="URL-ALIAS", attached_to_doctype="Property", attached_to_name="HOTEL",
			 file_url="/private/files/payout-proof.jpg", content_hash="different-hash", is_private=1),
			"HASH-ALIAS": Row(name="HASH-ALIAS", attached_to_doctype=None, attached_to_name=None,
			 file_url="/private/files/other-name.jpg", content_hash="protected-proof", is_private=1),
		})
		self.reads = self.fixture.reads
		self.guard = self.fixture.api.protect_share

	def share(self, doctype, name, *, new=True, old=None):
		return Share(share_doctype=doctype, share_name=name, user="other-property@example.invalid",
			read=1, write=0, share=0, submit=0, _new=new, _old=old)

	def test_new_manual_payout_bill_share_is_denied(self):
		with self.assertRaises(self.fixture.api.frappe.PermissionError):
			self.guard(self.share("Vendor Bill", "MANUAL"), "before_insert")

	def test_new_bound_proof_share_is_denied(self):
		with self.assertRaises(self.fixture.api.frappe.PermissionError):
			self.guard(self.share("File", "PROOF"), "before_validate")

	def test_proof_url_alias_share_is_denied(self):
		with self.assertRaises(self.fixture.api.frappe.PermissionError):
			self.guard(self.share("File", "URL-ALIAS"), "validate")

	def test_proof_hash_alias_share_is_denied(self):
		with self.assertRaises(self.fixture.api.frappe.PermissionError):
			self.guard(self.share("File", "HASH-ALIAS"), "validate")

	def test_ordinary_supplier_bill_share_is_untouched(self):
		self.assertIsNone(self.guard(self.share("Vendor Bill", "ORDINARY-BILL"), "validate"))

	def test_ordinary_private_file_share_is_untouched(self):
		self.assertIsNone(self.guard(self.share("File", "ORDINARY"), "validate"))

	def test_unrelated_document_does_not_query_or_change_permissions(self):
		self.assertIsNone(self.guard(self.share("Property", "MANUAL"), "validate"))
		self.assertEqual(self.reads, [])

	def test_retargeting_an_ordinary_share_to_manual_bill_is_denied(self):
		old = self.share("File", "ORDINARY")
		with self.assertRaises(self.fixture.api.frappe.PermissionError):
			self.guard(self.share("Vendor Bill", "MANUAL", new=False, old=old), "before_validate")

	def test_retargeting_an_ordinary_share_to_bound_proof_is_denied(self):
		old = self.share("File", "ORDINARY")
		with self.assertRaises(self.fixture.api.frappe.PermissionError):
			self.guard(self.share("File", "PROOF", new=False, old=old), "before_validate")

	def test_updating_a_previously_protected_share_is_denied(self):
		old = self.share("File", "PROOF")
		with self.assertRaises(self.fixture.api.frappe.PermissionError):
			self.guard(self.share("File", "ORDINARY", new=False, old=old), "validate")

	def test_zero_rights_update_does_not_bypass_protected_target_policy(self):
		doc = self.share("File", "PROOF", new=False)
		doc.update(read=0, write=0, share=0, submit=0)
		with self.assertRaises(self.fixture.api.frappe.PermissionError):
			self.guard(doc, "validate")

	def test_deleting_share_is_allowed_without_looking_up_private_target(self):
		for event in ("on_trash", "after_delete"):
			with self.subTest(event=event):
				self.assertIsNone(self.guard(self.share("File", "PROOF", new=False), event))
		self.assertEqual(self.reads, [])

	def test_missing_target_is_left_to_native_docshare_validation(self):
		self.assertIsNone(self.guard(self.share("File", None), "validate"))
		self.assertIsNone(self.guard(self.share("File", "MISSING"), "validate"))


class ManualPayoutShareHookTests(unittest.TestCase):
	def block(self):
		source = (ROOT / "hooks.py").read_text()
		marker = "# DocShare read fallback must not expose private manual payout records/proof."
		self.assertEqual(source.count(marker), 1)
		tree = ast.parse(source)
		nodes = []
		for node in tree.body:
			if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name)
			 and target.id == "_payout_share_events" for target in node.targets):
				nodes.append(node)
			elif isinstance(node, ast.For) and isinstance(node.target, ast.Name) and node.target.id == "_payout_share_event":
				nodes.append(node)
			elif isinstance(node, ast.Delete) and any(isinstance(target, ast.Name)
			 and target.id == "_payout_share_events" for target in node.targets):
				nodes.append(node)
		self.assertEqual(len(nodes), 3)
		return compile(ast.fix_missing_locations(ast.Module(body=nodes, type_ignores=[])), str(ROOT / "hooks.py"), "exec")

	def test_hooks_are_additive_idempotent_and_do_not_intercept_delete(self):
		prior = {
			"File": {"validate": ["other.file_guard"]},
			"DocShare": {"before_insert": "other.share_insert", "before_validate": ("other.share_early",),
			 "validate": ["kamra.ota_finance_reconciliation.protect_statement_share"], "on_trash": "other.unshare"},
		}
		env = {"doc_events": prior}
		code = self.block()
		exec(code, env)
		exec(code, env)
		self.assertEqual(prior["File"], {"validate": ["other.file_guard"]})
		for event, expected in (("before_insert", "other.share_insert"),
		 ("before_validate", "other.share_early"),
		 ("validate", "kamra.ota_finance_reconciliation.protect_statement_share")):
			self.assertEqual(prior["DocShare"][event], [expected, "kamra.manual_payout.protect_share"])
		self.assertEqual(prior["DocShare"]["on_trash"], "other.unshare")
		self.assertNotIn("after_delete", prior["DocShare"])

	def test_hooks_create_only_the_three_write_boundaries(self):
		env = {"doc_events": {}}
		exec(self.block(), env)
		self.assertEqual(env["doc_events"], {"DocShare": {
			event: ["kamra.manual_payout.protect_share"]
			for event in ("before_insert", "before_validate", "validate")}})


if __name__ == "__main__":
	unittest.main()
