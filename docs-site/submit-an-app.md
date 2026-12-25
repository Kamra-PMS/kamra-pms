# Submit an app to the Marketplace

Built an app or integration that connects to Kamra? Hotels find listed apps
in **Marketplace → Connected apps**. This page says how to ask for a listing
and what a maintainer checks.

Your app connects the way every Kamra app does: hotels approve the scopes it
asks for and pair it with a one-time code. See
[Connected apps](/connected-apps#connect-an-app-in-one-step-for-app-authors)
for the manifest (`kamra-app.json`), pairing and signing.

A **plugin** is different: a Frappe app installed on the site, such as a
WhatsApp or SMS gateway. See [Write a messaging plugin](/write-a-messaging-plugin).
Submit it the same way, and choose *Plugin (Frappe app)* on the form.

## Before you submit

1. Publish `kamra-app.json` at your app's https address.
2. Ask for the fewest scopes your app needs, and be ready to say why it
   needs each one.
3. Pair it with a Kamra site: your own, or a dev setup from the
   [Quickstart](https://github.com/Kamra-PMS/kamra-pms/blob/develop/README.md#quickstart-development).
   Tick *Allow unsigned apps* there to connect it before it is listed.
4. Check that disconnecting it in Kamra stops it at once.

## Submit it

Do one of these:

- Open an [App submission](https://github.com/Kamra-PMS/kamra-pms/issues/new?template=app_submission.yml)
  issue. It asks for the app's address, what it does for a hotel, each
  scope and why, what hotel and guest data you keep and where, a support
  contact, and pricing.
- Or open a pull request that adds your app to
  [`marketplace/apps.json`](https://github.com/Kamra-PMS/kamra-pms/blob/develop/marketplace/apps.json)
  with `id`, `name`, `by`, `url`, `icon` and `blurb`. Answer the same
  questions in the pull request description.

## What a maintainer checks

| Check | We look for |
| --- | --- |
| Manifest | Reachable over https; `id`, `name`, `url`, `icon` and `redirect_uri` stay on your app's host |
| Scopes | Each one is used and explained; nothing asked "for later" |
| Data | Where hotel and guest data is stored, for how long, and how a hotel deletes it |
| Pairing | Pairs once, and stops working the moment the hotel disconnects |
| Support | A real contact hotels can reach |
| Listing | The name and blurb say plainly what the app does, with no claims we can't check |

A maintainer reviews the submission and replies on the issue or pull
request, with an approval or with what to change.

## When it is approved

The maintainer merges your entry into `marketplace/apps.json`. Kamra sites
get it with the next release, where it shows as unverified until the signed
catalog lists it. When the signed catalog is published, sites that trust
Kamra's publisher key show it as verified.

If your app changes the scopes it asks for, submit it again. Hotels approve
the new scopes when they reconnect.

## Good to know

- Listing is free. If hotels pay you, they pay you directly.
- We can remove a listing if the app stops working, changes what it does
  with data, or no longer answers support requests.
- Your own self-hosted app doesn't need a listing: a hotel's IT can connect
  it by its address with *Allow unsigned apps*.
