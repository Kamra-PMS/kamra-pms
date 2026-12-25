"""Site health and version checks for self-hosted / cloud installs.

Read-only diagnostics for Admin → System Health. Upgrade is guided (bench /
Docker / Frappe Cloud) — we never mutate the install from this screen.

Also powers a WordPress-style update nag: a scheduled GitHub poll warms the
cache, and admins see an in-app banner when the site is behind latest stable.
"""

from __future__ import annotations

import json
import re
import shutil
from datetime import datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import frappe
from frappe.utils import add_to_date, cint, get_datetime, now_datetime

from kamra import __version__ as KAMRA_VERSION
from kamra.authz import require_perm, require_roles

GITHUB_REPO = "Kamra-PMS/kamra-pms"
GITHUB_LATEST = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
GITHUB_RELEASES = f"https://github.com/{GITHUB_REPO}/releases"
CACHE_KEY = "kamra:github_latest_release"
# Outlives the twice-daily scheduler poll, so admins never wait on GitHub.
CACHE_TTL = 13 * 3600
# A failed fetch is cached too: an offline site must not hold a worker for
# the full timeout on every admin page load.
FAIL_TTL = 3600
# Per-user dismiss / snooze for the in-app update nag (DefaultValue).
NAG_DISMISS_KEY = "kamra_update_nag_dismiss"


def _parse_semver(tag: str) -> tuple[int, int, int] | None:
	"""v2.6.2 / 2.6.2 → (2, 6, 2). Ignores prerelease suffixes for compare."""
	m = re.match(r"^v?(\d+)\.(\d+)\.(\d+)", (tag or "").strip())
	if not m:
		return None
	return int(m.group(1)), int(m.group(2)), int(m.group(3))


def _cmp_semver(a: str, b: str) -> int | None:
	"""-1 if a < b, 0 equal, 1 if a > b, None if unparsable."""
	pa, pb = _parse_semver(a), _parse_semver(b)
	if not pa or not pb:
		return None
	if pa < pb:
		return -1
	if pa > pb:
		return 1
	return 0


def _fetch_github_latest() -> dict:
	cached = frappe.cache.get_value(CACHE_KEY)
	if isinstance(cached, dict):
		return cached

	req = Request(
		GITHUB_LATEST,
		headers={
			"Accept": "application/vnd.github+json",
			"User-Agent": f"Kamra-PMS/{KAMRA_VERSION}",
			"X-GitHub-Api-Version": "2022-11-28",
		},
	)
	try:
		with urlopen(req, timeout=8) as resp:  # nosemgrep: python.lang.security - public GitHub API over HTTPS
			payload = json.loads(resp.read().decode("utf-8"))
	except (HTTPError, URLError, TimeoutError, ValueError, OSError) as e:
		failed = {
			"ok": False,
			"error": str(e)[:200],
			"tag": None,
			"name": None,
			"url": GITHUB_RELEASES,
			"published_at": None,
		}
		frappe.cache.set_value(CACHE_KEY, failed, expires_in_sec=FAIL_TTL)
		return failed

	tag = (payload.get("tag_name") or "").strip()
	out = {
		"ok": True,
		"error": None,
		"tag": tag,
		"name": payload.get("name") or tag,
		"url": payload.get("html_url") or GITHUB_RELEASES,
		"published_at": payload.get("published_at"),
		"body_preview": (payload.get("body") or "")[:400],
	}
	frappe.cache.set_value(CACHE_KEY, out, expires_in_sec=CACHE_TTL)
	return out


def _check(id_: str, title: str, status: str, detail: str, *,
           link: str | None = None) -> dict:
	"""status: passed | attention | failed | info"""
	return {
		"id": id_,
		"title": title,
		"status": status,
		"detail": detail,
		"link": link,
	}


def _disk_check() -> dict:
	try:
		usage = shutil.disk_usage(frappe.get_site_path())
		free_gb = usage.free / (1024 ** 3)
		total_gb = usage.total / (1024 ** 3)
		pct_free = (usage.free / usage.total) * 100 if usage.total else 0
		if free_gb < 2 or pct_free < 5:
			status = "failed"
		elif free_gb < 5 or pct_free < 10:
			status = "attention"
		else:
			status = "passed"
		return _check(
			"disk",
			"Disk space",
			status,
			f"{free_gb:.1f} GB free of {total_gb:.1f} GB ({pct_free:.0f}% free).",
		)
	except OSError as e:
		return _check("disk", "Disk space", "info", f"Could not measure: {e}")


