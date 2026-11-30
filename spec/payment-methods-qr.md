# Specification: Payment Methods & QR Payments (Bank Transfer, PromptPay, K SHOP QR)

## 1. Overview

Add local payment method configuration to `/settings/payments` (`PaymentsSection` in `frontend/src/screens/settings/cards.tsx`) and integrate QR payment display into folio payment collection (`frontend/src/screens/FolioView.tsx`) and printable bills.

Currently, when a property's country pack has no online payment-link gateway (`loc.integrations.payment_gateways` is empty, e.g., Thailand), `/settings/payments` only displays a static notice. This feature enables properties to configure:

1. **Bank Transfer** — bank account details for manual transfer.
2. **PromptPay QR (Dynamic Amount)** — PromptPay ID (10-digit mobile number or 13-digit National ID / Tax ID). When collecting a transfer payment on a folio, the system generates a standard Thai QR Payment (EMVCo) payload embedding the remaining balance (or custom amount) so the customer scans and sees the exact amount automatically.
3. **K SHOP QR (Merchant QR)** — upload a K SHOP QR image in hotel settings; the system decodes the QR payload text and stores it so it can re-render a crisp, resizable SVG QR on the payment collection screen and bill (with optional fallback to the uploaded image if decoding fails).

---

## 2. Data Model

### New DocType: `Property Payment Settings`

- **Module:** `Kamra`
- **Autoname:** `format:PAY-{property}`
- **Permissions:** `System Manager`, `Hotel Admin` (read/write/create/delete); `Front Desk`, `Cashier` (read)

#### Fields

| Fieldname | Fieldtype | Label | Notes |
| --- | --- | --- | --- |
| `property` | Link (`Property`) | Property | `reqd: 1`, `unique: 1` |
| **Section: Bank Transfer** | | | |
| `bank_transfer_enabled` | Check | Enable Bank Transfer | Default `0` |
| `bank_name` | Data | Bank Name | e.g. `Kasikornbank (KBANK)` |
| `bank_account_name` | Data | Account Name | e.g. `KV Mansion Co., Ltd.` |
| `bank_account_number` | Data | Account Number | e.g. `123-4-56789-0` |
| `bank_branch` | Data | Branch | Optional |
| **Section: PromptPay** | | | |
| `promptpay_enabled` | Check | Enable PromptPay QR | Default `0` |
| `promptpay_id` | Data | PromptPay ID | 10-digit mobile (`08xxxxxxxx`) or 13-digit National ID / Tax ID. Stored normalized (digits only). |
| `promptpay_account_name` | Data | PromptPay Account Name | Optional display label shown under QR |
| **Section: K SHOP QR** | | | |
| `kshop_enabled` | Check | Enable K SHOP QR | Default `0` |
| `kshop_label` | Data | Display Label | Default `K SHOP QR` |
| `kshop_qr_payload` | Small Text | Decoded QR Payload | Raw EMVCo / QR string decoded from uploaded image (preferred source for rendering) |
| `kshop_qr_image` | Attach Image | K SHOP QR Image | Original uploaded image (fallback if payload is empty, or reference) |

#### Validation Rules (`property_payment_settings.py`)

- **PromptPay ID:** Strip spaces and hyphens. When `promptpay_enabled` is checked, `promptpay_id` must be required and match either:
  - 10 digits starting with `0` (Thai mobile number), OR
  - 13 digits (Thai National ID / Tax ID), OR
  - 15 digits (e-Wallet ID).
- **Bank Transfer:** When `bank_transfer_enabled` is checked, require `bank_name`, `bank_account_name`, and `bank_account_number`.
- **K SHOP QR:** When `kshop_enabled` is checked, require at least one of `kshop_qr_payload` or `kshop_qr_image`.

---

## 3. PromptPay EMVCo QR Payload Specification

Generate a standard Thai QR Payment (EMVCo Merchant-Presented Mode) payload string with dynamic amount:

- `00` (Payload Format Indicator): `01`
- `01` (Point of Initiation Method): `12` (dynamic, when `amount > 0`) or `11` (static, when no amount)
- `29` (Merchant Account Information — PromptPay):
  - `00` (AID): `A000000677010111`
  - `01` (Mobile number): format `0066` + 9 digits without leading `0` (total 13 chars), OR
  - `02` (National ID / Tax ID): 13 digits, OR
  - `03` (e-Wallet ID): 15 digits
