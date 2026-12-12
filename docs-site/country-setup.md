# Country setup & Saudi e-invoicing (ZATCA)

Kamra is one product for every country. The **country** you pick when you
create the property selects its *localization pack*, and the pack decides:

| | What it sets |
| --- | --- |
| Money | currency, number format, tax name (GST, VAT, SST, PB1…) and the tax-ID label on invoices |
| Front desk | the **ID documents** the desk and guest self check-in accept, the **ways to pay** offered at the counter, POS and till |
| Levies | the name of the per-night room levy (e.g. *Municipality fee*) |
| Guests | the default nationality, the data-protection authority named in the privacy notice, the languages that notice is offered in (India: Hindi, Kannada, Tamil, Telugu, Malayalam, Marathi, Bengali), and whether a child's ID is kept (by default only for foreign nationals; Saudi Arabia: always, for Shomoos) |
| Invoices | the invoice title and, where the law requires it, e-invoicing (Saudi Arabia: ZATCA) |

Packs today: **Brazil, China (payment methods only), Germany, India, Indonesia, Malaysia, Nicaragua,
Philippines, Saudi Arabia, Singapore, Thailand and the United Arab Emirates**. Any
other country runs on a simple flat-tax pack with the currency you enter.
Germany charges 7% MwSt on short-term lodging and 19% on food, drink and
other guest services. Invoices use MwSt wording and the USt-IdNr. The pack
does not file DATEV and does not cover the small-business exemption
(Kleinunternehmer).

China adds **Alipay** and **WeChat Pay** as payment methods for folios,
deposits and the POS; the till counts them apart from drawer cash. Record
the payment after the guest has paid on your own merchant QR or terminal:
Kamra does not collect it, and there are no online payment links for China
yet. Tax stays the flat rate from your property settings, and no fapiao is
issued.

## Choosing the country

- **New property**: the setup wizard (`/kamra/setup`) asks for the country
  first and fills in the currency and time zone. It pre-selects the country
  from your computer's clock; check it before you continue.
- **Existing property**: *Settings → Property → Country* and *Currency*.
  Changing the country changes tax labels, ID types and payment methods
  immediately; bills already issued are not rewritten.

| Country | ID types | Payment methods |
| --- | --- | --- |
| India | Aadhaar, Passport, Driving License, Voter ID, PAN | Cash, Card, UPI, Bank Transfer |
| Saudi Arabia | National ID, Iqama, Passport, GCC ID | Cash, Card (incl. mada), Bank Transfer |
| UAE | Emirates ID, Passport, GCC ID, Driving License | Cash, Card, Bank Transfer |
| Indonesia | KTP, Passport, KITAS, Driving License | Cash, Card, QRIS, Bank Transfer |
| Thailand | Thai ID Card, Passport, Driving License | Cash, Card, Bank Transfer |
| Singapore | NRIC, FIN, Passport | Cash, Card (incl. NETS), Bank Transfer (incl. PayNow) |
| Malaysia | MyKad, Passport, Driving License | Cash, Card, Bank Transfer |
| Philippines | PhilSys National ID, Passport, Driver's License, UMID, SSS, PRC, PhilHealth, Postal ID, Senior Citizen ID, PWD ID, ACR I-Card | Cash, Card (incl. GCash and Maya), Bank Transfer |
| China | Passport, National ID, Driving License | Cash, Card, Alipay, WeChat Pay, Bank Transfer |
| Brazil | CPF, RG, Passport, Driving License (CNH) | Cash, Card, Bank Transfer |
| Germany | Personalausweis, Passport, Residence Permit, Driving License | Cash, Card, Bank Transfer |
| Nicaragua | National ID, Passport, Residence Card, Driving License | Cash, Card, Bank Transfer |
| Other | Passport, National ID, Driving License | Cash, Card, Bank Transfer |

## Integrations each pack brings

Some integrations only make sense in one country, so they come with that
country's pack. A property in another country does not see them: the
buttons are hidden and the API refuses the call.

| Country | Online payment links | Tax return export | Statutory reporting |
| --- | --- | --- | --- |
| India | Razorpay, Cashfree | GSTR-1 (`gstr1_rows`) | Form C for foreign nationals (named in the privacy notice) |
| Saudi Arabia | - | - | ZATCA e-invoicing (below); Shomoos guest registration (named in the privacy notice) |
| Brazil, China, Germany, Indonesia, Malaysia, Nicaragua, Philippines, Singapore, Thailand, UAE, Other | - | - | - |

### India: payment links

*Settings → Payments*. Pick **Razorpay** or **Cashfree** and enter that
gateway's keys from your own account, so money is paid straight to the
property. *Test mode* creates links that charge nothing, for training.

- **Razorpay**: add a webhook for the `payment_link.paid` event pointing to
  `https://<your-site>/api/method/kamra.payments.razorpay_webhook`, and enter
  the same webhook secret in Kamra.
- **Cashfree**: nothing to set up in Cashfree. Every link tells Cashfree to
  report back to `https://<your-site>/api/method/kamra.payments.cashfree_webhook`,
  signed with your secret key. The guest needs a mobile number on their
  profile to receive a Cashfree link.

