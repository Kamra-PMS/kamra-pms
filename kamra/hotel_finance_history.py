"""Pure business-date projections of immutable finance source history."""
from __future__ import annotations


def import_review_asof(statement: dict, business_date: str) -> dict:
	"""Return a report copy without a review performed after its cutoff.

	Approval updates the import's review metadata, but a past workpaper must
	retain its then-pending state and source digest. Never mutate the source
	dictionary: the stored review remains available at its own business date.
	"""
	snapshot = dict(statement)
	reviewed = snapshot.get("reviewed_business_date")
	effective = bool(reviewed and str(reviewed) <= business_date)
	snapshot["review_status"] = snapshot.get("status") if effective else "Pending Review"
	if not effective:
		snapshot["status"] = "Pending Review"
		for field in ("reviewed_by", "reviewed_at", "reviewed_business_date", "review_note"):
			snapshot[field] = None
	return snapshot