- `53` (Transaction Currency): `764` (THB)
- `54` (Transaction Amount): formatted to 2 decimal places (`f"{amount:.2f}"`), included only when `amount > 0`
- `58` (Country Code): `TH`
- `63` (CRC): 4-character uppercase hex **CRC-16/CCITT-FALSE** (`poly=0x1021`, `init=0xFFFF`) computed over the entire payload string including `6304`.

---

## 4. K SHOP QR Decoding & Re-rendering

### Upload & Decode Flow

1. Admin uploads a K SHOP QR image in `/settings/payments`.
2. **Decode payload:**
   - **Client-side (primary):** Decode the uploaded image in the browser using `jsqr` (on an offscreen `<canvas>`) before saving.
   - **Server-side (optional fallback):** If client decode fails or API is called directly, decode via Python (`pyzbar` / `cv2` if installed) or keep `kshop_qr_image` as fallback.
3. Store the decoded string in `kshop_qr_payload` and optionally keep `kshop_qr_image`.
4. Show a live preview in settings rendered from `kshop_qr_payload` (SVG QR) with a badge indicating `Decoded payload (crisp vector QR)` vs `Image fallback`.
5. Allow manual paste/edit of `kshop_qr_payload` in an expandable "Advanced: QR payload text" field if needed.

### Rendering

- When `kshop_qr_payload` is present: render a crisp, resizable SVG QR code using a lightweight QR renderer (e.g. `qrcode` / `qrcode.react`) with error correction level `M` and quiet zone.
- When `kshop_qr_payload` is empty and `kshop_qr_image` is present: render `<img src={kshop_qr_image} />` with `object-contain`.

---

## 5. Backend APIs

### Module: `kamra/payment_methods.py`

1. `get_property_payment_settings(property: str) -> dict`
   - Whitelisted (`@frappe.whitelist()`).
   - Returns the `Property Payment Settings` record for `property` (or default empty structure if not yet created).
   - Accessible to Front Desk / Cashier / Hotel Admin.

2. `save_property_payment_settings(property: str, data: dict) -> dict`
   - Whitelisted (`@frappe.whitelist()`).
   - Requires `Hotel Admin` or `System Manager` permission.
   - Upserts `Property Payment Settings` (`PAY-{property}`), validates fields, and returns saved doc.

3. `generate_promptpay_qr(property: str, amount: float | None = None, folio: str | None = None) -> dict`
   - Whitelisted (`@frappe.whitelist()`).
   - Resolves `amount`: uses explicit `amount` if provided, otherwise `folio.balance` if `folio` is provided.
   - Builds EMVCo PromptPay payload string from `promptpay_id` and `amount`.
   - Returns:
     ```json
     {
       "payload": "00020101021229370016A000000677010111...",
       "amount": 1500.0,
       "currency": "THB",
       "promptpay_id_masked": "08x-xxx-1234",
       "account_name": "KV Mansion Co., Ltd."
     }
     ```

---

## 6. Frontend UI / UX

### 6.1 Settings Page (`/settings/payments`)

File: `frontend/src/screens/settings/cards.tsx` (`PaymentsSection`)

- Do **not** short-circuit and hide the page when `loc.integrations.payment_gateways` is empty.
- Render sections vertically (`space-y-4`):
  1. **Bank Transfer Card**
     - Toggle: Enable Bank Transfer
     - Inputs: Bank Name, Account Name, Account Number, Branch
     - Save button
  2. **PromptPay QR Card**
     - Toggle: Enable PromptPay QR
     - Inputs: PromptPay ID (mobile number or 13-digit National/Tax ID), Account Name (optional)
     - Live sample QR preview (static or test amount)
     - Save button
  3. **K SHOP QR Card**
     - Toggle: Enable K SHOP QR
     - Input: Display Label (default `K SHOP QR`)
     - File upload dropzone / button for K SHOP QR image (PNG/JPG/WebP)
     - Auto-decode QR payload on file select and display decoded status + crisp SVG QR preview
     - Optional collapsible textarea for raw `kshop_qr_payload`
     - Button to clear/replace QR
     - Save button
  4. **Online Payment Gateway Card** (existing)
     - Shown when `loc.integrations.payment_gateways.length > 0`; otherwise show compact info note below local payment methods.

### 6.2 Folio Payment Collection (`frontend/src/screens/FolioView.tsx`)