Every payment confirmation is signature-checked, in test mode too. A paid
link posts to the bill once, however often the gateway retries.

## Room levy (municipality fee, city tax)

*Settings → Finance → Fees & levies*: **Room levy name**, **Room levy %** and
whether tax applies to it. When the % is above zero the levy is included in
every quote and posted as its own line with each room night, so the invoice
shows it and the ledger books it apart from room revenue. Saudi Arabia and
the UAE pre-fill the name *Municipality fee*. Germany pre-fills *City tax*
(the municipal overnight levy: Übernachtungssteuer, Beherbergungssteuer or
Kurtaxe). Set the rate your city charges. Singapore pre-fills *Service charge* at
10%, with GST applied to it (see below). The Philippines pack does not
name a local levy.
City business tax is paid by the hotel, not added to the guest's rate. If
a city ordinance charges guests a fee, type its name and percent here, or
post a flat fee as a charge.

### Singapore: service charge and GST

A new Singapore property starts with a 10% **Service charge** as its room
levy, and **Tax applies to the levy** on. Each room night then bills the
room, the service charge as its own line, and 9% GST on both: a 100 room
bills 10 service charge and 9.90 GST, 119.90 in all.

- No service charge: set **Levy** to 0 in *Settings → Finance → Fees &
  levies*. IRAS then expects prices shown with GST: turn on **Displayed
  rates include tax** in *Settings → Finance → Room tax*.
- Service charge on meals and extras posted to the room too: turn off
  **Levy applies to room only**. Restaurant and banquet bills keep their own
  service charge.
- The bill is titled *Tax Invoice* and shows your GST registration number.
  Type it in *Settings → Property → Tax registration number*.
- Not GST-registered: type 0 in *Room Types → Tax %* and leave the GST
  registration number blank.

### City tax as a fixed amount

Set **Levy is charged** to *Per person per night* or *Per night* and type the
**Levy amount**. Optional rules, all off by default:

- **Charge the levy for at most** N nights (e.g. 21 where the city taxes only
  the first 21).
- **Children pay no levy**, or **Children up to this age pay no levy**: a
  child at or under that age is left out, going by the ages typed on the
  stay's guests. A stay with no ages typed counts every child.
- **A different amount for one room type** (a category the city taxes
  differently): set **Levy amount** on the Room Type. It replaces the
  property's amount for that type; 0 keeps the property's.
- **A stay exempt from the levy**: tick it when booking, or later with
  `set_levy_exempt` (reason required). Marking a stay exempt after nights
  were billed voids their levy lines; lifting it posts the levy on those
  nights again. Not possible once the folio is invoiced: post an allowance.
  With **Levy applies to room only** off, an exempt stay's extras carry no
  levy either, and lifting the exemption posts theirs too.

## Saudi Arabia: ZATCA e-invoicing

### What Kamra does (Phase 1 - generation)

For every **invoice** (a settled folio), **credit note** (a cancelled
invoice - ZATCA does not allow deleting one) and **paid restaurant bill**,
Kamra creates a *ZATCA Invoice* record with:

- a UUID and the property's invoice counter (**ICV**), and the previous
  invoice's hash (**PIH**), so every document is chained to the one before;
- the **UBL 2.1 XML** - *simplified* for guests, *standard* (B2B) when the
  bill goes to a company with a VAT number;
- the **ZATCA invoice hash**;
- the **QR code** (seller name, VAT number, time, total, VAT), printed on
  the invoice and the thermal restaurant bill with the Arabic title
  (*فاتورة ضريبية مبسطة*).

Records are append-only. Finance can download any document's XML from the
API (`zatca_invoice_xml`).

### Setting it up

1. Set the property's country to **Saudi Arabia** and its **VAT No.**
   (15 digits, starting and ending with 3).
2. Open *Settings → ZATCA e-invoicing* (shown for Saudi properties). Kamra
   creates it from the property on first use. Fill in the details exactly
   as registered: seller name, Commercial Registration (CRN), building
   number (4 digits), street, district, city, postal code (5 digits).
3. The banner at the top turns green - *ZATCA Phase 1 ready* - when
   nothing is missing. It also shows how many documents have been issued
   and the last ICV.

Closing a bill never waits on ZATCA: if a record cannot be generated the
error is logged and the desk carries on.

### Phase 2 (integration) - what is still to come

The XML, hash chain and settings (environment, EGS serial, CSID, private
key) are in place. Still to build before a property in a Phase 2 wave can
go live: onboarding the EGS unit (CSR + the OTP from the FATOORA portal →
compliance and production CSIDs), XAdES signing, the QR's Phase 2 tags
(hash, signature, public key), and calling ZATCA's **reporting**
(simplified) and **clearance** (standard) APIs. Until then records stay
*Generated*.

## Guest self check-in in Arabic

The pre-arrival check-in page follows the guest's phone language and has
an **English / العربية** switch; the privacy notice names the country's
regulator (SDAIA in Saudi Arabia) and its guest-registration system
(Shomoos).
