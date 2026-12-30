"""Kamra Cloud: this hotel's AI questions and autopay state, asked from the hub with the
hotel's own billing token. kamra-deploy writes kamra_cloud_billing_token and kamra_cloud_hub_url
into a Cloud site's config; a self-hosted site has neither, and everything here is off."""

import frappe
import requests
from frappe.utils import add_days, cint, getdate, nowdate

ADMIN_ROLES = ("Hotel Admin", "System Manager", "Administrator")


def hub() -> tuple[str, str] | None:
	"""(hub url, billing token) on Kamra Cloud, else None."""
	url, token = frappe.conf.get("kamra_cloud_hub_url"), frappe.conf.get("kamra_cloud_billing_token")
	return (url.rstrip("/"), token) if url and token else None


def _ask(method: str, body: dict | None = None, cache_key: str = "", ttl: int = 0):
	h = hub()
	if not h:
		return None
	if cache_key and (hit := frappe.cache().get_value(cache_key)) is not None:
		return hit or None
	try:
		r = requests.post(f"{h[0]}/api/method/kamra_hub.api.{method}",
		                  json={**(body or {}), "token": h[1]}, timeout=10)
		r.raise_for_status()
		out = r.json().get("message")
	except (requests.RequestException, ValueError):
		out = None      # the hub is down or refused: no banner, no usage line, never an error page
	if cache_key:
		frappe.cache().set_value(cache_key, out or {}, expires_in_sec=ttl if out else 60)   # a failure is asked again soon
	return out


def _is_admin() -> bool:
	return bool(set(frappe.get_roles()) & set(ADMIN_ROLES))


@frappe.whitelist()
def ai_usage():
	"""{used, allowance, wallet_questions, resets_on, packs} for the Assistant screen, or None."""
	return _ask("cloud_ai_usage_state", cache_key="kamra-cloud-ai-usage", ttl=60)


@frappe.whitelist(methods=["POST"])
def ai_topup(questions: int):
	"""A Razorpay link for a pack of AI questions. Admins only: it is a payment."""
	if not _is_admin():
		frappe.throw("Ask a hotel admin to buy more AI questions.", frappe.PermissionError)
	frappe.cache().delete_value("kamra-cloud-ai-usage")
	out = _ask("cloud_ai_topup", {"questions": cint(questions)})
	if not (out and str(out.get("url") or "").startswith("https://")):
		frappe.throw("Kamra Cloud did not answer. Try again in a minute.")
	return out


def banner_from(state: dict | None, today=None) -> dict | None:
	"""Show the autopay banner when a charge failed, or the trial ends within 7 days with no autopay."""
	if not state or not str(state.get("pay_url") or "").startswith("https://"):
		return None
	ends = state.get("trial_ends")
	soon = bool(ends) and not state.get("autopay") and getdate(ends) <= add_days(getdate(today or nowdate()), 7)
	if not (soon or state.get("failed")):
		return None
	return {"trial_ends": ends, "failed": bool(state.get("failed")), "pay_url": state["pay_url"]}


def _state():
	return _ask("cloud_billing_state", cache_key="kamra-cloud-billing-state", ttl=600)


@frappe.whitelist()
def autopay_banner():
	if not _is_admin():
		return None
	return banner_from(_state())


PLAN_KEYS = ("state", "plan", "addons", "billing_cycle", "amount", "currency", "trial_ends", "paid_until",
             "service_ends", "autopay", "pay_url")


@frappe.whitelist()
def plan():
	"""What this hotel pays Kamra Cloud, for Settings, Plan and billing. None on a self-hosted site,
	which has no plan and never asks the hub. {} when the hub did not answer."""
	if not _is_admin():
		frappe.throw(frappe._("Only a hotel admin can see the plan."), frappe.PermissionError)
	if not hub():
		return None
	state = _state()
	if not state or not str(state.get("pay_url") or "").startswith("https://"):
		return {}
	return {k: state.get(k) for k in PLAN_KEYS}
