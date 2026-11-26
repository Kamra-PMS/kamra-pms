"""Offline regression for business-date review projections and digest stability."""
import hashlib
import json
import unittest
from copy import deepcopy

from kamra.hotel_finance_history import import_review_asof


class TestHotelFinanceHistory(unittest.TestCase):
	def pending(self):
		return {"name": "SYN-IMPORT-1", "business_date": "2031-03-12", "status": "Pending Review",
			"content_hash": "same-source", "reviewed_by": None, "reviewed_at": None,
			"reviewed_business_date": None, "review_note": None}

	def test_future_approval_and_rejection_preserve_past_snapshot_digest(self):
		pending = self.pending()
		before = import_review_asof(pending, "2031-03-12")
		for status in ("Approved", "Rejected"):
			future = {**pending, "status": status, "reviewed_by": "synthetic-finance@example.com",
				"reviewed_at": "2031-03-13 09:00:00", "reviewed_business_date": "2031-03-13",
				"review_note": "A later review note"}
			source = deepcopy(future)
			after = import_review_asof(future, "2031-03-12")
			self.assertEqual(before, after)
			def digest(value):
				return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()
			self.assertEqual(digest(before), digest(after))
			self.assertEqual(future, source)

	def test_review_appears_on_its_own_business_date(self):
		source = {**self.pending(), "status": "Approved", "reviewed_by": "synthetic-finance@example.com",
			"reviewed_at": "2031-03-13 09:00:00", "reviewed_business_date": "2031-03-13",
			"review_note": "Reviewed"}
		snapshot = import_review_asof(source, "2031-03-13")
		self.assertEqual(snapshot["status"], "Approved")
		self.assertEqual(snapshot["review_status"], "Approved")
		self.assertEqual(snapshot["review_note"], "Reviewed")
		self.assertEqual(snapshot["reviewed_by"], source["reviewed_by"])


if __name__ == "__main__":
	unittest.main()
