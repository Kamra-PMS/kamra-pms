"""Personal connector keys issued before connector keys were limited to /mcp
(my_connector_credentials, logged as `connector_key_issued`) still reach
the whole REST API with no two-step code. Clear the secret of every such
user whose key is not an `mcp-` key, and log each one, so they make a new
connector key in Settings. Safe to run twice: a cleared secret stays
cleared and an `mcp-` key is left alone.

Before the prefix the connector key and the Developers-page key were the
same User key, so a System Manager's key may be an integration's key:
those are left alone (they hold the Developers page and two-step is theirs
to keep)."""

import frappe
from frappe.utils.password import remove_encrypted_password

from kamra.mcp_http import CONNECTOR_KEY_PREFIX


def execute():
	from kamra.savings import log_action
	users = frappe.get_all("Agent Action Log", filters={
		"action_type": "connector_key_issued", "reference_doctype": "User"},
		pluck="reference_name", distinct=True)
	for user in set(filter(None, users)):
		api_key = frappe.db.get_value("User", user, "api_key")
		if api_key is None or api_key.startswith(CONNECTOR_KEY_PREFIX):
			continue
		if "System Manager" in frappe.get_roles(user):
			continue
		if not frappe.db.sql("""SELECT 1 FROM `__Auth` WHERE doctype = 'User'
				AND name = %s AND fieldname = 'api_secret'""", user):
			continue  # no secret: nothing to end
		remove_encrypted_password("User", user, "api_secret")
		log_action("connector_key_ended", "User", user,
		           rationale=f"Security update: {user}'s Claude connector key, made before "
		                     "connector keys were limited to MCP, also opened the whole "
		                     "REST API without a two-step code, so its secret was cleared. "
		                     "Make a new connector key in Settings (it works on MCP only); "
		                     "an integration needs a key from an IT admin on the Developers "
		                     "page or a service account key.")
