# Single sign-on

Staff can sign in to Kamra with an account they already have, such as
Google, Microsoft 365, Okta or Keycloak. This page is for
whoever runs the site: you need the **System Manager** role.

![The sign-in screen with Sign in with Google and Microsoft buttons](/img/single-sign-on/sign-in.png)

## How it works

- Each enabled **Social Login Key** gets a **Sign in with ...** button on
  the sign-in screen and on the housekeeping phone app.
- The provider proves who the person is. Kamra finds the account with the
  same email address.
- Roles and properties still come from **Settings → Staff & access**. The
  provider does not set them.

Kamra lets a person in only when all of these hold:

- They started the sign-in with a button on Kamra's own sign-in screen, in
  the same browser. A link made by someone else, or a sign-in that took more
  than ten minutes, is refused. This also means the provider buttons on
  Frappe's own `/login` page do not work.
- The provider says the email address is confirmed. A Microsoft key has no
  such claim, so Kamra checks that the person is in the tenant named in the
  key instead.
- A Kamra account with that email address already exists. Signing in never
  makes an account, whatever **Sign ups** says on the key.

## Before you start

1. Add each person on **Settings → Staff & access**, with the email address
   they have at the provider.
2. Serve your site over https. Most providers refuse an http address.
3. Only connect a provider that proves people own their email address, such
   as your company's own directory or Google. Accounts are matched by email
   alone, so a provider that lets people type any address would let a
   stranger in as one of your staff. Kamra refuses a sign-in when the
   provider does not say the address is confirmed (`email_verified` or
   `verified_email`). A provider that never says it, such as another Frappe
   site used as the provider, cannot be used.

## Connect a provider

1. In Frappe Desk, open **Social Login Key** and add one.
2. Choose the **Social Login Provider** and fill in the values below.
3. Paste the **Client ID** and **Client Secret** that the provider gave you.
4. Open **Configuration**. **Sign ups** is always saved as **Deny**: only
   people who already have an account can get in.
5. Tick **Enable Social Login** and save.
6. At the provider, register the redirect address: your site address
   followed by the **Redirect URL** in the key.
7. Open the sign-in screen and try the new button with one account before
   you tell your staff.

The **Provider Name** is the text on the button. You can choose it only for
**Custom**. Google and Microsoft buttons show their logo. Keycloak, Okta and others
show a key. For a **Custom** provider you can give your own picture's
address in **Icon**.

### Google

Choose **Google**. The addresses are filled in for you. Register this
redirect address at Google:

```
https://pms.yourhotel.com/api/method/frappe.integrations.oauth2_logins.login_via_google
```

With Google Workspace, make the app **Internal**, so only your company can
use it. Without Workspace, for example when staff use Gmail, choose
**External**. With **Sign ups** on **Deny**, only people you added as staff
get in.

### Microsoft 365 (Entra ID)

Choose **Custom**, not **Office 365**. The Office 365 choice signs in
through Microsoft's shared address for all companies, and you cannot change
it. Register a single-tenant app at Microsoft, then fill in:

| Field | Value |
| --- | --- |
| Provider Name | `Microsoft` |
| Base URL | `https://login.microsoftonline.com/YOUR-TENANT-ID` |
| Authorize URL | `https://login.microsoftonline.com/YOUR-TENANT-ID/oauth2/v2.0/authorize` |
| Access Token URL | `https://login.microsoftonline.com/YOUR-TENANT-ID/oauth2/v2.0/token` |
| API Endpoint | `https://graph.microsoft.com/oidc/userinfo` |
| Redirect URL | `/api/method/frappe.integrations.oauth2_logins.custom/microsoft` |
| Auth URL Data | `{"response_type": "code", "scope": "openid email profile"}` |

Replace `YOUR-TENANT-ID` with the **Directory (tenant) ID** from the app's
overview page at Microsoft. Kamra does not offer a Microsoft key whose
addresses say `common`, `organizations` or `consumers` instead: those let
people from any company, or with a personal account, sign in. Each sign-in
must also come from your tenant.

