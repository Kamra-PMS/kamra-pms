"""Quota/Apartment block integration boundaries; synthetic storage, real math."""
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock, patch


class D(dict):
	__getattr__ = dict.get


class ApartmentBlockQuotaTest(unittest.TestCase):
	def setUp(self):
		self.frappe = types.ModuleType("frappe")
		self.frappe.db = Mock()
		self.frappe.ValidationError = ValueError
		self.frappe.throw = Mock(side_effect=lambda message, exc=ValueError: (_ for _ in ()).throw(exc(message)))
		self.apartment = types.ModuleType("kamra.apartment")
		self.apartment.apartment_action_allowed = Mock(return_value=True)
		self.enterContext(patch.dict(sys.modules, {"frappe": self.frappe, "kamra.apartment": self.apartment}))
		path = Path(__file__).resolve().parents[1] / "nightly_quota.py"
		spec = importlib.util.spec_from_file_location("quota_apartment_blocks_under_test", path)
		self.q = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(self.q)
		self.safe = self.enterContext(patch.object(self.q, "_assert_safe"))
		self.rows = []
		self.rooms = [D(name=name, room_type="STD") for name in ("A", "B")]
		self.blocks = []
		self.snapshot = self.enterContext(patch.object(self.q, "_snapshot", side_effect=lambda prop:(self.rows,self.rooms,self.blocks)))
		self.enterContext(patch.object(self.q, "_refuse", side_effect=lambda exc: (_ for _ in ()).throw(exc)))
		self.doc = D(doctype="Room Block", name="OLD", property="P", apartment_lease="LEASE",
			room="A", from_date="2031-01-01", to_date="9999-12-31", block_status="Active")

	def stay(self, name="R", **changes):
		row=D(name=name, property="P", room_type="STD", room=None, status="Confirmed",
			check_in_date="2031-01-01", check_out_date="2031-01-03", inventory_purpose="Nightly")
		row.update(changes)
		return row

	def test_open_ended_create_does_not_expand_dates_or_add_a_reservation(self):
		self.assertTrue(self.q._governed_apartment_block(self.doc, "before_validate"))
		self.assertEqual(self.rows, [])
		self.frappe.db.set_value.assert_not_called()
		self.frappe.db.commit.assert_not_called()

	def test_block_create_refuses_losing_existing_unassigned_full_stay(self):
		self.rows=[self.stay()]
		self.blocks=[D(name="OTHER",room="B",from_date="2031-01-01",to_date="2031-01-02",block_status="Active")]
		self.doc["from_date"]="2031-01-02"
		with self.assertRaisesRegex(self.q.math.QuotaError,"assignment_not_proven"):
			self.q._governed_apartment_block(self.doc,"before_validate")
		self.assertEqual(len(self.blocks),1)
		self.assertEqual(self.blocks[0]["name"],"OTHER")

	def test_handover_changes_only_old_block_and_preserves_new_unit_hold(self):
		self.rows=[self.stay(check_in_date="2031-01-03",check_out_date="2031-01-04")]
		self.blocks=[D(name="OLD",room="A",from_date="2031-01-01",to_date="9999-12-31",block_status="Active"),
			D(name="NEW",room="B",from_date="2031-01-02",to_date="9999-12-31",block_status="Active")]
		self.doc["to_date"]="2031-01-02"
		with patch.object(self.q.math,"check_physical",wraps=self.q.math.check_physical) as proof:
			self.assertTrue(self.q._governed_apartment_block(self.doc,"before_validate"))
		post=proof.call_args.args[3]
		self.assertEqual({row["name"]:row["to_date"] for row in post},{"OLD":"2031-01-02","NEW":"9999-12-31"})
		self.assertEqual(self.q.math.eligible(self.rows[0],self.rooms,self.rows,post,exclude="R"),{"A"})
		self.assertEqual(self.blocks[0]["to_date"],"9999-12-31")

	def test_flags_only_raw_write_and_deletion_never_bypass_freeze(self):
		for method in (None,"validate","on_trash","before_trash"):
			with self.subTest(method=method):
				self.assertFalse(self.q._governed_apartment_block(self.doc,method))
		self.apartment.apartment_action_allowed.return_value=False
		self.assertFalse(self.q._governed_apartment_block(self.doc,"before_validate"))
		self.snapshot.assert_not_called()

	def test_generic_block_remains_frozen(self):
		self.doc["apartment_lease"]=None
		self.doc.is_new=lambda:True
		self.frappe.db.get_value.return_value="P"
		with patch.object(self.q,"enabled",return_value=True):
			with self.assertRaisesRegex(ValueError,"freezes physical inventory"):
				self.q.guard_inventory_mutation(self.doc,"before_validate")
		self.snapshot.assert_not_called()

	def test_safety_gate_and_bounded_snapshot_refusal_are_not_ignored(self):
		self.safe.side_effect=self.q.math.QuotaError("pilot_not_authorized")
		with self.assertRaisesRegex(self.q.math.QuotaError,"pilot_not_authorized"):
			self.q._governed_apartment_block(self.doc,"before_validate")
		self.snapshot.assert_not_called()
		self.safe.side_effect=None
		self.snapshot.side_effect=self.q.math.QuotaError("snapshot_bound_exceeded")
		with self.assertRaisesRegex(self.q.math.QuotaError,"snapshot_bound_exceeded"):
			self.q._governed_apartment_block(self.doc,"before_validate")


if __name__=="__main__":
	unittest.main()
