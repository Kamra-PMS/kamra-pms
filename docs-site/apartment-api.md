---
outline: 2
---

# Apartment API reference

36 staff endpoints generated from the Apartment source. Explicit Property grants and endpoint-specific business permissions apply. No endpoint is available to Guest. Financial actions retain existing AR permissions; some actions additionally require human Finance or Hotel Admin.

See [Apartment](./apartment) for lifecycle, posting and dependency limits. The [scoped Postman collection](/apartment.postman_collection.json) uses placeholder credentials. Do not run mutation examples against live data.

## Apartment contracts and handover

> Staff only. Explicit Property permissions; inventory stays held until inspected handover. Schedules do not post invoices.

### `kamra.apartment.options`

**GET/POST** · permission: `Apartment Lease: read` · default roles: `Finance`, `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.apartment.list_leases`

**GET/POST** · permission: `Apartment Lease: read` · default roles: `Finance`, `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.apartment.get_lease`

**GET/POST** · permission: `Apartment Lease: read` · default roles: `Finance`, `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`

| Param | Required | Default |
| --- | --- | --- |
| `lease` | yes |  |

### `kamra.apartment.preview_schedule`

**GET/POST** · permission: `Apartment Lease: read` · default roles: `Finance`, `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `start_date` | yes |  |
| `end_date` | no | `None` |
| `billing_interval_months` | no | `1` |
| `monthly_rent` | no | `None` |
| `term_months` | no | `None` |

### `kamra.apartment.create_lease`

**POST** · permission: `Apartment Lease: write` · default roles: `Finance`, `System Manager`, `Hotel Admin`, `Front Desk`

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `room` | yes |  |
| `tenant_name` | yes |  |
| `start_date` | yes |  |
| `end_date` | yes |  |
| `billing_interval_months` | yes |  |
| `monthly_rent` | yes |  |
| `idempotency_key` | yes |  |

### `kamra.apartment.renew_lease`

**POST** · permission: `Apartment Lease: write` · default roles: `Finance`, `System Manager`, `Hotel Admin`, `Front Desk`

| Param | Required | Default |
| --- | --- | --- |
| `lease` | yes |  |
| `end_date` | yes |  |
| `reason` | yes |  |

### `kamra.apartment.move_lease`

**POST** · permission: `Apartment Lease: write` · default roles: `Finance`, `System Manager`, `Hotel Admin`, `Front Desk`

| Param | Required | Default |
| --- | --- | --- |
| `lease` | yes |  |
| `room` | yes |  |
| `move_date` | yes |  |
| `reason` | yes |  |

### `kamra.apartment.handover_unit`

**POST** · permission: `Apartment Lease: write` · default roles: `Finance`, `System Manager`, `Hotel Admin`, `Front Desk`

Release only one vacated unit, after its own work and physical inspection.

| Param | Required | Default |
| --- | --- | --- |
| `lease` | yes |  |
| `room_block` | yes |  |
| `ready_date` | yes |  |
| `reason` | yes |  |

### `kamra.apartment.close_lease`

**POST** · permission: `Apartment Lease: write` · default roles: `Finance`, `System Manager`, `Hotel Admin`, `Front Desk`

| Param | Required | Default |
| --- | --- | --- |
| `lease` | yes |  |
| `close_date` | yes |  |
| `reason` | yes |  |

### `kamra.apartment.handover_lease`

**POST** · permission: `Apartment Lease: write` · default roles: `Finance`, `System Manager`, `Hotel Admin`, `Front Desk`

| Param | Required | Default |
| --- | --- | --- |
| `lease` | yes |  |
| `ready_date` | yes |  |
| `reason` | yes |  |

### `kamra.apartment.release_lease`

**POST** · permission: `Apartment Lease: write` · default roles: `Finance`, `System Manager`, `Hotel Admin`, `Front Desk`

Compatibility action: request close; only handover returns the room to sale.

| Param | Required | Default |
| --- | --- | --- |
| `lease` | yes |  |
| `release_date` | yes |  |
| `reason` | yes |  |


## Apartment deposit evidence

> Append-only recorded facts. No bank transfer, Folio payment or GL posting.

### `kamra.apartment_deposit.deposit_position`

**GET/POST** · permission: `Apartment Lease: read` · default roles: `Finance`, `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`

Read manually evidenced deposit totals and immutable history; no money is moved.

| Param | Required | Default |
| --- | --- | --- |
| `lease` | yes |  |

### `kamra.apartment_deposit.record_deposit_event`

**POST** · permission: `Apartment Lease: write` · default roles: `Finance`, `System Manager`, `Hotel Admin`, `Front Desk`

Record one externally confirmed fact, with proof reference and reason.

Receipt confirms staff received money. RefundConfirmed confirms staff
already returned it outside this module. No action here sends money or
creates a financial posting. Retry the same key and exact payload safely;
a key reused for different facts is rejected.

| Param | Required | Default |
| --- | --- | --- |
| `lease` | yes |  |
| `event_type` | yes |  |
| `amount` | yes |  |
| `reference` | yes |  |
| `reason` | yes |  |
| `idempotency_key` | yes |  |
| `evidence` | no | `None` |


## Apartment meter readings

> Readings and unit deltas only; no tariff or automatic charge.

### `kamra.apartment_meters.list_readings`

**GET/POST** · permission: `Apartment Lease: read` · default roles: `Finance`, `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`

| Param | Required | Default |
| --- | --- | --- |
| `lease` | yes |  |

### `kamra.apartment_meters.record_reading`

**POST** · permission: `Apartment Lease: write` · default roles: `Finance`, `System Manager`, `Hotel Admin`, `Front Desk`

| Param | Required | Default |
| --- | --- | --- |
| `lease` | yes |  |
| `reading_date` | yes |  |
| `water` | yes |  |
| `electricity` | yes |  |
| `kind` | no | `'period'` |
| `reference` | no | `None` |
| `idempotency_key` | no | `None` |

### `kamra.apartment_meters.list_building_meters`

**GET/POST** · permission: `Apartment Lease: read` · default roles: `Finance`, `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `reading_date` | yes |  |

