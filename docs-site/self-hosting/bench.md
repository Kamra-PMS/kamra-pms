# Install with bench (bare metal)

For teams who prefer a classic Frappe bench over Docker.

## Prerequisites

- Python **3.14** (Frappe v16 requirement) · Node **≥ 20** + yarn
- MariaDB **10.6+ / 11.x** (utf8mb4) · Redis or Valkey (RESP-compatible)
- On MariaDB 11.6.2 or later, set `innodb_snapshot_isolation = OFF` under `[mysqld]`: it is on by default there, and two bookings at the same moment then fail with error 1020
- wkhtmltopdf (invoice PDFs) · nginx + supervisor for production

## Install

```bash
pip install frappe-bench
bench init --frappe-branch v16.55.0 frappe-bench && cd frappe-bench
bench get-app payments --branch version-16
bench get-app kamra https://github.com/Kamra-PMS/kamra-pms --branch main
bench new-site pms.yourhotel.com --admin-password <strong-password>
bench --site pms.yourhotel.com install-app kamra
sudo bench setup production $(whoami)   # nginx + supervisor + SSL
```

Kamra ships its built front-end, so the product UI is live at `/kamra`
immediately - no Node server in production. Sign in as `Administrator` or
`admin@example.com` with the `--admin-password` you just set.

Continue with the
[production checklist](/self-hosting/#after-install-production-checklist).

## Updating an existing bench

Kamra needs **Frappe v16.55.0 or later** (the CVE-2026-137550 security fix
and the sign-in hook single sign-on uses). Check `bench version` and move Frappe to v16.55.0 or
later **before** you update Kamra. `deploy/update-bench.sh` stops with a
clear message if Frappe is older. Always take a backup first:
`bench --site <site> backup --with-files`.

## Optional: ERPNext and Frappe HR

To add company books (and payroll) on this bench, install ERPNext and
Frappe HR on the **same site** - do not put them in Kamra’s default
image unless every property needs them. Commands and roles:
[ERPNext and Frappe HR with Kamra](/self-hosting/erpnext-hr).
