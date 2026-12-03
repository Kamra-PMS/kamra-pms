"""GARP Hotel: Kamra Connect (the vendor's paid hub) is unreachable while
Verify is not offered."""

import frappe
import pytest

from kamra import localization
from kamra.connect import client


class Refused(Exception):
	pass


@pytest.fixture
def no_throw_ui(monkeypatch):
	def fake_throw(msg, exc=None, *args, **kwargs):
		raise Refused(msg)

	monkeypatch.setattr(frappe, "throw", fake_throw)
	monkeypatch.setattr(frappe, "_", lambda s: s)


def test_hub_call_is_refused_when_verify_is_not_offered(no_throw_ui, monkeypatch):
	monkeypatch.setattr(localization, "VENDOR_VERIFY_OFFERED", False)
	sent = []
	client.use_transport(lambda *a, **k: sent.append(a))
	try:
		with pytest.raises(Refused):
			client.call("hello", s=object(), key="any-key")
	finally:
		client.use_transport()
	assert sent == []


def test_hub_call_goes_through_when_verify_is_offered(no_throw_ui, monkeypatch):
	monkeypatch.setattr(localization, "VENDOR_VERIFY_OFFERED", True)
	client.use_transport(lambda name, key, **kw: {"name": name, "key": key})
	try:
		out = client.call("hello", s=object(), key="any-key")
	finally:
		client.use_transport()
	assert out == {"name": "hello", "key": "any-key"}


def test_offered_follows_the_localization_switch(monkeypatch):
	monkeypatch.setattr(localization, "VENDOR_VERIFY_OFFERED", False)
	assert client._offered() is False
	monkeypatch.setattr(localization, "VENDOR_VERIFY_OFFERED", True)
	assert client._offered() is True
