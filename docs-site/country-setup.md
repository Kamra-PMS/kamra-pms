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

Packs today: **Argentina, Brazil, China (payment methods only), Germany, India, Indonesia, Laos, Malaysia, Nicaragua,
Philippines, Samoa, Saudi Arabia, Singapore, Thailand, the United Arab Emirates, the United States and Vietnam**. Any
other country runs on a simple flat-tax pack with the currency you enter.
Germany charges 7% MwSt on short-term lodging and on restaurant food from
1 January 2026, and 19% on drinks and other guest services. A meal plan is
a package: **Breakfast Food** 70% at 7% and **Breakfast Beverages** 30% at
19%, the share the finance ministry accepts for a price that includes both
(BMF letter of 22 December 2025, section 10.1 (12) UStAE). The shares are
of the price the guest pays: a €20 breakfast is €14 at 7% (net €13.08, VAT
€0.92) and €6 at 19% (net €5.04, VAT €0.96). The invoice lists each
component as its own line. Breakfast included in the room rate is still
broken out, not hidden in the room line. Guests booking online still pick
Breakfast once. If a plan includes no drinks, set Package components to
`[{"label":"Breakfast Food","share":100,"rate":7}]`. Change the shares on
the meal plan if the hotel uses a different split. A restaurant breakfast
sold as a POS package prints the same two lines. Food posted on its own
uses 7%; drinks stay 19%. Bookings made before this change keep their
price: nights not yet billed move to the package, and nights already
billed stay as they are. After an upgrade, take a backup, then
`bench migrate`. Invoices use MwSt wording and the USt-IdNr. The pack
does not file DATEV and does not cover the small-business exemption
(Kleinunternehmer). European e-invoices (ZUGFeRD, XRechnung) are not
generated yet; the component lines are ready for that later.

India already splits each GST rate into CGST and SGST on the hotel folio,
the POS bill and the banquet invoice. That is half of one rate, not two
rates on parts of the price. Hotel accommodation stays CGST + SGST even
when the company paying is in another state, because the place of supply
is the hotel. IGST is not charged on those bills.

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
| Laos | National ID, Passport, Driving License | Cash, Card, Bank Transfer |
| Singapore | NRIC, FIN, Passport | Cash, Card (incl. NETS), Bank Transfer (incl. PayNow) |
| Malaysia | MyKad, Passport, Driving License | Cash, Card, Bank Transfer |
| Vietnam | CCCD, Passport | Cash, Card, Bank Transfer (incl. VietQR) |
| Philippines | PhilSys National ID, Passport, Driver's License, UMID, SSS, PRC, PhilHealth, Postal ID, Senior Citizen ID, PWD ID, ACR I-Card | Cash, Card (incl. GCash and Maya), Bank Transfer |
| China | Passport, National ID, Driving License | Cash, Card, Alipay, WeChat Pay, Bank Transfer |
| Argentina | DNI, Passport, National ID, Driving License | Cash, Card, Bank Transfer |
| Brazil | CPF, RG, Passport, Driving License (CNH) | Cash, Card, Bank Transfer |
| Germany | Personalausweis, Passport, Residence Permit, Driving License | Cash, Card, Bank Transfer |
| Nicaragua | National ID, Passport, Residence Card, Driving License | Cash, Card, Bank Transfer |
| Samoa | Passport, National ID, Driving License | Cash, Card, Bank Transfer |
| United States | Driver's License, State ID, Passport | Cash, Card, Bank Transfer |
| Other | Passport, National ID, Driving License | Cash, Card, Bank Transfer |

## Argentina: IVA

Rooms, food and drink and guest services carry 21% IVA. A room type with no
tax percent of its own uses 21%. The bill shows IVA and your CUIT: type it in
*Settings → Property → Tax registration number*.

- Kamra's print is not a fiscal invoice. Issue the electronic invoice
  (factura A, B, C or T, with its CAE) through ARCA or your invoicing system.
- The IVA refund on rooms for foreign tourists is not calculated.
- A municipal tourist fee goes in the room levy and prints as its own line
  (see *Room levy* below). Kamra adds none by default.