def _scheduler_check() -> dict:
	enabled = cint(frappe.db.get_single_value("System Settings", "enable_scheduler"))
	if enabled:
		return _check(
			"scheduler",
			"Scheduler",
			"passed",
			"Background jobs are enabled (night audit, reminders, sync).",
		)
	return _check(
		"scheduler",
		"Scheduler",
		"attention",
		"Scheduler is off — night audit and reminder jobs will not run.",
		link="/app/system-settings",
	)


def _database_check() -> dict:
	try:
		frappe.db.sql("select 1")
		return _check("database", "Database", "passed", "Responding to queries.")
	except Exception as e:
		return _check("database", "Database", "failed", str(e)[:200])


def _frappe_check() -> dict:
	ver = getattr(frappe, "__version__", None) or "unknown"
	major = int(str(ver).split(".")[0]) if str(ver)[0:1].isdigit() else 0
	if major and major < 16:
		status = "attention"
		detail = f"Frappe {ver} — Kamra targets Frappe v16."
	else:
		status = "passed"
		detail = f"Frappe {ver}."
	return _check("frappe", "Frappe", status, detail)


def _apps_check() -> dict:
	apps = frappe.get_installed_apps()
	need = ["frappe", "kamra"]
	missing = [a for a in need if a not in apps]
	if missing:
		return _check(
			"apps",
			"Installed apps",
			"failed",
			f"Missing required app(s): {', '.join(missing)}. Installed: {', '.join(apps)}.",
		)
	optional = [a for a in ("payments", "erpnext", "hrms") if a in apps]
	extra = f" Optional: {', '.join(optional)}." if optional else ""
	return _check(
		"apps",
		"Installed apps",
		"passed",
		f"kamra + frappe present.{extra}",
	)


def _timezone_check() -> dict:
	site_tz = frappe.db.get_single_value("System Settings", "time_zone") or ""
	props = frappe.get_all("Property", fields=["name", "timezone"], limit=5)
	if not props:
		return _check(
			"timezone",
			"Time zone",
			"attention",
			f"Site clock is {site_tz or 'unset'}; no Property yet.",
		)
	mismatched = [
		p.name for p in props
		if (p.timezone or "").strip() and (p.timezone or "").strip() != site_tz
	]
	if mismatched and len(props) == 1:
		return _check(
			"timezone",
			"Time zone",
			"attention",
			f"Property timezone differs from site ({site_tz}). "
			"Set Time zone under Admin → Settings → Property.",
			link="/kamra/settings",
		)
	return _check(
		"timezone",
		"Time zone",
		"passed",
		f"Site clock: {site_tz or 'unset'}.",
	)


def _managed_updates() -> bool:
	"""The host installs updates (site config `kamra_managed_updates`): a hotel on managed
	hosting cannot run them, so it is not asked to."""
	return bool(cint(frappe.conf.get("kamra_managed_updates")))


def _version_check(latest: dict) -> dict:
	installed = KAMRA_VERSION
	if _managed_updates():
		return _check(
			"version",
			"Version",
			"passed",
			f"Installed {installed}. Your host installs updates for you.",
			link=GITHUB_RELEASES,
		)
	tag = latest.get("tag")
	url = latest.get("url") or GITHUB_RELEASES
	if not latest.get("ok") or not tag:
		return _check(
			"version",
			"Version",
			"info",
			f"Installed {installed}. Could not reach GitHub "
			f"({latest.get('error') or 'unknown'}).",
			link=url,
		)
	cmp = _cmp_semver(installed, tag)
	if cmp is None:
		return _check(
			"version",
			"Version",
			"info",
			f"Installed {installed}; latest on GitHub is {tag}.",
			link=url,
		)
	if cmp < 0:
		return _check(
			"version",
			"Version",
			"attention",
			f"Installed {installed} — latest stable is {tag.lstrip('v')}.",
			link=url,
		)
	if cmp > 0:
		return _check(
			"version",
			"Version",
			"info",
			f"Installed {installed} is ahead of latest GitHub release {tag} "
			"(develop / pre-release build).",
			link=url,
		)
	return _check(
		"version",
		"Version",
		"passed",
		f"Installed {installed} matches latest stable {tag}.",
		link=url,
	)


