from frappe.model.document import Document


class ApartmentBillingOperation(Document):
	def validate(self):
		from kamra.apartment_billing import validate_billing_document
		validate_billing_document(self)

	def on_trash(self):
		from kamra.apartment_billing import refuse_billing_change
		refuse_billing_change()

	def before_rename(self, *args, **kwargs):
		from kamra.apartment_billing import refuse_billing_change
		refuse_billing_change()

