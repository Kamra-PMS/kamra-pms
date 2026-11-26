"""Protect manual payout proof before native File lifecycle side effects.

Frappe v16.25 runs doc_events after the corresponding controller method.
In particular, native File.on_trash can remove bytes before an on_trash
hook refuses deletion. Keep the existing hooks as a second boundary, and
compose this mixin with other File extensions through super().
"""


class ProtectedManualPayoutFile:
	def _payout_evidence_guard(self, method):
		from kamra.manual_payout import protect_evidence
		protect_evidence(self, method)

	def before_insert(self):
		self._payout_evidence_guard("before_insert")
		result = super().before_insert()
		# Native File insertion may resolve an upload to an existing URL.
		self._payout_evidence_guard("before_insert")
		return result

	def before_validate(self):
		self._payout_evidence_guard("before_validate")
		parent = getattr(super(), "before_validate", None)
		if parent:
			return parent()

	def validate(self):
		self._payout_evidence_guard("validate")
		return super().validate()

	def on_trash(self):
		from kamra.manual_payout import protect_delete
		protect_delete(self, "on_trash")
		return super().on_trash()

	def before_rename(self, *args, **kwargs):
		from kamra.manual_payout import protect_rename
		protect_rename(self, "before_rename", *args, **kwargs)
		parent = getattr(super(), "before_rename", None)
		if parent:
			return parent(*args, **kwargs)

	def save_file(self, *args, **kwargs):
		# optimize_file reaches this before ordinary Document.save/validate.
		self._payout_evidence_guard("save_file")
		return super().save_file(*args, **kwargs)

	def write_file(self, *args, **kwargs):
		# Native save_file has now resolved its final physical target URL.
		self._payout_evidence_guard("write_file")
		return super().write_file(*args, **kwargs)
