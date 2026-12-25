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
- Roles and properties come from **Settings → Staff & access**, unless you
  let the provider's groups decide them. See
  [Let groups decide roles and properties](#let-groups-decide-roles-and-properties).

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

## Let groups decide roles and properties

If your company directory already says who works where, Kamra can follow it.
You list which group gives which role at which property. At every sign-in with
that provider, the person's Kamra roles and properties are **replaced** by what
their groups give.

1. Make the provider send the groups (see below).
2. Open the **Social Login Key** and tick **Groups decide roles and
   properties**.
3. In **Groups are sent as**, write the name of the claim that carries them.
   It is usually `groups`.
4. Fill in **Group access**, one row per group, role and property:

| Group | Role | Property | All properties |
| --- | --- | --- | --- |
| `FD-Bali` | Front Desk | Hotel Bali | |
| `Finance-HQ` | Finance | | ✓ |

5. Save, and try it with one account before you tell your staff.

What to know first:

- **No match, no access.** A person in none of the listed groups is refused, and
  so is everyone if the provider sends no groups. Nothing on their account
  changes.
- **The account must exist.** Signing in still never makes an account. Add each
  person on **Settings → Staff & access** first.
- **The table wins.** A change you make on **Staff & access** to one of these
  people lasts until their next sign-in with this provider. A Role Profile is
  taken off, because it would bring the old roles back.
- **Roles are not per property.** Someone who gets Front Desk at Hotel Bali
  and Finance at Hotel Lombok holds both roles at both hotels.
- **Group names must match exactly**, capitals included.
- **Some roles are never given by a group:** IT administrator, unit owner and
  the POS and phone system integrations. Accounts with the IT administrator or
  an integration role, and logins that are only unit owners, sign in as if the
  tick were off.
- **Changes arrive at the next sign-in.** Taking someone out of a group does not
  end a session that is already open, and does not stop their Kamra password.
  Turn password sign-in off, and switch leavers off on **Staff & access**.
- With `kamra_strict_property_scope` on, **All properties** gives none, as it
  does on **Staff & access**. List each property there.

Only use groups that your own administrators manage. If people can join a group
or edit the value themselves, they choose their own role.

### Groups from Keycloak

In your client, open **Client scopes**, then the client's own dedicated scope.
Choose **Add mapper → By configuration → Group Membership**. Set **Token Claim
Name** to `groups`, turn **Full group path** off, and keep **Add to userinfo**
on. With the full path on, each name starts with a slash, such as `/FD-Bali`.

### Groups from Okta and others

Set the provider to send a `groups` claim from its `userinfo` address. If it
needs a scope for that, add it to **Auth URL Data**, for example
`"scope": "openid email profile groups"`.

### Groups from Microsoft

App roles are the easiest, because they have names you can read. In your app at
Microsoft, make an **App role** for each kind of access, and assign your groups
or people to it under **Enterprise applications**. In Kamra, write `roles` in
**Groups are sent as**, and the app role's **Value** as the group. A new or
removed role can take a few minutes to reach the next sign-in.

To use groups themselves, add a **groups claim** under **Token configuration**
for the **ID** token. Microsoft then sends each group's **Object ID**, not its
name, so write that ID as the group. For a person in more than 200 groups
Microsoft leaves the list out, and Kamra refuses the sign-in.

### Google

Google does not send groups when a person signs in, so this can't be used with
Google.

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
- **None of your groups give access to Kamra:** the provider sent the person's
  groups, but none is in **Group access** on the key. Check the spelling,
  capitals and, for Keycloak, a slash at the start.
- **Your sign-in provider did not send any groups for you:** the claim in
  **Groups are sent as** was not in the provider's answer. Check its name, and
  that the provider is set to send it. Keycloak and Microsoft also leave it out
  for a person who is in no group, or has no app role, at all.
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
