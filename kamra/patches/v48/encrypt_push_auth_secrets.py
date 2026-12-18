"""A phone's auth secret was a plain text field in the row; it is now a Password
field, kept encrypted. Move the secrets of phones saved before. Safe to run again."""

from __future__ import annotations

import frappe
from frappe.utils.password import set_encrypted_password

DOCTYPE = "Kamra Push Subscription"


def execute():
	if not frappe.db.table_exists(DOCTYPE):
		return
	for name, secret in frappe.db.sql("select name, auth_secret from `tabKamra Push Subscription`"):
		if not secret or set(secret) == {"*"}:
			continue  # nothing there, or already sealed (the row then holds only asterisks)
		set_encrypted_password(DOCTYPE, name, secret, "auth_secret")
		frappe.db.sql("update `tabKamra Push Subscription` set auth_secret=%s where name=%s",
		              ("*" * len(secret), name))
