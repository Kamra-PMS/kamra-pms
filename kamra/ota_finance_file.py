"""Run evidence guards before native File methods can move or delete bytes.

Frappe v16.25.0 doc_events execute after the controller method. A late
validate/on_trash hook alone cannot protect original statement bytes.
The cooperative File extension keeps ordinary file behavior unchanged.
"""


class ProtectedStatementFile:
	def _statement_guard(self, method):
		from kamra.ota_finance_reconciliation import protect_statement_file
		protect_statement_file(self, method)

	def before_insert(self):
		self._statement_guard("before_insert")
		result = super().before_insert()
		# Native File insertion can resolve a new upload to an existing URL.
		self._statement_guard("before_insert")
		return result

	def validate(self):
		self._statement_guard("validate")
		return super().validate()

	def on_trash(self):
		self._statement_guard("on_trash")
		return super().on_trash()

	def before_rename(self, *args, **kwargs):
		self._statement_guard("before_rename")
		parent = getattr(super(), "before_rename", None)
		if parent:
			return parent(*args, **kwargs)

	def save_file(self, *args, **kwargs):
		# Native optimize_file reaches this before Document.save/validate.
		self._statement_guard("save_file")
		return super().save_file(*args, **kwargs)

	def write_file(self, *args, **kwargs):
		# Native save_file_on_filesystem has resolved its final target URL.
		self._statement_guard("write_file")
		return super().write_file(*args, **kwargs)
