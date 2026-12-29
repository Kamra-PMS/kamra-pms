# Self-host install troubleshooting

## `unauthorized` when pulling `ghcr.io/kamra-pms/kamra`

**Symptom**

```text
Head "https://ghcr.io/v2/kamra-pms/kamra/manifests/latest": unauthorized
```

**Cause**

The image is public. This usually means an old login is stored on the
server and has expired, or an old installer asked for a tag that is gone.

**Fix**

```bash
docker logout ghcr.io
curl -fsSL https://raw.githubusercontent.com/Kamra-PMS/kamra-pms/main/deploy/install.sh | bash
```

If the download is still refused, the installer builds the image on the
server instead: 20–45 minutes, about 8 GB RAM (it adds swap when short).

Then open `http://<server-ip>:8080/kamra` → `/kamra/setup`.

**Alternatives (no GHCR)**

- **Bench:** see [docs/self-hosting.md](../docs/self-hosting.md)
- **Managed:** [Frappe Cloud Marketplace](https://cloud.frappe.io/marketplace/apps/kamra)

---

## Upgrading cache/queue from Redis 8.x to Valkey

Docker defaults now use `valkey/valkey:8-alpine` for `redis-cache` /
`redis-queue` (service names and `redis://` bench URLs are unchanged).

**Greenfield installs:** no action.

**Existing installs that already ran `redis:7.4+` / `redis:8.x`:** Valkey
cannot load Redis CE 7.4+ RDB files. Before recreating those containers:

1. Stop workers / take a short maintenance window
   (`docker compose -p kamra stop` or equivalent).
2. Accept that the job queue will rebuild empty — drain or discard
   `redis-queue-data` (`docker volume rm …_redis-queue-data` after
   compose down, or remove `/data/dump.rdb` in that volume).
3. Pull/start with the new compose (or re-run `install.sh update`), which
   rewrites the upstream redis override to Valkey.

`redis-cache` is ephemeral and needs no migration. App data lives in
MariaDB, not in the cache/queue volumes.