def _upgrade_payload() -> dict:
	return {
		"docs": "https://kamrapms.com/docs/self-hosting/",
		"releases": GITHUB_RELEASES,
		"docker_latest": "ghcr.io/kamra-pms/kamra:latest",
		"docker_nightly": "ghcr.io/kamra-pms/kamra:nightly",
		# Hard rule: no backup, no update. Docker install.sh update already
		# aborts if backup fails; bench operators must do the same first step.
		"bench": (
			"bench --site <site> backup --with-files && "
			"bench get-app kamra https://github.com/Kamra-PMS/kamra-pms "
			"--branch main && bench --site <site> migrate && bench build "
			"--app kamra && bench restart"
		),
		"note": (
			"Kamra does not auto-upgrade or downgrade the site from this "
			"screen. Rule: take a full backup before every update — if the "
			"backup fails, stop. Docker: sudo /opt/kamra/install.sh update "
			"(backs up first, aborts on failure). Bench: run "
			"`bench --site <site> backup --with-files` before migrate. "
			"To leave a newer tag, pin the previous vX.Y.Z with "
			"KAMRA_TAG=… install.sh update (see docs: Going back). "
			"Frappe Cloud: create a Marketplace release from main."
		),
	}


def _is_behind(latest: dict) -> bool:
	"""True when installed Kamra is a lower SemVer than GitHub latest stable."""
	tag = latest.get("tag") if latest.get("ok") else None
	if not tag:
		return False
	cmp = _cmp_semver(KAMRA_VERSION, tag)
	return cmp is not None and cmp < 0


def _read_nag_dismiss(user: str | None = None) -> dict | None:
	raw = frappe.defaults.get_user_default(
		NAG_DISMISS_KEY, user=user or frappe.session.user,
	)
	if not raw:
		return None
	try:
		data = json.loads(raw) if isinstance(raw, str) else raw
	except (TypeError, ValueError):
		return None
	return data if isinstance(data, dict) else None


def _nag_is_dismissed(tag: str) -> bool:
	"""Hidden when this tag was dismissed, or snoozed until a future time."""
	data = _read_nag_dismiss()
	if not data:
		return False
	dismissed_tag = (data.get("tag") or "").strip()
	if not dismissed_tag:
		return False
	# A newer GitHub release than the one we dismissed → show again.
	cmp = _cmp_semver(dismissed_tag, tag)
	if cmp is not None and cmp < 0:
		return False
	if dismissed_tag != tag:
		return False
	until = data.get("until")
	if until:
		try:
			return get_datetime(until) > now_datetime()
		except Exception:
			return False
	# Permanent dismiss for this exact tag (until a newer release).
	return True


def poll_github_releases():
	"""Scheduler: refresh the GitHub latest-release cache (no UI side effects)."""
	frappe.cache.delete_value(CACHE_KEY)
	_fetch_github_latest()


@frappe.whitelist()
@require_perm("Property", "configure")
def update_nag():
	"""Lightweight check for the in-app update banner (admins only)."""
	# Shared playground installs are not upgradable by the visitor.
	if frappe.db.get_default("kamra_demo_mode") == "1":
		return {"available": False, "reason": "demo"}

	if _managed_updates():
		return {"available": False, "reason": "managed"}

	latest = _fetch_github_latest()
	if not _is_behind(latest):
		return {
			"available": False,
			"installed": KAMRA_VERSION,
			"latest": latest,
		}

	tag = latest.get("tag") or ""
	if _nag_is_dismissed(tag):
		return {
			"available": False,
			"reason": "dismissed",
			"installed": KAMRA_VERSION,
			"latest": latest,
		}

	return {
		"available": True,
		"installed": KAMRA_VERSION,
		"latest": latest,
		"upgrade": _upgrade_payload(),
	}