## Philippines: VAT

Rooms, food and drink and guest services carry 12% VAT on the price before
VAT. A room type with no tax percent of its own uses 12%. The invoice shows
VAT and your TIN: type it in *Settings → Property → Tax registration
number*.

- Not VAT-registered: type **3** in *Room Types → Tax %* for the 3%
  percentage tax. Do not hand out Kamra's bill as a VAT invoice.
- A service charge is not VAT. If you charge one, set it as the room levy.
  It is part of gross sales, so leave **Tax applies to the levy** on.
- A city fee charged to guests goes in the room levy and prints as its own
  line (see *Room levy* below). Kamra does not add one by default.
- Senior citizens and persons with disability: post the 20% discount and a
  0% VAT line by hand, and write the OSCA or PWD ID number on the bill.
- Kamra's print is not a BIR-accredited invoice (CAS, POS or EIS).

## Samoa: VAGST

Rooms, food and drink and guest services carry 15% VAGST, the rate the
Ministry for Revenue sets. A room type with no tax percent of its own uses
15%. Prices are in tala, shown with the ISO code: WST 250.00. The invoice
shows VAGST and your TIN: type it in *Settings → Property → Tax registration number*.

- Kamra's invoice is not a TIMS (TaxCore) fiscal invoice. If your business
  is in a TIMS group, issue that through your accredited POS or E-SDC.
- Kamra adds no hotel or tourism levy. If one applies to you, set it as the
  room levy and it prints as its own line (see *Room levy* below).

## Integrations each pack brings

Some integrations only make sense in one country, so they come with that
country's pack. A property in another country does not see them: the
buttons are hidden and the API refuses the call.

