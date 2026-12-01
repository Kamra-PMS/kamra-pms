"""Official Cloud API v3 custom timed PINs only. No unlock/login/SDK endpoints.

Requests have no automatic retries. A transport timeout is an unknown outcome,
not permission to issue another credential. All exceptions are constant codes.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# Region key -> Cloud API host. "EU" is the TTLock App / Open Platform application
# path. "TTHOTEL-EU" is the TTHotel integration path: the hotel's own integration
# credentials and token endpoint live on the Sciener domain, per the TTHotel docs.
HOSTS = {
	"EU": "https://euapi.ttlock.com",
	"TTHOTEL-EU": "https://euapi.sciener.com",
}
REGIONS = tuple(HOSTS)
ADD = "/v3/keyboardPwd/add"
DELETE = "/v3/keyboardPwd/delete"
OAUTH_TOKEN = "/oauth2/token"


class ProviderRefused(Exception):
	pass


class ProviderUnknown(Exception):
	pass


class HttpTransport:
	def post(self, region, path, payload):
		import frappe
		import requests

		if (
			frappe.conf.get("kamra_ttlock_live_enabled") not in (True, 1)
			or path not in (ADD, DELETE, OAUTH_TOKEN)
			or region not in HOSTS
		):
			raise ProviderRefused("provider_disabled")
		try:
			response = requests.post(
				HOSTS[region] + path, data=payload, timeout=(3, 8), allow_redirects=False
			)
			if response.status_code != 200 or len(response.content) > 65536:
				raise ProviderUnknown("provider_outcome_unknown")
			value = response.json()
			if not isinstance(value, dict):
				raise ValueError
			return value
		except Exception:
			# Never retain/log request objects, response bodies or provider errmsg.
			raise ProviderUnknown("provider_outcome_unknown") from None


@dataclass(repr=False)
class Client:
	region: str
	client_id: str = field(repr=False)
	access_token: str = field(repr=False)
	transport: object = field(repr=False)

	def _call(self, path, data, now_ms):
		try:
			value = self.transport.post(
				self.region,
				path,
				{
					"clientId": self.client_id,
					"accessToken": self.access_token,
					"date": now_ms,
					**data,
				},
			)
		except ProviderRefused:
			raise ProviderRefused("provider_refused") from None
		except Exception:
			raise ProviderUnknown("provider_outcome_unknown") from None
		if not isinstance(value, dict):
			raise ProviderUnknown("provider_outcome_unknown")
		if value.get("errcode", 0) != 0:
			raise ProviderRefused("provider_refused")
		return value

	def add(self, lock_id, code, start_ms, end_ms, reference, now_ms):
		value = self._call(
			ADD,
			{
				"lockId": int(lock_id),
				"keyboardPwd": code,
				"keyboardPwdName": reference,
				"keyboardPwdType": 3,
				"startDate": int(start_ms),
				"endDate": int(end_ms),
				"addType": 2,
			},
			now_ms,
		)
		key = value.get("keyboardPwdId")
		if type(key) is not int or key <= 0:
			raise ProviderUnknown("provider_outcome_unknown")
		return str(key)

	def delete(self, lock_id, provider_id, now_ms):
		value = self._call(
			DELETE, {"lockId": int(lock_id), "keyboardPwdId": int(provider_id), "deleteType": 2}, now_ms
		)
		if value.get("errcode") != 0:
			raise ProviderUnknown("provider_outcome_unknown")


def refresh_access_token(region, client_id, client_secret, refresh_token, transport, now_ms):
	try:
		value = transport.post(
			region,
			OAUTH_TOKEN,
			{
				"client_id": client_id,
				"client_secret": client_secret,
				"grant_type": "refresh_token",
				"refresh_token": refresh_token,
			},
		)
	except ProviderRefused:
		raise ProviderRefused("token_refresh_refused") from None
	except Exception:
		raise ProviderUnknown("provider_outcome_unknown") from None
	if not isinstance(value, dict) or value.get("errcode", 0) != 0:
		raise ProviderRefused("token_refresh_refused")
	access_token = value.get("access_token")
	expires_in = value.get("expires_in")
	if not access_token or type(expires_in) is not int or expires_in <= 0:
		raise ProviderUnknown("provider_outcome_unknown")
	return {
		"access_token": str(access_token),
		"refresh_token": str(value.get("refresh_token") or refresh_token),
		"token_expires_ms": int(now_ms) + int(expires_in) * 1000,
	}
