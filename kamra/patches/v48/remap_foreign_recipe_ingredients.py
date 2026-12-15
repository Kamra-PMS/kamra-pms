"""A dish or recipe may now only use its own property's ingredients
(kamra.inventory.check_recipe). Older Banquet Dish and Menu Item recipes can
still point at another property's: move each such line to the ingredient of
the same name (trimmed, any case) at the dish's own property when there is
exactly one, and list the rest in one Error Log for staff to fix by hand.

Direct db updates, so no validation runs. Safe to run again: a moved line is
no longer foreign, and the rest are only listed again."""

import frappe


def execute():
	moved, left = [], []
	own: dict[str, dict[str, list[str]]] = {}
	for dt in ("Banquet Dish", "Menu Item"):
		for r in frappe.db.sql(f"""
				SELECT r.name, r.parent, r.ingredient, d.property, i.ingredient_name
				FROM `tabMenu Item Ingredient` r
				JOIN `tab{dt}` d ON d.name = r.parent
				JOIN `tabIngredient` i ON i.name = r.ingredient
				WHERE r.parenttype = %s AND r.parentfield = 'recipe'
				  AND COALESCE(i.property, '') != COALESCE(d.property, '')""", dt, as_dict=True):
			if r.property not in own:
				own[r.property] = {}
				for i in frappe.get_all("Ingredient", filters={"property": r.property},
				                        fields=["name", "ingredient_name"]):
					own[r.property].setdefault(_key(i.ingredient_name), []).append(i.name)
			match = own[r.property].get(_key(r.ingredient_name), [])
			line = f"{dt} {r.parent} ({r.property}): {r.ingredient}"
			if len(match) == 1:
				frappe.db.set_value("Menu Item Ingredient", r.name, "ingredient", match[0],
				                    update_modified=False)
				moved.append(f"{line} -> {match[0]}")
			else:
				left.append(f"{line} - {len(match)} of the same name at this property")
	if moved:
		print(f"Recipe lines moved to their own property's ingredient: {len(moved)}")
	if left:
		frappe.log_error(
			title="Recipe lines using another property's ingredient (fix by hand)",
			message="\n".join(left))
		print("Recipe lines using another property's ingredient (fix by hand):\n" + "\n".join(left))


def _key(name: str | None) -> str:
	return (name or "").strip().lower()