| Country | Online payment links | Tax return export | Statutory reporting |
| --- | --- | --- | --- |
| India | Razorpay, Cashfree | GSTR-1 (`gstr1_rows`) | [Form III](/front-desk#report-foreign-guests-form-iii) (earlier Form C) for foreign guests: asked at check-in, printed by Kamra, sent by you |
| Argentina | Mercado Pago | - | - |
| Saudi Arabia | - | - | ZATCA e-invoicing (below); Shomoos guest registration (named in the privacy notice) |
| Brazil, China, Germany, Indonesia, Laos, Malaysia, Nicaragua, Philippines, Samoa, Singapore, Thailand, UAE, United States, Vietnam, Other | - | - | - |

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

### Argentina: Mercado Pago

Payment links open Mercado Pago's own checkout: cards, account money, and
cash at Rapipago or Pago Fácil. The money goes to the hotel's own account.

1. In Mercado Pago, open **Your integrations** and create an application for
   *Checkout Pro* with the **Orders API**, not the Preferences API.
2. Under **Webhooks**, turn on the **Order (Mercado Pago)** event and enter
   `https://<your-site>/api/method/kamra.payments.mercado_pago_webhook`. Save,
   and copy the secret signature it shows.
3. In Kamra, open *Settings → Payments*. Enter the application's **Access
   Token** and that **Webhook secret**, turn *Test mode* off and save.

- Your site needs a public `https` address. Mercado Pago does not report
  payments to `localhost`, so there Kamra refuses to create a live link.
- The guest needs an email on their profile. A link can be paid for 30 days.
- Mercado Pago charges in the account's own currency. If the property's
  currency is another one, Kamra refuses to create the link.
- Hotels on one Mercado Pago account share one application, address and secret.
- To try it without real money, use the application's test Access Token, and
  set the webhook in its test mode. Kamra's own *Test mode* never calls Mercado Pago.
- When Mercado Pago reports a payment, Kamra reads the order back with your
  Access Token and posts the amount found there, with the reference
  `MP-<order id>`. Instalment interest the guest pays is not posted.
  A cash payment posts when the guest has paid it, not before.
- The bill shows what the guest paid. Mercado Pago's fee and withholdings are
  not posted.
- Refunds and chargebacks made in Mercado Pago are not brought into Kamra.
  Record them on the bill by hand.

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

## United States: sales and lodging taxes

US hotel taxes depend on the address: the state, the county and the city
each set their own. Kamra does not guess them. A new US property charges no
tax until you type its rates.

Open *Settings → Finance → United States taxes* and fill in what applies:

- **Sales tax on rooms**: the state plus local sales tax, only where your
  state taxes room rentals (New York does; Texas and California do not).
- **State lodging tax**, **County lodging tax**, **City lodging tax**: the
  hotel, occupancy or tourism taxes. Leave a box at 0 when there is none.
- **Sales tax on food and drink**: the rate for restaurant meals.
- **No room tax on a stay of at least**: the long-stay (permanent resident)
  exemption. 30 nights by default, as in Texas. New York State uses 90.
  Type 0 to turn it off.

The room rate is taxed at the total of the room taxes. The invoice prints
each tax as its own line, so the guest sees state, county and city apart.
A stay booked for the long-stay length or more has no room tax on any
night. A stay that only gets that long when it is extended keeps the tax
already posted: correct it with an allowance where your state refunds it.
A flat fee per night (such as New York City's unit fee) goes in the room
levy as a fixed amount per night. The invoice prints the property's EIN.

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

### Advances

VAT can fall due when an advance is received, before the final bill. Turn on
*Invoice advances* in *Settings → ZATCA e-invoicing* and Kamra also makes:

- an **advance invoice** (type 386) for each advance on a room and each
  receipt on a function, at the desk or by payment link;
- a **credit note** when that money is refunded or voided;
- a **final invoice** that states the whole sale and takes the advances off
  what is payable, naming their invoices, so the same money is not taxed
  twice. If the advance is more than the final invoice charges at that VAT
  rate, the difference is credited.

It is off by default. Agree the start date with your accountant: advances
taken before you turn it on have no advance invoice, so the final invoice
does not take them off. Security deposits are not invoiced. Payments taken as
*Payment* instead of *Advance* on a room bill are covered by the final
invoice. Memberships and visits sold at the recreation desk are not
e-invoiced yet.

Advance invoices are kept as *ZATCA Invoice* records. Kamra does not print
them yet; the XML and QR code are on the record.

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

## Vietnam: VAT

Rooms, food and drink and guest services carry VAT. The standard rate is
10%. Decree 174/2025/ND-CP cuts it to 8% until 31 December 2026, and hotels
and restaurants qualify. A room type with no tax percent of its own uses 8%
until that date and 10% from 1 January 2027.

- The rate is picked on the day a stay is priced, not the night it covers.
  A booking made in 2026 for nights in 2027 is priced at 8%. In late
  December, type **10** in *Room Types → Tax %* so those bookings get 10%.
- If the government extends the cut, type **8** in *Room Types → Tax %*.
- The invoice shows VAT (Thuế GTGT) and your tax code (Mã số thuế). Type it
  in *Settings → Property → Tax registration number*.
- Kamra's invoice is not the legal VAT e-invoice (hóa đơn giá trị gia
  tăng). Issue that through your e-invoice provider.
- Kamra does not register foreign guests' temporary residence with the
  local police. Do that as you do today.

## Laos: VAT

Rooms, food and drink and guest services carry 10% VAT. Presidential
Ordinance No. 003/POL of 19 March 2024 raised the rate from 7% back to 10%.
A room type with no tax percent of its own uses 10%. A property set up
before this pack at 7% keeps 7% until you change *Settings → Property*.

- Prices are in kip with no decimals, shown as ₭500,000.
- The invoice shows VAT and your TIN. Type it in *Settings → Property →
  Tax registration number*.
- Kamra's invoice is not an official Lao VAT invoice, and Kamra does not
  report foreign guests' stays to the police or immigration.
- Kamra adds no tourism or accommodation fee. If one applies to you, set
  it as the room levy and it prints as its own line (see *Room levy* below).

## Guest self check-in in Arabic

The pre-arrival check-in page follows the guest's phone language and has
an **English / العربية** switch; the privacy notice names the country's
regulator (SDAIA in Saudi Arabia) and its guest-registration system
(Shomoos).