In the "Record a payment" card (around lines 1898–1995):

- When `payment.mode === "Bank Transfer"` (and at least one of Bank Transfer / PromptPay / K SHOP QR is enabled for the property):
  - Show a **"Show QR / Transfer Details"** button (or inline collapsible panel) next to the payment form.
  - Default `payment.amount` to `folio.balance` (if positive and input is empty) when opening the QR modal/panel.
- **Transfer & QR Modal / Panel** (tabs for enabled methods):
  - **Tab 1: PromptPay QR** (if `promptpay_enabled`)
    - Editable amount field (defaults to `payment.amount || folio.balance`). Changing amount immediately updates the QR code.
    - Crisp SVG QR generated from PromptPay payload with embedded amount.
    - Displays formatted amount (`฿1,500.00`), account name, and masked PromptPay ID.
    - Hint text: "Customer scans to pay — amount is filled automatically."
    - Button: "Full-screen QR" (for turning screen/tablet toward guest) and "Print QR".
  - **Tab 2: K SHOP QR** (if `kshop_enabled`)
    - Renders crisp SVG QR from `kshop_qr_payload` (or fallback image `kshop_qr_image`).
    - Displays `kshop_label` and target amount (`folio.balance` or entered amount) for reference.
    - Button: "Full-screen QR".
  - **Tab 3: Bank Transfer** (if `bank_transfer_enabled`)
    - Displays Bank Name, Account Name, Account Number, Branch.
    - One-click **Copy Account Number** button.
- After guest transfers and staff verifies slip, staff clicks the existing **Record payment** button in `FolioView.tsx` (optionally entering slip reference number).

### 6.3 Printable Bill / Folio (Optional Enhancement)

- On printed folio/invoice, if `promptpay_enabled` and `folio.balance > 0`, optionally render the PromptPay QR (with balance) or K SHOP QR in the payment footer alongside Bank Transfer details.

---

## 7. Dependencies

- Frontend (`frontend/package.json`):
  - `qrcode` (or `qrcode.react`) — SVG/Canvas QR generation from payload string
  - `jsqr` — client-side QR decoding from uploaded K SHOP image

---

## 8. Localization (i18n)

Add Thai (`frontend/src/i18n/locales/th.json`) and English keys for:
- Bank Transfer settings (`โอนเงินผ่านธนาคาร`, `ชื่อธนาคาร`, `ชื่อบัญชี`, `เลขที่บัญชี`, `สาขา`)
- PromptPay settings (`พร้อมเพย์ (PromptPay)`, `เลขพร้อมเพย์ (เบอร์มือถือหรือเลขบัตรประชาชน/นิติบุคคล)`, `สแกนจ่ายพร้อมยอดเงินอัตโนมัติ`)
- K SHOP QR settings (`K SHOP QR`, `อัปโหลดรูป QR ของ K SHOP`, `ถอดรหัส QR สำเร็จ (แสดงผลแบบคมชัด)`, `แสดง QR รับเงิน`)

---

## 9. Acceptance Criteria & Test Plan

1. **Settings UI (`/settings/payments`):**
   - Property in Thailand (no online payment gateway) can configure Bank Transfer, PromptPay ID, and K SHOP QR.
   - Invalid PromptPay ID (e.g., 8 digits) is rejected with a clear validation error.
   - Uploading a valid K SHOP QR image decodes `kshop_qr_payload` and renders a crisp SVG preview.
   - Uploading an unreadable image falls back to saving `kshop_qr_image` with a warning.
2. **PromptPay Payload Unit Tests (`kamra/tests/test_payment_methods.py`):**
   - Mobile number `0812345678` + amount `1500.00` produces valid EMVCo payload with `0066812345678`, `5303764`, `54071500.00`, and valid CRC16-CCITT checksum.
   - 13-digit Tax/National ID produces tag `02` under tag `29` with valid CRC16.
   - Zero/empty amount produces static QR (`010211`) without tag `54`.
3. **Folio Payment Flow:**
   - Opening a folio with balance > 0 and selecting `Bank Transfer` shows PromptPay QR with the exact balance embedded.
   - Editing the payment amount updates the PromptPay QR immediately.
   - Switching to K SHOP QR tab displays the re-rendered SVG QR from `kshop_qr_payload`.
   - Recording the payment posts a `Bank Transfer` entry to the folio as before.
