# App catalog

`apps.json` is the source of the Marketplace's signed app catalog. An app is
added here only after its `app-submission` issue is approved (see
`docs-site/submit-an-app.md`). Each entry: `id`, `name`, `url` (https),
`icon` (https), `blurb`.

To publish, a maintainer signs it with Kamra's publisher key and uploads the
result to `https://kamrapms.com/kamra-apps.json`:

    KAMRA_CATALOG_KEY=<base64 Ed25519 private key> python3 kamra/scripts/sign_catalog.py > kamra-apps.json

Sites list the catalog only when that key's public half is in their trusted
publisher keys (`kamra.apps.set_trust(keys=[...])`).