### `kamra.apartment_meters.record_building_readings`

**POST** · permission: `Apartment Lease: write` · default roles: `Finance`, `System Manager`, `Hotel Admin`, `Front Desk`

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `reading_date` | yes |  |
| `entries` | yes |  |


## Apartment work approval and inspection

> Operational approval never approves expenditure or marks it paid. Workers see assigned/requested objects only.

### `kamra.apartment_work_orders.list_orders`

**GET/POST** · permission: `Apartment Work Order: read` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Housekeeping`, `Housekeeping Supervisor`

| Param | Required | Default |
| --- | --- | --- |
| `lease` | yes |  |

### `kamra.apartment_work_orders.list_my_orders`

**GET/POST** · permission: `Apartment Work Order: read` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Housekeeping`, `Housekeeping Supervisor`

Worker queue: no Apartment Lease read permission or financial data.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.apartment_work_orders.upload_evidence`

**POST** · permission: `Apartment Work Order: write` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Housekeeping`, `Housekeeping Supervisor`

Store a sanitized private object, never a File or a public/private-file URL.

| Param | Required | Default |
| --- | --- | --- |
| `order` | yes |  |
| `data` | yes |  |
| `idempotency_key` | yes |  |

### `kamra.apartment_work_orders.evidence_image`

**GET/POST** · permission: `Apartment Work Order: read` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Housekeeping`, `Housekeeping Supervisor`

| Param | Required | Default |
| --- | --- | --- |
| `order` | yes |  |
| `evidence` | yes |  |

### `kamra.apartment_work_orders.create_order`

**POST** · permission: `Apartment Work Order: write` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Housekeeping`, `Housekeeping Supervisor`

| Param | Required | Default |
| --- | --- | --- |
| `lease` | yes |  |
| `kind` | yes |  |
| `title` | yes |  |
| `description` | yes |  |
| `priority` | no | `'normal'` |
| `idempotency_key` | no | `None` |
| `room` | no | `None` |

### `kamra.apartment_work_orders.approve_order`

**POST** · permission: `Apartment Work Order: write` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Housekeeping`, `Housekeeping Supervisor`

| Param | Required | Default |
| --- | --- | --- |
| `order` | yes |  |
| `decision` | yes |  |
| `reason` | yes |  |
| `expense_request_reference` | no | `''` |

### `kamra.apartment_work_orders.assign_order`

**POST** · permission: `Apartment Work Order: write` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Housekeeping`, `Housekeeping Supervisor`

