"""Which company to chase first (#557): one score per company, in money.

Plain rules and no Frappe here; kamra.receivables.chase_order reads the
accounts and words the reasons. The score starts from what is overdue and
adds to it:

  overdue          every overdue bill that is not disputed
  days late        +1% of a bill for each day it is late, up to 90 days
  credit limit     +50% of the overdue amount at a limit used in full, and
                   in proportion below that; nothing when no limit is set
  payment history  +1% of the overdue amount for each day the company
                   usually pays late, up to 50 days; nothing until it has
                   paid MIN_PAID_BILLS bills

The parts add up to the score. It depends on the company's own figures
only, so another company's bill never changes how two others compare. Being
money, scores compare within one currency: rank_accounts refuses a mix."""

from __future__ import annotations

from dataclasses import dataclass, field
from statistics import median

LATE_PER_DAY = 0.01
LATE_CAP_DAYS = 90  # the last aging bucket (90+) starts here
LIMIT_WEIGHT = 0.5
HISTORY_PER_DAY = 0.01
HISTORY_CAP_DAYS = 50
MIN_PAID_BILLS = 5  # fewer paid bills say too little about a company
RECENT_PAID_BILLS = 12  # and older ones say too little about it today


@dataclass(frozen=True)
class Bill:
	amount: float  # still owed on it
	days_late: int  # past the due date; 0 or less is not due yet
	disputed: bool = False


@dataclass(frozen=True)
class Account:
	name: str
	company: str
	currency: str
	bills: list[Bill]
	credit_limit: float | None = None  # None: no limit set; 0: no credit at all
	exposure: float = 0.0  # what counts against the limit
	paid_days_late: list[int] = field(default_factory=list)  # paid bills, latest first


def usual_days_late(paid_days_late: list[int]) -> float | None:
	"""The middle one of the latest paid bills, so a single very late bill
	does not mark a company; None without enough history. Paying early
	counts as on time."""
	recent = [max(days, 0) for days in paid_days_late[:RECENT_PAID_BILLS]]
	return median(recent) if len(recent) >= MIN_PAID_BILLS else None


def limit_used(credit_limit: float | None, exposure: float) -> float | None:
	"""Share of the credit limit in use: 1.0 is all of it, more is over it.
	None when no limit is set. Anything owed on a limit of 0 is all of it."""
	if credit_limit is None:
		return None
	owed = max(exposure, 0.0)
	if credit_limit <= 0:
		return 1.0 if owed else 0.0
	return owed / credit_limit


def score_account(account: Account, digits: int = 2) -> dict | None:
	"""The score of one company and its parts, or None when it has nothing
	overdue that is not disputed."""
	late = [b for b in account.bills if b.days_late > 0 and not b.disputed]
	overdue = round(sum(b.amount for b in late), digits)
	if overdue <= 0:
		return None
	used = limit_used(account.credit_limit, account.exposure)
	usual = usual_days_late(account.paid_days_late)
	parts = {
		"overdue": overdue,
		"days_late": sum(b.amount * LATE_PER_DAY * min(b.days_late, LATE_CAP_DAYS) for b in late),
		"credit_limit": overdue * LIMIT_WEIGHT * min(used or 0.0, 1.0),
		"payment_history": overdue * HISTORY_PER_DAY * min(usual or 0.0, HISTORY_CAP_DAYS),
	}
	parts = {k: round(v, digits) for k, v in parts.items()}
	return {
		"account": account.name,
		"company": account.company,
		"score": round(sum(parts.values()), digits),
		"parts": parts,
		"overdue": overdue,
		"overdue_bills": len(late),
		"days_late": max(b.days_late for b in late),
		"credit_limit": account.credit_limit,
		"limit_used_percent": None if used is None else round(used * 100, 1),
		"enough_history": usual is not None,
		"usual_days_late": usual,
		"paid_bills": min(len(account.paid_days_late), RECENT_PAID_BILLS),
	}


def disputed_bills(account: Account, digits: int = 2) -> dict | None:
	"""What the company disputes, due or not, or None."""
	bills = [b for b in account.bills if b.disputed]
	if not bills:
		return None
	return {
		"account": account.name,
		"company": account.company,
		"disputed": round(sum(b.amount for b in bills), digits),
		"disputed_overdue": round(sum(b.amount for b in bills if b.days_late > 0), digits),
		"disputed_bills": len(bills),
		"days_late": max(max(b.days_late for b in bills), 0),
	}


def rank_accounts(accounts: list[Account], digits: int = 2) -> dict:
	"""{ranked, disputed}: the companies to chase, highest score first, and
	apart from them what is in dispute. A company can be in both. On equal
	scores the larger overdue amount goes first, then the later bill, then
	the company and account name, so the order never depends on the input's."""
	if len({a.currency for a in accounts}) > 1:
		raise ValueError("Amounts in different currencies can't be ranked together.")
	ranked = [row for a in accounts if (row := score_account(a, digits))]
	ranked.sort(key=lambda r: (-r["score"], -r["overdue"], -r["days_late"], r["company"], r["account"]))
	disputed = [row for a in accounts if (row := disputed_bills(a, digits))]
	disputed.sort(key=lambda r: (-r["disputed"], r["company"], r["account"]))
	return {"ranked": [{"rank": i, **row} for i, row in enumerate(ranked, 1)], "disputed": disputed}