Each person needs an email address on their Microsoft account. IT accounts (System Manager) can't sign in with a Microsoft work account, because anyone who manages users in your Microsoft tenant can change an address there. They keep signing in with their password and two-step check.

### Keycloak

Choose **Keycloak** and set **Base URL** to
`https://your-keycloak/realms/YOUR-REALM`. Your Kamra server must be able to
reach that address. Register this redirect address:

```
https://pms.yourhotel.com/api/method/frappe.integrations.oauth2_logins.login_via_keycloak
```

In the realm, stop people choosing their own email address. Keycloak lets
users change it by default, and Kamra would then sign them in as whoever
owns the new address.

- Keep self-registration off.
- Under **Realm settings → User profile**, open **email**. At **Who can
  edit?**, untick **User** and save.

### Okta and other OpenID Connect providers

Choose **Custom**. Your provider publishes its addresses at
`https://your-provider/.well-known/openid-configuration`:

| Field | Value |
| --- | --- |
| Base URL | the `issuer` |
| Authorize URL | the `authorization_endpoint` |
| Access Token URL | the `token_endpoint` |
| API Endpoint | the `userinfo_endpoint` |
| Redirect URL | `/api/method/frappe.integrations.oauth2_logins.custom/NAME` |
| Auth URL Data | `{"response_type": "code", "scope": "openid email profile"}` |

`NAME` is the Provider Name in small letters, with `_` for spaces: **Head
Office** becomes `head_office`.

The client ID and secret are sent in the body of the token request. If the
provider asks how the app signs its requests, choose **client secret post**.

## Turn password sign-in off

Do this only after a provider sign-in works for you.

1. In Frappe Desk, open **System Settings** and the **Login** tab.
2. Tick **Disable Username/Password Login** and save.

What changes:

- The sign-in screens show only the provider buttons.
- **Forgot password?**, **Change password** and password links stop working,
  including links already sent.
- New staff added on **Staff & access** get no email asking them to set a
  password.
- It applies to every account on the site, including **Administrator** and
  unit owners. Give each of them a provider account first.
- API keys keep working, so connected apps are not affected.

**Login with Email Link** is a separate setting. Leave it off if the
provider should be the only way in.

If Email Link or LDAP is switched on, Kamra's sign-in screen shows **Other
ways to sign in**, which opens Frappe's `/login` page.

## Good to know

- Kamra does not ask for its own two-factor code after a provider sign-in,
  even where two-factor sign-in is turned on for the site. The provider's own
  checks apply instead, so turn on two-step verification at the provider.
  The sign-in screen says so under the provider buttons.
- Switching someone off at the provider stops new sign-ins through it. It
  does not end a session that is already open. Switch them off on
  **Settings → Staff & access** too: that signs them out and stops their
  Kamra password.

## When a sign-in fails

- **Server Error, 500: Uncaught Exception** after you come back from the
  provider: check the **Client Secret** first. Microsoft shows a **Secret
  ID** and a **Value** side by side, and only the **Value** works. The Value
  is shown once, so if you did not copy it, create a new secret.
- **No Kamra account matches this email address:** no staff member has the
  email the provider sent back. Add that email on **Settings → Staff &
  access**.
- **Your sign-in provider has not confirmed this email address:** the
  provider did not say the address is confirmed. Confirm it there, or use a
  provider that does.
- **This sign-in was not started in this browser:** the person came back from
  the provider in a different browser, took more than ten minutes, or used
  the button on Frappe's `/login` page. Start again from Kamra's sign-in
  screen.
- **A redirect error at the provider**, such as `redirect_uri_mismatch` at
  Google or `AADSTS50011` at Microsoft: the redirect address you registered
  must match your site address plus the **Redirect URL** exactly, including
  `https`.

## Locked out

If the provider is down or set up wrongly, turn password sign-in back on
from the server:

```bash
bench --site pms.yourhotel.com execute frappe.db.set_single_value --args "['System Settings', 'disable_user_pass_login', 0]"
```

On a Docker install, run the same command inside the backend container.