| Param | Required | Default |
| --- | --- | --- |
| `order` | yes |  |
| `assignee` | yes |  |

### `kamra.apartment_work_orders.update_order`

**POST** · permission: `Apartment Work Order: write` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Housekeeping`, `Housekeeping Supervisor`

| Param | Required | Default |
| --- | --- | --- |
| `order` | yes |  |
| `status` | yes |  |
| `note` | yes |  |
| `evidence` | no | `''` |

### `kamra.apartment_work_orders.inspect_order`

**POST** · permission: `Apartment Work Order: write` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Housekeeping`, `Housekeeping Supervisor`

| Param | Required | Default |
| --- | --- | --- |
| `order` | yes |  |
| `decision` | yes |  |
| `note` | yes |  |


## Apartment bills and externally received money

> Requires an explicit existing payer-account binding; delegates to the existing Folio and City Ledger writers.

### `kamra.apartment_billing.billing_status`

**GET/POST** · permission: `Apartment Lease: read` · default roles: `Finance`, `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`

| Param | Required | Default |
| --- | --- | --- |
| `lease` | yes |  |

### `kamra.apartment_billing.financial_attention`

**GET/POST** · permission: `Apartment Lease: read` · default roles: `Finance`, `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`

Only posted lease-owned AR is counted, never the planned rent schedule.

Account locks are acquired in sorted order, as the existing AR transfer
writer does. An inconsistent/externally transferred bill fails the whole
financial summary closed instead of silently under-reporting debt.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.apartment_billing.bind_account`

**POST** · permission: `Apartment Lease: read` · default roles: `Finance`, `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`

| Param | Required | Default |
| --- | --- | --- |
| `lease` | yes |  |
| `account` | yes |  |
| `reason` | yes |  |
| `confirmed_payer` | no | `0` |

### `kamra.apartment_billing.post_rent_bill`

**POST** · permission: `Apartment Lease: read` · default roles: `Finance`, `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`

| Param | Required | Default |
| --- | --- | --- |
| `lease` | yes |  |
| `period_start` | yes |  |
| `gst_rate` | yes |  |
| `reason` | yes |  |
| `idempotency_key` | yes |  |

### `kamra.apartment_billing.post_charge`

**POST** · permission: `Apartment Lease: read` · default roles: `Finance`, `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`

| Param | Required | Default |
| --- | --- | --- |
| `lease` | yes |  |
| `description` | yes |  |
| `charge_type` | yes |  |
| `amount` | yes |  |
| `gst_rate` | yes |  |
| `reference` | yes |  |
| `reason` | yes |  |
| `idempotency_key` | yes |  |

### `kamra.apartment_billing.record_receipt`

**POST** · permission: `Apartment Lease: read` · default roles: `Finance`, `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`

| Param | Required | Default |
| --- | --- | --- |
| `lease` | yes |  |
| `amount` | yes |  |
| `mode` | yes |  |
| `reference` | yes |  |
| `received_on` | yes |  |
| `allocations` | yes |  |
| `idempotency_key` | yes |  |
| `pin` | no | `None` |


## Apartment migration checkpoint

> Dry-run and reconciliation precede supported facts; unsupported financial opening balances block the complete batch.

### `kamra.apartment_import.preview_import`

**POST** · permission: `Apartment Lease: read` · default roles: `Finance`, `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`

Validate a proposed batch without inserting or changing documents.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `rows` | yes |  |
| `reconciliation` | no | `None` |

### `kamra.apartment_import.apply_import`

**POST** · permission: `Apartment Lease: write` · default roles: `Finance`, `System Manager`, `Hotel Admin`, `Front Desk`

Finance/Hotel Admin explicitly approves a reconciled preview; all facts or none.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `rows` | yes |  |
| `preview_hash` | yes |  |
| `reconciliation` | no | `None` |


## Apartment tenant portal readiness

> Tenant access remains closed until verified identity and object authorization exist; no public access link is issued.

### `kamra.apartment_portal.capabilities`

**GET/POST** · permission: `Apartment Lease: read` · default roles: `Finance`, `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.apartment_portal.attention`

**GET/POST** · permission: `Apartment Lease: read` · default roles: `Finance`, `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`

Staff-only upcoming expiry/handover facts; never invent unpaid balances.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
