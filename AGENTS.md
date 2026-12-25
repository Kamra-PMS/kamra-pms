# AGENTS.md

Instructions for AI coding agents (Claude Code, Codex, Cursor, Copilot and others) working on Kamra PMS, an open-source hotel PMS built as a Frappe app with a React front end. Humans: see [CONTRIBUTING.md](CONTRIBUTING.md).

## The rule everything follows: one write path

The desk UI, REST, the MCP server and the in-app assistant all call the same `@frappe.whitelist` function. Prices, tax, availability and cancellation fees are computed in code (`kamra/pricing.py`, folio, night audit). A model never invents a rate. If a role is missing or a number is outside guardrails, the function refuses.

Do not add a second writer: no raw SQL updates that skip the API, no client-trusted amount on a public endpoint, no MCP tool that computes its own price.

## Repo map

| Path | What |
| --- | --- |
| `kamra/api.py` | Core desk: quote, book, check-in/out, folios, housekeeping, tickets |
| `kamra/pos.py`, `laundry.py`, `banquet.py`, `banquet_ops.py` | Restaurant POS, laundry, banquets |
| `kamra/cashier.py`, `ledger.py`, `folio.py`, `pricing.py` | Money |
| `kamra/mcp_tools.py`, `mcp_http.py`, `mcp_oauth.py` | MCP tool registry and the `/mcp` endpoint |
| `kamra/assistant.py` | In-app assistant (bring your own OpenAI-compatible key) |
| `kamra/public_api.py` | Guest endpoints (`allow_guest`): booking page, online check-in, enquiries |
| `kamra/authz.py` | `@require_perm`, `act_as`, cashier PIN |
| `kamra/localization/` | Country packs: tax, invoice wording, locale |
| `frontend/src/` | React SPA, served at `/kamra` |
| `docs-site/` | VitePress docs published at https://kamrapms.com/docs/ |

## Adding a staff action

1. Whitelist a function in the right module. Put `@require_perm("<DocType>", "<permission>")` below `@frappe.whitelist()`. `require_roles` is legacy: `test_rbac` fails any new use, because a hotel cannot change a fixed role list in Settings.
2. Money and rooms go through existing helpers (`get_quote`, `post_stay_charge`, the folio ledger, the overlap guard). Never trust a price from the browser.
3. The frontend calls that function (`frontend/src/lib/api.ts`). Don't fetch doctypes directly in a way that skips Kamra's role checks.
4. If an agent should be able to do it, add a `ToolSpec` in `kamra/mcp_tools.py`: set `group`, mark writes `mutating=True`, and inject `property` from the grant instead of asking the model.
5. Regenerate the docs: `cd docs-site && python3 gen_api.py && python3 gen_mcp_tools.py`.

Public (`allow_guest`) endpoints must be rate-limited.

## Check your work

- Python touching pricing, folios, availability or roles: run the eval harness in `bench --site <site> console`:
  `from kamra.scripts.eval_harness import execute; execute()`
- Frontend: `cd frontend && npm run build` must pass (typecheck and build). Send source only: do not commit `kamra/public/frontend`. The release rebuilds it, and CI refuses a pull request that changes it.
- Backend fix: add a check to `kamra/scripts/eval_harness.py` that fails without the fix (see CONTRIBUTING.md), and add a new test module to the list in `.github/workflows/ci.yml`.
- To run code as another user, use `kamra.authz.act_as(user)`, not a bare `frappe.set_user()`.
- CI runs Semgrep rules on every PR. Fix findings rather than adding `nosemgrep`, unless the reason is written on the same line.

## Pull requests

- Target `develop`. Branches: `feat/<slug>`, `fix/<slug>`, `docs/<slug>`.
- [Conventional Commits](https://www.conventionalcommits.org/). Versioning is patch-first.
- New country: one file under `kamra/localization/`. Don't hardcode `₹` or a GST rate in the UI; use `property_locale`.

## Operations rule: no backup, no update

Any update of a live site (Docker `deploy/install.sh update`, `git pull` + `bench migrate`, an image pin) takes a full backup first: `bench --site <site> backup --with-files`. If the backup fails, stop.

## Do not

- Commit secrets, or screenshots showing API keys.
- Force-push `main` or `develop`.
- Treat Frappe Desk as the product UI; staff use `/kamra`.

## Links

- Docs: https://kamrapms.com/docs/ · How it works: https://kamrapms.com/docs/how-it-works
- MCP setup: https://kamrapms.com/mcp/ · For AI agents using Kamra (not coding on it): https://kamrapms.com/agents.md
- Live demo: https://demo.kamrapms.com/
