"""The shapes an engine works with. No Frappe here: the policy that decides
whether an engine may act (kamra.engines.may_act) is plain code too."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

# off: the engine does not run. manual: it recommends only. suggest: it acts
# when it is confident enough. autopilot: it acts, and every action is logged.
MODES = ("off", "manual", "suggest", "autopilot")
# ops: rooms and tasks. money: a price or a charge. guest: reaches a guest.
RISKS = ("ops", "money", "guest")


@dataclass(frozen=True)
class Recommendation:
	"""One thing an engine would do, and why."""

	subject: str  # what it is about: a reservation, a room type and night, a guest
	confidence: float  # 0 to 1
	reason: str  # one sentence a person can check
	action: dict  # what apply() gets
	source_rows: list[dict]  # [{doctype, name}] the engine read
	inputs: dict = field(default_factory=dict)  # the numbers behind the reason
	hold: bool = False  # True: waits for a person whatever the mode


@dataclass(frozen=True)
class Engine:
	"""A deterministic recommender. recommend() only reads. apply() and
	reverse() call the whitelisted function staff use for the same change,
	so its roles, property scope and guardrails decide what goes through."""

	id: str
	label: str
	risk: str
	description: str
	recommend: Callable[[str], list[Recommendation]]
	# (property, action) -> {"outcome": dict, "reverse": dict | None}
	apply: Callable[[str, dict], dict]
	# (property, reverse payload) -> dict; None: the action can't be undone
	reverse: Callable[[str, dict], dict] | None = None


def source(doctype: str, name: str) -> dict:
	return {"doctype": doctype, "name": name}
