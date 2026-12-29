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