@frappe.whitelist()
@require_perm("Property", "configure")
def dismiss_update_nag(tag: str, snooze_days: int = 0):
	"""Hide the nag for this release.

	snooze_days > 0 → remind later. snooze_days == 0 → dismiss until a newer
	GitHub release appears.
	"""
	tag = (tag or "").strip()
	if not tag:
		frappe.throw("Missing release tag.")

	payload: dict = {"tag": tag}
	days = cint(snooze_days)
	if days > 0:
		payload["until"] = str(
			add_to_date(now_datetime(), days=min(days, 90)),
		)

	frappe.defaults.set_user_default(NAG_DISMISS_KEY, json.dumps(payload))
	return {"ok": True, "dismissed": payload}


@frappe.whitelist(methods=["POST"])
@require_roles("System Manager", "Administrator")
def take_site_backup(with_files: int = 1):
	"""Full site backup before an update. Hard rule: operators (and
	`deploy/update-bench.sh` / `install.sh update`) must succeed here
	before migrate. Returns the archive paths under private/backups."""
	from frappe.utils.backups import new_backup

	backup = new_backup(ignore_files=not cint(with_files))
	# new_backup returns a BackupGenerator; expose the paths Desk lists.
	paths = {
		"database": getattr(backup, "backup_path_db", None),
		"public_files": getattr(backup, "backup_path_files", None),
		"private_files": getattr(backup, "backup_path_private_files", None),
		"config": getattr(backup, "backup_path_conf", None),
		"site": frappe.local.site,
		"with_files": bool(cint(with_files)),
	}
	frappe.logger("kamra").info(f"take_site_backup ok site={paths['site']}")
	return paths


@frappe.whitelist()
@require_perm("Property", "configure")
def list_site_backups():
	"""The backups on this server, newest first. Going back to one replaces the live
	database, so it is a command run on the server (deploy/restore-bench.sh), never a
	button here. Kamra Cloud keeps its copies off this server and restores them for the hotel."""
	site = frappe.local.site
	if frappe.conf.get("kamra_allowed_modules"):      # set by Kamra Cloud when it makes the site
		return {"cloud": True, "backups": []}
	backups = []
	for db in Path(frappe.get_site_path("private", "backups")).glob("*-database*.sql.gz"):
		taken = re.match(r"(\d{8})_(\d{6})-", db.name)
		if not taken:
			continue
		stem = db.name.split("-database")[0]
		backups.append({
			"name": db.name,
			"taken_on": str(datetime.strptime("".join(taken.groups()), "%Y%m%d%H%M%S")),
			"size_mb": round(db.stat().st_size / 1024 ** 2, 1),
			"with_files": any(db.parent.glob(f"{stem}-files*")),
		})
	backups.sort(key=lambda b: b["name"], reverse=True)
	return {
		"cloud": False,
		"backups": backups,
		"can_back_up": bool({"System Manager", "Administrator"} & set(frappe.get_roles())),
		# Frappe deletes local backups older than this each time it takes a new one.
		"kept_hours": cint(frappe.conf.keep_backups_for_hours) or 24,
		"restore_docker": "sudo /opt/kamra/install.sh restore",
		"restore_bench": f"apps/kamra/deploy/restore-bench.sh {site}",
	}


@frappe.whitelist()
@require_perm("Property", "configure")
def system_health(refresh: int = 0):
	"""Admin diagnostics: version vs GitHub + site component checks."""
	if cint(refresh):
		frappe.cache.delete_value(CACHE_KEY)

	latest = _fetch_github_latest()
	checks = [
		_version_check(latest),
		_frappe_check(),
		_apps_check(),
		_database_check(),
		_scheduler_check(),
		_disk_check(),
		_timezone_check(),
	]

	summary = {
		"passed": sum(1 for c in checks if c["status"] == "passed"),
		"attention": sum(1 for c in checks if c["status"] == "attention"),
		"failed": sum(1 for c in checks if c["status"] == "failed"),
		"info": sum(1 for c in checks if c["status"] == "info"),
	}
	overall = "passed"
	if summary["failed"]:
		overall = "failed"
	elif summary["attention"]:
		overall = "attention"

	return {
		"overall": overall,
		"summary": summary,
		"installed": {
			"kamra": KAMRA_VERSION,
			"frappe": getattr(frappe, "__version__", None),
			"site": frappe.local.site,
		},
		"latest": latest,
		"managed_updates": _managed_updates(),
		"upgrade": _upgrade_payload(),
		"checks": checks,
	}
