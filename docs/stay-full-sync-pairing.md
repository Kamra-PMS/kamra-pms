# Travigo Stay Full Sync pairing (PMS)

System Manager approves Stay guided pairing. Stay never pastes API keys.

## Site config

```json
{
  "stay_connector_enabled": 1,
  "stay_pairing_complete_url": "https://api-dev.travigo.tech/v1/public/stay/pms-pairing/complete",
  "host_name": "https://travigo-pms-dev.travigo.tech"
}
```

Optional capability gates remain separate (`stay_connector_bookings_enabled`, etc.).

## Operator flow

1. Stay Platform Admin starts pairing → QR / deep link to
   `/marketplace/stay-requests?code=STAY-….&secret=…&caps=…&currency=THB&stay_property=…`
2. PMS System Manager opens the link, reviews plain-language capabilities, picks
   properties (currency must match), then **อนุมัติและเชื่อมต่อ**.
3. PMS creates a Kamra Service Account with mapped scopes and posts credentials to
   Stay’s public complete callback.
4. Stay seals credentials with booking still inactive until explicit Go live.

## API

| Method | Endpoint |
| --- | --- |
| GET/POST | `kamra.stay_pairing.request_context` |
| POST | `kamra.stay_pairing.approve` |
| POST | `kamra.stay_pairing.reject` |
| GET/POST | `kamra.stay_pairing.list_connections` |
| POST | `kamra.stay_pairing.revoke` |

All require System Manager / Administrator (`require_it_admin`).

## Capability → scope

| Stay capability | PMS scope |
| --- | --- |
| catalog | `stay.catalog` |
| bookings | `stay.bookings` |
| receipts | `stay.receipts` |
| addons | `stay.experiences` |
| charges | `stay.charges` |
| prepaid | `stay.prepaid` |
| vouchers | `stay.vouchers` |

## Validation

```bash
python -B -m kamra.tests.test_stay_pairing
```
