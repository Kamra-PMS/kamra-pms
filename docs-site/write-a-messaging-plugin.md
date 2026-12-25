# Write a messaging plugin

Kamra sends guest messages through a **messaging provider**. WhatsApp over
Meta's Cloud API is built in. Another gateway (a WhatsApp provider, and later
SMS or email) is a separate Frappe app installed on the site. It registers a
provider through a hook, and changes nothing in Kamra itself.

## The contract

Subclass `kamra.messaging.MessagingProvider` and implement `send`:

```python
# acme_kamra/messaging.py
from kamra.messaging import MessagingProvider


class AcmeWhatsApp(MessagingProvider):
    kind = "whatsapp"          # "whatsapp", "sms" or "email"
    key = "acme"               # unique, lower case
    label = "Acme WhatsApp"

    def send(self, conn, payload):
        # conn: the property's Channel Provider Connection
        # payload: a WhatsApp Cloud API message body ({"to": ..., "type": "text", ...})
        # return (True, "<provider message id>") or (False, "<error>")
        ...
```

Register it in your app's `hooks.py`:

```python
kamra_messaging_providers = {"acme": "acme_kamra.messaging.AcmeWhatsApp"}
```

## Rules

- `send` never raises. A booking or check-in must not fail because a gateway
  is down. Return `(False, "reason")` instead.
- Read keys and tokens from Password fields (`conn.get_password(...)`). Never
  put them in code, logs or the return value.
- Kamra logs every message itself. Don't store guest numbers or message text
  anywhere else.
- Only send what you're given. Kamra decides who gets a message and when,
  including marketing consent.

Choosing a provider per property comes next. Until then, Kamra sends through
the built-in Meta provider.

## Get it listed

Publish the app's source with an OSI licence. Then open an
[App submission](https://github.com/Kamra-PMS/kamra-pms/issues/new?template=app_submission.yml)
and choose **Plugin (Frappe app)**. See [Submit an app](/submit-an-app).
