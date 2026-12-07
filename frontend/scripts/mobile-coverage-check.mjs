#!/usr/bin/env node
/** Mobile coverage smoke for every SPA route with synthetic fixtures. Never contacts a live site.
 * npm run mobile:coverage
 * MOBILE_COVERAGE_ROUTE=/tape limits the run to one path. MOBILE_COVERAGE_PORT overrides 4218.
 * Writes docs/mobile-coverage/{MATRIX.md,results.json,shots/}. Exits 1 on any Fail (Blocked is reported, not fatal).
 * Chromium emulation only: this does not prove iPhone Safari / Android Chrome keyboard behaviour.
 */
import { mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs"
import path from "node:path"
import { fileURLToPath } from "node:url"
import { chromium } from "playwright"
import { createServer } from "vite"

const frontend = fileURLToPath(new URL("..", import.meta.url))
const repo = path.resolve(frontend, "..")
const outDir = path.join(repo, "docs/mobile-coverage"), shotDir = path.join(outDir, "shots")
const port = Number(process.env.MOBILE_COVERAGE_PORT || 4218)
const origin = "http://127.0.0.1:" + port
const onlyRoute = process.env.MOBILE_COVERAGE_ROUTE || null
const MOBILE = [320, 360, 390, 430], DESKTOP = 1440
const DESKTOP_ROUTES = ["today", "tape", "hotel-finance", "housekeeping-board", "reservations"]
const SHOTS = ["today", "tape", "hotel-finance", "hk", "housekeeping-board"]
const DATE = "2031-03-12"
const shift = (date, n) => new Date(Date.parse(date + "T00:00:00Z") + n * 86400000).toISOString().slice(0, 10)
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms))
const rel = (p) => path.relative(repo, p)

const reservation = (n, guest, status, room, source = "Direct") => ({
  name: "SYNTH-RES-" + n, guest_name: guest, guest: "SYNTH-GUEST-" + n,
  room_type: "SYNTH-DELUXE", room, status, source, channel: source === "OTA" ? "Agoda" : null,
  check_in_date: DATE, check_out_date: shift(DATE, 3), nights: 3, adults: 2, children: 0,
  special_requests: "Synthetic quiet room request", precheckin_status: "Not Started", eta: "14:30",
  precheckin_token: null, booked_by_name: null, booked_by_phone: null, booker_relation: null,
  contact_preference: "Guest", company: null, paid_total: 3000, balance_due: 1500,
  amount_after_tax: 4500, advance_paid: 3000, booking_type: "Individual", modified: DATE + " 08:00:00",
})
const stays = [
  reservation("1001", "Emma Rivers", "Confirmed", "SYNTH-ROOM-101"),
  reservation("1002", "Arun Design", "Checked In", "SYNTH-ROOM-102", "OTA"),
  { ...reservation("1003", "Mali Fixture", "Checked In", "SYNTH-ROOM-201"), check_in_date: shift(DATE, -2), check_out_date: DATE },
  { ...reservation("1004", "Jonah Sample", "Requested", null), paid_total: 0, balance_due: 4500 },
]
const numbers = [101, 102, 103, 104, 201, 202, 203, 204]
const rooms = numbers.map((n, i) => ({
  name: "SYNTH-ROOM-" + n, room_number: String(n),
  room_type: i < 4 ? "SYNTH-DELUXE" : "SYNTH-SUITE", room_type_name: i < 4 ? "Deluxe" : "Suite",
  floor: i < 4 ? "Floor 1" : "Floor 2",
  housekeeping_status: ["Clean", "Inspected", "Dirty", "Clean", "Inspected", "Dirty", "Out of Order", "Inspected"][i],
  occupancy_status: [1, 4].includes(i) ? "Occupied" : "Vacant",
  block: i === 6 ? { name: "SYNTH-BLOCK-1", reason: "Maintenance", from_date: DATE, to_date: shift(DATE, 2), note: "Fixture maintenance" } : null,
}))
const board = {
  date: DATE, rooms: rooms.map((r) => ({ ...r,
    stay: r.name === stays[1].room || r.name === stays[2].room ? {
      reservation: r.name === stays[1].room ? stays[1].name : stays[2].name,
      guest_name: r.name === stays[1].room ? stays[1].guest_name : stays[2].guest_name,
      surname: null, check_in_date: DATE, check_out_date: shift(DATE, 2), departing_today: r.name === stays[2].room, day_use: false,
    } : null,
    arrival: r.name === stays[0].room ? { reservation: stays[0].name, guest_name: stays[0].guest_name, surname: null, eta: "14:30" } : null,
    task: r.housekeeping_status === "Dirty" ? { name: "SYNTH-TASK-" + r.room_number, type: "Cleaning", status: "Pending", priority: "Normal", assignee: "Housekeeping Fixture" } : null,
  })),
  room_types: [{ name: "SYNTH-DELUXE", room_type_name: "Deluxe" }, { name: "SYNTH-SUITE", room_type_name: "Suite" }],
  floors: [{ name: "Floor 1", sort_order: 1 }, { name: "Floor 2", sort_order: 2 }],
  can: { supervise: true, block: true, desk: true, money: true, tickets: true },
}
const layout = { top: ["kpis"], left: ["booking_requests", "arrivals", "departures"], right: ["room_board", "in_house", "housekeeping", "open_tasks"], hidden: ["open_tasks"] }
const claim = { name: "SYNTH-CLAIM-1", property: "SYNTH-DESIGN-A", reservation: stays[1].name, folio: "SYNTH-FOLIO-1", channel: "Agoda", currency: "THB", collection_mode: "Agoda Collect", commission_mode: "Deducted", gross_amount: "4500.00", commission_amount: "675.00", expected_amount: "3825.00", source_ref: "SYNTH-OTA-BOOKING", evidence: "Synthetic reviewed terms", business_date: DATE, status: "Open", allocated_amount: "0.00", outstanding_amount: "3825.00", ledger_refs: [], charge_refs: [] }
const closeReport = {
  property: "SYNTH-DESIGN-A", business_date: DATE, currency: "THB", version: 1,
  generated_at: DATE + " 08:00:00", generated_by: "design.fixture@example.invalid", source_digest: "SYNTH-DESIGN-FINANCE-DIGEST",
  totals: { sales: "8400.00", ota_expected_created: "3825.00", ota_ar_opening: "12500.00", ota_ar_debits: "4500.00", ota_ar_credits: "675.00", ota_ar_closing: "16325.00", ota_bank_received: "2400.00", ota_refunds: "0.00", ota_adjustments: "0.00", ota_offsets: "0.00", bank_unmatched: "1500.00", imports_pending: 1 },
  claims: [claim], statement_rows: [], allocations: [],
  journal: [{ name: "SYNTH-LEDGER-1", business_date: DATE, folio: "SYNTH-FOLIO-1", ledger: "AR", debit: "4500.00", credit: "0.00", source_doctype: "OTA Finance Claim", source_name: claim.name }],
  cashier: { net: "7600.00", by_mode: [{ mode: "Cash", receipts: "6400.00", refunds: "0.00", net: "6400.00", count: 4 }, { mode: "Card", receipts: "1200.00", refunds: "0.00", net: "1200.00", count: 3 }], source_refs: [], excluded_noncash: [] },
  checks: [{ key: "ar_bridge", ok: true, detail: "OTA AR movement agrees with the ledger." }],
}
const registry = readFileSync(path.join(frontend, "src/lib/apps.ts"), "utf8")
const maxCan = {}
const grant = (doctype, ...permissions) => { maxCan[doctype] = [...new Set([...(maxCan[doctype] || []), ...permissions])] }
for (const match of registry.matchAll(/\bid:\s*"([^"]+)"/g)) grant("Property", "app_" + match[1].replace(/-/g, "_"))
for (const match of registry.matchAll(/perm:\s*\[\s*"([^"]+)"\s*,\s*"([^"]+)"\s*\]/g)) grant(match[1], match[2])
for (const [doctype, permissions] of Object.entries({
  Property: ["read", "write"], Reservation: ["read", "write", "create", "handle_stays"],
  Room: ["read", "view_board", "view_tape"], Guest: ["read", "handle_guests"],
  "OTA Finance Claim": ["read", "create_claim"], "OTA Statement Import": ["read"],
  "OTA Statement Row": ["read"], "OTA Finance Allocation": ["read"],
  "City Ledger Entry": ["view_financials"], "Folio Ledger Entry": ["export_books"],
  "Cashier Session": ["read", "manage_cash_office", "view_cash_summary"],
})) grant(doctype, ...permissions)
const staffWho = { user: "design.fixture@example.invalid", full_name: "Design Fixture", roles: ["Hotel Admin", "System Manager", "Finance", "Front Desk", "Housekeeping Supervisor"], can: maxCan }
const roomTypes = board.room_types.map((rt, i) => ({ ...rt, base_price: 1500 + i * 1000, adults_capacity: 2 }))
const showcase = {
  property: {
    name: "SYNTH-DESIGN-A", property_name: "Sora Design Hotel", description: "Synthetic boutique fixture", logo_url: null, hero_image: null, brand_accent: null,
    payment_mode: "Pay at Hotel", advance_percent: 0, registration_fee: 0, cleaning_fee: 0, security_deposit_amount: 0, minimum_nights: 1, free_cancel_days: 2,
    cancellation_fee: "One night", booking_mode: "Instant", property_kind: "Hotel", star_category: null, address_line: "1 Fixture Road", city: "Fixture City",
    state: "Fixture", pincode: null, country: "Thailand", phone: null, google_reviews_url: null, tripadvisor_url: null, amenities: ["Wi-Fi"], checkin_time: "14:00",
    checkout_time: "12:00", driving_directions: null, latitude: null, longitude: null, gallery: [], faqs: [], house_rules: null, pets_policy: null,
    children_policy: null, extra_bed_policy: null, meta_title: null, meta_description: null, og_image: null, page_slug: null,
  },
  room_types: roomTypes.map((rt) => ({ ...rt, listing_slug: null, description: "Synthetic " + rt.room_type_name, children_capacity: 1, bed_type: "King", room_view: null, amenities: [], media: [], location_name: null, location_address: null, google_maps_url: null, latitude: null, longitude: null })),
  locations: [], meal_plans: [], experiences: [],
}
const fixtures = {
  "kamra.api.whoami": staffWho,
  "kamra.api.csrf_token": "synthetic-design-csrf",
  "kamra.api.my_properties": [{ name: "SYNTH-DESIGN-A", property_name: "Sora Design Hotel", city: "Fixture City" }, { name: "SYNTH-DESIGN-B", property_name: "Second Fixture Hotel", city: "Fixture City" }],
  "kamra.api.enabled_modules": [],
  "kamra.languages.enabled_ui_languages": { enabled: ["en", "th"] },
  "kamra.api.property_locale": { currency: "THB", currency_symbol: "THB ", locale: "en-GB", tax_label: "Tax", tax_id_label: "Tax ID", tax_rates: [7], id_types: ["Passport", "National ID"], id_type_hints: {}, payment_modes: ["Cash", "Card"], instant_payment_modes: [], outlet_payment_modes: ["Cash", "Card"], default_nationality: "Thailand", adult_age: 18, minor_ids: "foreign", integrations: { payment_gateways: [], tax_return: false, verify_tax_id: false, verify_guest_id: false } },
  "kamra.api.cashier_pin_status": { required: false, has_pin: false, must_reset: false, locked: false, unlocked: true },
  "kamra.notifications.bell": { modules: ["front-desk", "finance"], unread: 1, items: [{ name: "SYNTH-NOTICE-1", module: "front-desk", subject: "Synthetic arrival updated", route: "/reservations", age: -60 }] },
  "kamra.public_api.site_info": { demo_mode: false, version: "test", brand_name: "Sora Design Hotel", brand_logo: null },
  "kamra.onboarding.setup_checklist": { percent: 100, done: 2, total: 2, items: [{ key: "rooms", label: "Add rooms", done: true, detail: "8 synthetic rooms", to: "/rooms", doc: null }, { key: "rates", label: "Set rates", done: true, detail: "Best available rate", to: "/rate-plans", doc: null }] },
  "kamra.reports.budget_vs_actual": { period: DATE.slice(0, 7), days_elapsed: 12, total_days: 31, has_budget: true, basis: "posted", rows: [{ metric: "Room revenue", key: "room_revenue", actual: 72000, target: 90000, variance: -18000, attainment: 80 }, { metric: "Occupancy", key: "occupancy_pct", actual: 72, target: 75, variance: -3, attainment: 96 }] },
  "kamra.reports.contribution": { by: "source", total: 72000, rows: [{ label: "Direct", bookings: 9, room_nights: 24, revenue: 42000, commission: 0, share: 58.3 }, { label: "Agoda", bookings: 6, room_nights: 18, revenue: 30000, commission: 4500, share: 41.7 }] },
  "kamra.apps.my_apps": [],
  "kamra.assistant.assistant_status": { enabled: false },
  "kamra.settings.settings_schema": { modules: [], enabled_modules: [], is_admin: true, is_it_admin: true },
  "kamra.api.localization_countries": [{ country: "Thailand" }],
  "kamra.api.front_desk_snapshot": { date: DATE, business_date: DATE, arrivals: [stays[0]], departures: [stays[2]], in_house: [stays[1], stays[2]], rooms, minutes_saved_30d: 245 },
  "kamra.dashboards.property_dashboard": { figures_hidden: false, revenue_today: 8400, room_revenue_today: 6000, revpar: 857, collections_today: 7600, occupancy_now: { occupied: 2, sellable: 7 }, finance: { outstanding: 16325, open_folios: 7 }, statistics: { adr: 4200, revpar: 3500, mtd_occupancy_pct: 72 }, housekeeping: { open_tasks: 3, overdue_tasks: 1, room_status: { Clean: 2, Dirty: 2, Inspected: 3, "Out of Order": 1 } }, forecast: Array.from({ length: 30 }, (_, i) => ({ date: shift(DATE, i), booked: 3 + i % 4, held: i % 3 === 0 ? 1 : 0, available: 3, occupancy_pct: 45 + i % 4 * 10, occupancy_with_holds_pct: 60 })) },
  "kamra.today_layout.get_today_layout": { layout, source: "default", property_default: layout, built_in: layout, can_set_default: true },
  "kamra.booking_requests.booking_requests": { holds_inventory: false, count: 1, requests: [{ ...stays[3], room_type_name: "Deluxe", rooms_free: 3, can_accept: true }] },
  "kamra.rooms.rooms_board": board,
  "kamra.api.room_board": { rooms: board.rooms.map((r) => ({ ...r, guest_name: r.stay?.guest_name ?? null, due_out: !!r.stay?.departing_today })), can_supervise: true, floors: board.floors, room_types: board.room_types },
  "kamra.api.booking_options": {
    room_types: roomTypes.map((rt) => ({ ...rt, children_capacity: 1, max_extra_beds: 1 })),
    meal_plans: [{ name: "SYNTH-EP", code: "EP", label: "Room only", price_per_adult: 0, is_default: 1 }],
    rate_plans: [{ name: "SYNTH-BAR", rate_plan_name: "Best available", code: "BAR", is_default: 1 }],
    companies: [], travel_agents: [], ota_channels: ["Agoda"], ota_commission: { Agoda: 15 }, can_set_rate: true, experiences: [],
    property: { sell_message: null, free_cancel_days: 2, cancellation_fee: "First Night", no_show_charge: "First Night", deposit_pct: 0, country: "Thailand", pets_allowed: 0, pet_charge: 0, pet_charge_basis: "Per stay", checkin_time: "14:00", checkout_time: "12:00" },
  },
  "kamra.api.get_quote": { nights: 3, nightly: [0, 1, 2].map((i) => ({ date: shift(DATE, i), rate: 1500 })), room_total: 4500, meal_total: 0, rate_plan: "SYNTH-BAR", discount: 0, amount_before_tax: 4205.61, tax_percent: 7, tax_amount: 294.39, amount_after_tax: 4500, cancellation: { free_now: true, free_until: shift(DATE, -2), fee_basis: "First Night", fee_label: "the first night", non_refundable_season: null } },
  "kamra.rates.rate_options": { nights: [0, 1, 2].map((i) => ({ date: shift(DATE, i), bar: 1500, after_season: 1500, rate: 1500, season: null, demand: null, occupancy: 40 })), plain: { room_total: 4500, amount_after_tax: 4500, restriction: null }, plans: [{ name: "SYNTH-BAR", label: "Best available", code: "BAR", room_total: 4500, vs_plain: 0, restriction: null }], voucher: null, tax_inclusive: true },
  "kamra.cashier.my_till": { property: "SYNTH-DESIGN-A", property_name: "Sora Design Hotel", required: true, open: true, session: "SYNTH-DESIGN-TILL", cashier_terminal: "SYNTH-TERMINAL-1", terminal_name: "Front Desk Counter", can_open: true, who_can_open: [], business_date: DATE },
  "kamra.api.guests_with_stats": [],
  "kamra.api.available_rooms": rooms.filter((r) => r.occupancy_status === "Vacant" && !r.block).map((r) => ({ name: r.name, room_number: r.room_number, room_type: r.room_type, floor: r.floor, housekeeping_status: r.housekeeping_status })),
  "kamra.rates.rate_options": { nights: [], plans: [], tax_inclusive: false },
  "kamra.api.search_guests": [],
  "kamra.api.list_room_types": roomTypes,
  "kamra.monthly_quota.list_monthly_quotas": [],
  "kamra.ota_finance.list_claims": { rows: [claim] },
  "kamra.ota_finance_reconciliation.list_statements": { imports: [{ name: "SYNTH-IMPORT-1", kind: "Bank", template: "synthetic-bank-v1", status: "Approved", row_count: 2 }], rows: [], allocations: [] },
  "kamra.hotel_finance_reports.daily_close": closeReport,
  "kamra.cashier.current_session": { open: true, name: "SYNTH-DESIGN-TILL", terminal: "Front Desk Counter", cashier_terminal: "SYNTH-TERMINAL-1", property_name: "Sora Design Hotel", business_date: DATE, cashier_id: staffWho.user, user: staffWho.user, user_full_name: "Design Fixture", opened_at: DATE + " 07:00:00", status: "Open", opening_float: 2000, system_cash: 6400, system_card: 1200, system_upi: 0, system_other: 0, paid_outs: 200, drops: 3000, petty_cash: 0, expected_cash: 5200, counted_cash: null, variance: null, denominations: [1000, 500, 100, 50, 20], totals: { Cash: 6400, Card: 1200 }, transactions: [{ name: "SYNTH-PAYMENT-1", kind: "Receipt", mode: "Cash", amount: 1500, folio: "SYNTH-FOLIO-1", reference: "DESIGN-RECEIPT-001", posted_at: DATE + " 08:00:00" }] },
  "kamra.cashier.terminals": [{ name: "SYNTH-TERMINAL-1", terminal_name: "Front Desk Counter", kind: "Front Desk", default_float: 2000, open_session: { name: "SYNTH-DESIGN-TILL", user: staffWho.user, user_full_name: "Design Fixture", opened_at: DATE + " 07:00:00", expected_cash: 5200 } }],
  "kamra.api.hk_queue": {
    tasks: board.rooms.filter((r) => r.task).map((r, i) => ({ name: r.task.name, room: r.name, room_number: r.room_number, task_type: "Cleaning", priority: "Normal", status: "Pending", notes: null, arrival_today: r.room_number === "103", assigned_to_user: i ? null : staffWho.user, assignment_status: i ? "Unassigned" : "Accepted", mine: !i, claimable: !!i, vip: 0, special_requests: null, eta: null, overdue: false, media: [] })),
    rooms: rooms.map((r) => ({ name: r.name, room_number: r.room_number, housekeeping_status: r.housekeeping_status, occupancy_status: r.occupancy_status, arrival_today: r.room_number === "101" })),
  },
  "kamra.public_api.catalog_index": { mode: "property", property: "SYNTH-DESIGN-A" },
  "kamra.public_api.showcase": showcase,
  "kamra.public_api.search_stay": [],
  "kamra.public_api.precheckin_info": {
    id_types: ["Passport", "National ID"], id_type_hints: {}, default_nationality: "Thailand",
    property: { property_name: "Sora Design Hotel", logo_url: null, city: "Fixture City", checkin_time: "14:00", phone: null, house_rules: null, pets_policy: null, children_policy: null, extra_bed_policy: null, id_retention: "Deleted after checkout", privacy_contact: null, guest_retention_months: 12 },
    stay: { reservation: stays[0].name, room_type: "Deluxe", check_in_date: DATE, check_out_date: shift(DATE, 3), nights: 3, adults: 2, children: 0, status: "Confirmed" },
    guest: { full_name: "Emma Rivers", phone: null, email: "emma.rivers@example.invalid", id_type: null, nationality: null, has_id_document: false, id_document_on: "Guest" },
    occupants: [],
  },
  "kamra.public_api.laundry_info": { room_no: "101", rates: [], has_open_order: false },
  "kamra.api.cancellation_letter": {
    property: {
      property_name: "Sora Design Hotel", logo_url: null,
      address: "1 Fixture Road, Fixture City", phone: "+66 2 000 0000", email: "desk@example.invalid",
    },
    guest: { full_name: "Emma Rivers", phone: "+66 81 000 1001", email: "emma.rivers@example.invalid" },
    reservation: {
      name: stays[0].name, room_type: "Deluxe",
      check_in_date: DATE, check_out_date: shift(DATE, 3), nights: 3,
      amount_after_tax: 4500, cancellation_number: "SYNTH-CXL-1001",
      cancellation_reason: "Guest request", cancellation_fee: 1500,
      cancelled_on: DATE + " 09:15:00", advance_paid: 3000,
    },
  },
  "kamra.api.guest_journey": {
    guest: {
      name: "SYNTH-GUEST-1001", full_name: "Emma Rivers",
      phone: "+66 81 000 1001", email: "emma.rivers@example.invalid",
      vip: 0, nationality: "Thailand", id_type: "Passport", id_number: "P1001001",
      id_place_of_issue: null, id_issue_date: null, id_expiry_date: null,
      blacklisted: 0, blacklist_reason: null,
      marketing_consent: 1, marketing_consent_date: DATE + " 10:00:00", marketing_consent_source: "Desk",
      address: "12 Example Lane, Fixture City", notes: "Prefers quiet rooms; synthetic fixture.",
    },
    stats: { bookings: 2, stays: 1, nights: 3, lifetime_value: 4500, first_seen: shift(DATE, -90) },
    documents: {
      id: { type: "Passport", number: "P1001001", place_of_issue: null, issue_date: null, expiry_date: null, status: "valid", on_file: false, scan_reservation: null, scan_on: null, file: false },
      address_proof: { on_file: false }, photo: false,
      used: { count: 0, last_on: null, last_reservation: null }, retention: null,
    },
    reservations: [
      { name: stays[0].name, status: "Confirmed", source: "Direct", channel: null, room: "SYNTH-ROOM-101", room_type: "Deluxe", check_in_date: DATE, check_out_date: shift(DATE, 3), nights: 3, amount_after_tax: 4500, company: null },
      { name: stays[1].name, status: "Checked Out", source: "OTA", channel: "Agoda", room: "SYNTH-ROOM-102", room_type: "Deluxe", check_in_date: shift(DATE, -30), check_out_date: shift(DATE, -27), nights: 3, amount_after_tax: 4800, company: null },
    ],
    timeline: [
      { ts: DATE + " 08:00:00", type: "booking", title: "Booked", detail: "Direct · Deluxe", amount: 4500, channel: "Direct", reference: stays[0].name },
      { ts: shift(DATE, -30) + " 14:00:00", type: "check_in", title: "Checked in", detail: "Room 102", reference: stays[1].name },
      { ts: shift(DATE, -27) + " 11:00:00", type: "check_out", title: "Checked out", detail: "Settled", amount: 4800, reference: stays[1].name },
    ],
  },
}
const tape = (args) => {
  const start = args.start_date || DATE, dates = Array.from({ length: 14 }, (_, i) => shift(start, i))
  return { start, dates, rooms: rooms.map((r, i) => ({ ...r, bookings: i === 0 ? [{ ...stays[0], check_in_date: start, check_out_date: shift(start, 3), is_day_use: 0 }] : i === 1 ? [{ ...stays[1], check_in_date: shift(start, -1), check_out_date: shift(start, 2), is_day_use: 0 }] : [], blocks: r.block ? [{ ...r.block, category: "maintenance" }] : [] })), position: dates.map((date, i) => ({ date, sold: 2 + i % 3, capacity: 7, sellable: 7, occupancy: 40 + i % 3 * 10, limit: 7, overbooked: false, premium_pct: 0, min_rate: 1500 })), conflicts: [], unassigned_by_type: {}, monthly_quotas: [], room_type_summary: [] }
}
const calendar = (args) => {
  const start = args.start || args.start_date || DATE, days = Number(args.days) || 14, dates = Array.from({ length: days }, (_, i) => shift(start, i))
  return { start, days, dates, room_types: roomTypes.map((rt, i) => ({ room_type: rt.name, room_type_name: rt.room_type_name, total_rooms: 4, cells: dates.map((date, d) => ({ date, available: (d + i) % 4, rate: rt.base_price })) })) }
}
/** Unknown methods get a safe empty shape so a screen renders its empty/error state instead of hanging. */
const emptyShape = (method) => {
  const name = method.split(".").at(-1)
  if (/get_count$|_count$/.test(name)) return 0
  if (/^(list|search|get_list|get_all|recent|all)_|_(list|rows|history|log|logs|entries|lines|queue|feed|items)$/.test(name)) return []
  if (/[^su]s$/.test(name) && !/(settings|status|stats|totals|details|options|analytics|metrics|kpis)$/.test(name)) return []
  return {}
}

const R = (pattern, extra = {}) => ({ pattern, path: "/" + pattern, id: pattern.replace(/\//g, "-"), auth: "staff", ...extra })
const staffStatic = ("apps apartment apartment-work apartment-meters marketplace agents activity assistant calendar guests rr4 tm30 rooms floors room-types room-blocks rate-plans guardrails seasons rate-restrictions packages long-stay vouchers meal-plans experiences billing end-of-day cashier/sessions finish-setup cashier/board cashier/petty-cash cashier/shift-report daily-receipts daily-cashbook cashier/fx ledgers receivables folio-history companies travel-agents events venues banquet banquet-diary banquet-month banquet-registers banquet-catalogue groups lost-found shifts setup go-live settings settings/integrations/beds24 settings/integrations/ttlock sales-channels health booking-settings developers reports reports/flash reports/custom reports/packs in-house voids-allowances allowances rate-calendar revenue-reports ops-sla whatsapp channels channel-manager ota-mappings dashboard owner crs pos pos-dashboard kitchen inventory menu-items ingredients printers outlets accounting-export payables cash-forecast profit-and-loss balance-sheet reason-codes transaction-codes tickets laundry recreation unit-owners housekeeping").split(" ")
const catalog = [
  R("book", { auth: "public", marker: "Sora Design Hotel", note: "public booking engine (allow_guest)" }),
  R("book/:checkin/:checkout?/:adults?/:children?", { id: "book-dates", path: `/book/${DATE}/${shift(DATE, 3)}/2/0`, auth: "public", marker: "Sora Design Hotel", note: "public booking engine (allow_guest)" }),
  R("stay/:slug", { id: "stay", path: "/stay/synth-deluxe", auth: "public", note: "public listing (allow_guest)" }),
  R("stay/:slug/:checkin/:checkout?/:adults?/:children?", { id: "stay-dates", path: `/stay/synth-deluxe/${DATE}/${shift(DATE, 3)}/2/0`, auth: "public", note: "public listing (allow_guest)" }),
  R("checkin/:token", { id: "checkin", path: "/checkin/SYNTH-TOKEN-1001", auth: "public", marker: "Emma Rivers", note: "guest pre-arrival, tokenized (allow_guest)" }),
  R("hk", { marker: "Housekeeping", note: "HK phone app; signed-in staff, tasks via kamra.api.hk_queue" }),
  R("login", { auth: "anon", marker: "TravigoPMS", note: "anonymous" }),
  R("update-password", { auth: "anon", note: "anonymous reset / signed-in change" }),
  { ...R(""), id: "today", path: "/", marker: "Emma Rivers", note: "index: Today for Front Desk/Finance/Night Auditor/Revenue/Admin roles, else first visible app" },
  R("tape", { marker: "Emma Rivers" }),
  R("reservations", { marker: "SYNTH-RES-1001" }),
  R("room-board", { marker: "101" }),
  R("housekeeping-board", { marker: "101" }),
  R("hotel-finance", { marker: "SYNTH-DESIGN-FINANCE-DIGEST" }),
  R("cashier", { marker: "Front Desk Counter" }),
  ...staffStatic.map((p) => R(p)),
  R("apartment/:name", { id: "apartment-detail", path: "/apartment/SYNTH-LEASE-1" }),
  R("grc/:name", { id: "grc", path: "/grc/SYNTH-RES-1001" }),
  R("group-quote/:name", { id: "group-quote", path: "/group-quote/SYNTH-GROUP-1" }),
  R("cancelled/:name", { id: "cancelled", path: "/cancelled/SYNTH-RES-1001" }),
  R("trip/:name", { id: "trip", path: "/trip/SYNTH-TRIP-1" }),
  R("guests/:name", { id: "guest-detail", path: "/guests/SYNTH-GUEST-1001" }),
  R("end-of-day/pack/:audit", { id: "end-of-day-pack", path: "/end-of-day/pack/SYNTH-AUDIT-1" }),
  R("end-of-day/:property", { id: "end-of-day-wizard", path: "/end-of-day/SYNTH-DESIGN-A" }),
  R("billing/:name", { id: "folio", path: "/billing/SYNTH-FOLIO-1" }),
  R("receivables/:account", { id: "receivables-account", path: "/receivables/SYNTH-CL-1" }),
  R("banquet/:name", { id: "banquet-function", path: "/banquet/SYNTH-FUNC-1" }),
  R("banquet/:name/:kind", { id: "banquet-document", path: "/banquet/SYNTH-FUNC-1/beo" }),
  R("settings/:section", { id: "settings-section", path: "/settings/general" }),
  R("booking-settings/:section", { id: "booking-settings-section", path: "/booking-settings/profile" }),
  R("allowance-voucher/:name", { id: "allowance-voucher", path: "/allowance-voucher/SYNTH-ALLOW-1" }),
  ...[["night-audit", "/end-of-day"], ["venue-calendar", "/banquet-diary"], ["arrivals", "/in-house"], ["departures", "/in-house"], ["menu", "/menu-items"]].map(([p, to]) => R(p, { note: "redirect to " + to })),
  R("*", { id: "not-found", path: "/synthetic-unknown-route", marker: "Page not found." }),
]

function routeNotes(route, apps) {
  if (route.auth !== "staff" || route.pattern === "*") return route.note || ""
  const target = route.note?.startsWith("redirect to ") ? route.note.slice(12) : route.path.split("?")[0]
  const base = route.pattern.includes(":") ? "/" + route.pattern.split("/:")[0] : target
  const notes = new Set()
  for (const app of apps) for (const { href, ...item } of app.items) {
    item.to ??= href
    if (!item.to || !(item.to === target || item.to === base || (base !== "/" && item.to.startsWith(base + "/") && route.pattern.includes(":")))) continue
    notes.add(app.id + (item.perm ? " · " + item.perm.join(":") : item.roles ? " · " + item.roles.filter((r) => r !== "Administrator").join("/") : ""))
  }
  if (!notes.size) for (const app of apps) if ((app.extraPrefixes || []).some((p) => target.startsWith(p))) notes.add(app.id + " · app gate Property:app_" + app.id.replace(/-/g, "_"))
  return [route.note, [...notes].join("; ") || "no nav entry (direct link)"].filter(Boolean).join(" — ")
}

let vite, browser
const contexts = new Map()
async function pageFor(auth, width) {
  const key = auth + "@" + width
  if (contexts.has(key)) return contexts.get(key)
  const context = await browser.newContext({ viewport: { width, height: width > 600 ? 1000 : 844 }, locale: "en-GB", colorScheme: "light", serviceWorkers: "block", hasTouch: width < 600, isMobile: false })
  await context.addInitScript(() => {
    if (!sessionStorage.getItem("mobile-coverage-seeded")) {
      localStorage.setItem("kamra-lang", "en"); localStorage.setItem("kamra_property", "SYNTH-DESIGN-A"); localStorage.setItem("kamra-theme", "light")
      sessionStorage.setItem("mobile-coverage-seeded", "1")
    }
    window.kamra_site = "synthetic-design.localhost"; window.csrf_token = "synthetic-design-csrf"
  })
  if (typeof context.routeWebSocket === "function") await context.routeWebSocket("**/*", (socket) => socket.close())
  const state = { inflight: 0, errors: [], crashes: [], catchAll: new Set(), external: new Set(), mode: "empty" }
  await context.route("**/*", async (route) => {
    const request = route.request(), url = new URL(request.url())
    if (url.origin !== origin) { state.external.add(url.host); return route.abort() }
    if (url.pathname.startsWith("/socket.io")) return route.abort()
    if (!url.pathname.startsWith("/api/")) return ["GET", "HEAD"].includes(request.method()) ? route.continue() : route.abort()
    if (url.pathname.startsWith("/api/resource/")) {
      const doctype = decodeURIComponent(url.pathname.slice(14).split("/")[0])
      if (request.method() !== "GET") return route.abort()
      if (doctype !== "Reservation") state.catchAll.add("resource:" + doctype)
      return route.fulfill({ contentType: "application/json", body: JSON.stringify({ data: doctype === "Reservation" ? stays : [] }) })
    }
    const method = decodeURIComponent(url.pathname.split("/").at(-1))
    let args = {}; try { args = request.postDataJSON() || {} } catch { /* GET read */ }
    let message
    if (method === "kamra.api.whoami" && auth === "anon") message = { user: "Guest", roles: [], can: null }
    else if (method in fixtures) message = fixtures[method]
    else if (method === "kamra.api.tape_chart") message = tape(args)
    else if (method === "kamra.api.availability_calendar") message = calendar(args)
    else {
      state.catchAll.add(method)
      if (state.mode === "error") return route.fulfill({ status: 417, contentType: "application/json", body: JSON.stringify({ exc_type: "ValidationError", _server_messages: JSON.stringify([JSON.stringify({ message: "Synthetic fixture not available" })]) }) })
      message = state.mode === "array" ? [] : emptyShape(method)
    }
    return route.fulfill({ contentType: "application/json", body: JSON.stringify({ message }) })
  })
  const page = await context.newPage()
  await page.clock.setFixedTime(new Date(DATE + "T08:00:00Z"))
  const mine = (r) => r.url().startsWith(origin)
  page.on("request", (r) => { if (mine(r)) state.inflight++ })
  page.on("requestfinished", (r) => { if (mine(r)) state.inflight-- })
  page.on("requestfailed", (r) => { if (mine(r)) state.inflight-- })
  page.on("pageerror", (e) => state.errors.push(String(e.message || e).split("\n")[0].slice(0, 240)))
  page.on("console", (m) => { if (m.type() === "error" && m.text().includes("[kamra] screen crashed")) state.crashes.push(m.text().split("\n")[0].slice(0, 240)) })
  const entry = { page, state }
  contexts.set(key, entry)
  return entry
}
async function quiet(page, state, max = 12000) {
  const end = Date.now() + max
  for (let calm = 0; Date.now() < end;) {
    await pause(100); calm = state.inflight > 0 ? 0 : calm + 100
    if (calm >= 500) break
  }
  await page.evaluate(async () => {
    await document.fonts.ready
    await Promise.all(document.getAnimations().filter((a) => a.effect?.getTiming().iterations !== Infinity).map((a) => a.finished.catch(() => undefined)))
  }).catch(() => undefined)
}
const measure = (checkFonts) => {
  const root = document.documentElement, width = root.clientWidth
  const skip = new Set(["checkbox", "radio", "file", "hidden", "button", "submit", "reset", "image", "range", "color"])
  const shown = (e) => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width > 2 && r.height > 2 && s.visibility !== "hidden" && s.display !== "none" }
  const describe = (e) => e.tagName.toLowerCase() + (e.type && e.tagName === "INPUT" ? "[" + e.type + "]" : "") + " " + (e.getAttribute("aria-label") || e.getAttribute("name") || e.getAttribute("placeholder") || e.id || String(e.className).slice(0, 80))
  const fonts = !checkFonts ? [] : [...document.querySelectorAll("input, textarea, select")]
    .filter((e) => !(e.tagName === "INPUT" && skip.has(e.type)) && shown(e))
    .map((e) => ({ field: describe(e).trim(), px: parseFloat(getComputedStyle(e).fontSize) })).filter((f) => f.px < 16)
  const exceeds = (e) => e.getBoundingClientRect().right > width + 1
  const clipped = (e) => { for (let p = e.parentElement; p && p !== document.body; p = p.parentElement) if (getComputedStyle(p).overflowX !== "visible" && !exceeds(p)) return true; return false }
  const offenders = [...document.body.querySelectorAll("*")]
    .filter((e) => exceeds(e) && shown(e) && !clipped(e) && !(e.parentElement && e.parentElement !== document.body && exceeds(e.parentElement) && !clipped(e.parentElement)))
    .slice(0, 6).map((e) => describe(e).trim().slice(0, 120) + " right=" + Math.round(e.getBoundingClientRect().right))
  const overflow = offenders.length ? Math.max(...offenders.map((o) => { const m = /right=(-?\d+)/.exec(o); return m ? Number(m[1]) - width : 0 }), 0) : 0
  const viewport = document.querySelector('meta[name="viewport"]')?.getAttribute("content") || ""
  const rootClip = [root, document.body].some((e) => ["hidden", "clip"].includes(getComputedStyle(e).overflowX))
  const text = (document.body.innerText || "").trim()
  return { overflow, offenders, fonts, viewport, rootClip, loading: text === "" || /^Loading…$/.test(text) }
}
const badViewport = (content) => /user-scalable\s*=\s*(no|0)\b/i.test(content) || /maximum-scale\s*=\s*1(\.0*)?(?![\d.])/i.test(content)

async function check(route, width) {
  const first = await attempt(route, width, "empty")
  if (first.status !== "Blocked" || !first.catchAll.length || !first.errors.length) return first
  for (const mode of ["array", "error"]) {
    const retry = await attempt(route, width, mode)
    if (retry.status !== "Blocked") return retry
  }
  return first
}
const MODES = { empty: "safe empty shapes", array: "unmocked methods answered with []", error: "unmocked methods answered with a server error" }
async function attempt(route, width, mode) {
  const { page, state } = await pageFor(route.auth, width)
  state.errors = []; state.crashes = []; state.catchAll = new Set(); state.mode = mode
  let navError = null, markerMissing = false
  try {
    await page.goto(origin + route.path, { waitUntil: "domcontentloaded", timeout: 30000 })
    await quiet(page, state)
    if (route.marker) await page.getByText(route.marker, { exact: false }).first().waitFor({ state: "attached", timeout: 8000 }).catch(() => { markerMissing = true })
    await quiet(page, state, 3000)
  } catch (error) { navError = String(error.message).split("\n")[0] }
  const m = navError ? null : await page.evaluate(measure, width < 640).catch((error) => { navError = String(error.message).split("\n")[0]; return null })
  const catchAll = [...state.catchAll].sort(), errors = [...new Set([...state.errors, ...state.crashes])]
  const fails = [], blocked = []
  if (m) {
    if (m.overflow > 1) fails.push("page overflow " + m.overflow + "px")
    if (m.fonts.length) fails.push(m.fonts.length + " field(s) under 16px")
    if (badViewport(m.viewport)) fails.push("viewport disables zoom: " + m.viewport)
    if (m.rootClip) fails.push("root overflow-x hidden/clip masks overflow")
  }
  const fixtured = catchAll.length === 0
  if (errors.length) (fixtured ? fails : blocked).push((fixtured ? "uncaught error: " : "crashed under catch-all fixture: ") + errors[0])
  if (markerMissing) (fixtured ? fails : blocked).push("fixture marker missing: " + route.marker)
  if (m?.loading) blocked.push("stuck on Loading…")
  if (navError) blocked.push("visit failed: " + navError)
  const status = fails.length ? "Fail" : blocked.length ? "Blocked" : "Pass"
  let shot = null
  if (status === "Fail" || (width === 390 && SHOTS.includes(route.id)) || (width === DESKTOP && status !== "Pass")) {
    shot = path.join(shotDir, route.id + "-" + width + ".png")
    await page.screenshot({ path: shot, fullPage: false }).catch(() => { shot = null })
  }
  state.mode = "empty"
  return { status, fixtureMode: MODES[mode], reasons: [...fails, ...blocked], overflow: m?.overflow ?? null, offenders: m?.offenders ?? [], inputFontFailures: m?.fonts ?? [], errors, catchAll, shot: shot && rel(shot) }
}

async function bookingFocus(routeId) {
  const route = catalog.find((r) => r.id === routeId)
  // Fresh context so a prior ErrorBoundary crash cannot poison booking focus.
  const key = "booking@" + routeId
  contexts.delete(key)
  const context = await browser.newContext({ viewport: { width: 390, height: 844 }, locale: "en-GB", colorScheme: "light", serviceWorkers: "block" })
  await context.addInitScript(() => {
    localStorage.setItem("kamra-lang", "en"); localStorage.setItem("kamra_property", "SYNTH-DESIGN-A"); localStorage.setItem("kamra-theme", "light")
    window.kamra_site = "synthetic-design.localhost"; window.csrf_token = "synthetic-design-csrf"
  })
  if (typeof context.routeWebSocket === "function") await context.routeWebSocket("**/*", (socket) => socket.close())
  const state = { inflight: 0, errors: [], crashes: [], catchAll: new Set(), external: new Set() }
  await context.route("**/*", async (routeReq) => {
    const request = routeReq.request(), url = new URL(request.url())
    if (url.origin !== origin) return routeReq.abort()
    if (url.pathname.startsWith("/socket.io")) return routeReq.abort()
    if (!url.pathname.startsWith("/api/")) return ["GET", "HEAD"].includes(request.method()) ? routeReq.continue() : routeReq.abort()
    if (url.pathname.startsWith("/api/resource/")) return routeReq.fulfill({ contentType: "application/json", body: JSON.stringify({ data: [] }) })
    const method = decodeURIComponent(url.pathname.split("/").at(-1))
    let args = {}; try { args = request.postDataJSON() || {} } catch { /* */ }
    let message
    if (method in fixtures) message = fixtures[method]
    else if (method === "kamra.api.tape_chart") message = tape(args)
    else { state.catchAll.add(method); message = emptyShape(method) }
    return routeReq.fulfill({ contentType: "application/json", body: JSON.stringify({ message }) })
  })
  const page = await context.newPage()
  await page.clock.setFixedTime(new Date(DATE + "T08:00:00Z"))
  page.on("pageerror", (e) => state.errors.push(String(e.message || e).split("\n")[0].slice(0, 240)))
  page.on("console", (m) => { if (m.type() === "error" && m.text().includes("[kamra] screen crashed")) state.crashes.push(m.text().slice(0, 240)) })
  const result = { route: route.path, width: 390, status: "Fail", field: null, px: null, overflow: null, errors: [], shot: null, reason: null }
  try {
    await page.goto(origin + route.path, { waitUntil: "domcontentloaded" }); await quiet(page, state)
    await page.getByRole("button", { name: "Account menu", exact: true }).click()
    await page.getByRole("menuitem", { name: /New booking/i }).click()
    const dialog = page.locator('[role="dialog"][aria-modal="true"]').last()
    await dialog.waitFor({ timeout: 15000 }); await quiet(page, state, 4000)
    const guest = dialog.locator("input, textarea").filter({ hasNot: page.locator('[type="checkbox"], [type="radio"], [type="hidden"], [type="date"], [type="time"]') }).first()
    await guest.waitFor({ state: "visible", timeout: 10000 })
    await guest.click({ timeout: 5000 })
    await pause(300)
    const focused = await guest.evaluate((a) => ({
      field: (a.getAttribute("aria-label") || a.getAttribute("placeholder") || a.name || a.tagName).slice(0, 80),
      px: parseFloat(getComputedStyle(a).fontSize),
      tag: a.tagName,
    }))
    result.field = focused.field; result.px = focused.px
    result.overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
    result.errors = [...state.errors, ...state.crashes].filter((e) => !/\[vite\]|websocket/i.test(e))
    result.status = /^(INPUT|TEXTAREA)$/.test(focused.tag) && focused.px >= 16 && result.overflow <= 1 && !result.errors.length ? "Pass" : "Fail"
    if (result.status === "Fail") result.reason = focused.px < 16 ? "focused field " + focused.px + "px" : result.overflow > 1 ? "overflow " + result.overflow + "px" : (result.errors[0] || "no usable booking field")
  } catch (error) { result.reason = String(error.message).split("\n")[0] }
  const shot = path.join(shotDir, "booking-focus-" + routeId + "-390.png")
  await page.screenshot({ path: shot, fullPage: false }).catch(() => undefined)
  result.shot = rel(shot)
  await context.close()
  return result
}

function matrix(report) {
  const cell = (r) => !r ? "—" : r.status === "Pass" ? "Pass" : r.status + " (" + (r.reasons[0] || "").replace(/\|/g, "\\|").slice(0, 70) + ")"
  const widths = [...MOBILE, DESKTOP]
  const lines = [
    "# Mobile coverage matrix", "",
    `Generated by \`npm run mobile:coverage\` (frontend) on ${report.generated_at} with ${report.browser}. Synthetic fixtures only; Chromium viewport emulation, not hardware devices.`, "",
    `Routes: ${report.summary.routes} (App.tsx patterns covered: ${report.summary.patterns}, missing: ${report.missingRoutes.length}). Visits: ${report.summary.visits} — Pass ${report.summary.pass}, Fail ${report.summary.fail}, Blocked ${report.summary.blocked}.`, "",
    "Checks per visit: page-level overflow (`scrollWidth - clientWidth <= 1`), uncaught page errors / screen crashes, visible text fields ≥ 16px (mobile widths), viewport meta keeps zoom, root not `overflow-x: hidden`. Desktop (1440) runs only for key routes and skips the 16px field rule.", "",
    "Fixture: `rich` = route-specific synthetic data with a marker; `catch-all (n)` = screen rendered with safe empty shapes for n unmocked methods; `catch-all [] (n)` / `catch-all error (n)` = empty shapes crashed the screen, so the unmocked methods answered with `[]` or a server error and that state was checked instead; `fixtured` = every call it made was mocked. Blocked = the screen still crashed or could not render without a dedicated fixture.", "",
    "| Route | Path | Fixture | Access (module · perm/roles) | " + widths.join(" | ") + " |",
    "| --- | --- | --- | --- | " + widths.map(() => "---").join(" | ") + " |",
  ]
  for (const r of report.routes) {
    const n = Math.max(0, ...Object.values(r.results).map((x) => x.catchAll.length))
    lines.push(`| ${r.id} | \`${r.path}\` | ${r.marker ? "rich" : n ? "catch-all" + ({ [MODES.array]: " []", [MODES.error]: " error" }[Object.values(r.results).find((x) => x.fixtureMode !== MODES.empty)?.fixtureMode] || "") + " (" + n + ")" : "fixtured"} | ${r.notes.replace(/\|/g, "\\|")} | ` + widths.map((w) => cell(r.results[w])).join(" | ") + " |")
  }
  lines.push("", "## Booking dialog focus (390)", "", "| Route | Status | Focused field | Font px | Overflow | Evidence |", "| --- | --- | --- | --- | --- | --- |")
  for (const b of report.booking) lines.push(`| \`${b.route}\` | ${b.status}${b.reason ? " (" + b.reason + ")" : ""} | ${b.field ?? "—"} | ${b.px ?? "—"} | ${b.overflow ?? "—"} | [shot](${path.relative(outDir, path.join(repo, b.shot))}) |`)
  const bad = report.routes.flatMap((r) => Object.entries(r.results).filter(([, x]) => x.status !== "Pass").map(([w, x]) => ({ r, w, x })))
  lines.push("", "## Fail / Blocked details", "")
  if (!bad.length) lines.push("None.")
  for (const { r, w, x } of bad) {
    lines.push(`- **${x.status}** \`${r.path}\` @ ${w}: ${x.reasons.join("; ")}` + (x.shot ? ` — [shot](${path.relative(outDir, path.join(repo, x.shot))})` : ""))
    if (x.offenders.length) lines.push("  - overflow from: " + x.offenders.map((o) => "`" + o.replace(/`/g, "'") + "`").join(", "))
    if (x.inputFontFailures.length) lines.push("  - fields: " + x.inputFontFailures.map((f) => "`" + f.field.replace(/`/g, "'") + "` " + f.px + "px").join(", "))
    if (x.catchAll.length) lines.push("  - catch-all methods: " + x.catchAll.slice(0, 8).map((c) => "`" + c + "`").join(", "))
  }
  if (report.missingRoutes.length) lines.push("", "## App.tsx routes missing from the catalog", "", ...report.missingRoutes.map((p) => "- `" + p + "`"))
  lines.push("", "## Evidence screenshots", "", ...report.shots.map((s) => `- [${path.basename(s)}](${path.relative(outDir, path.join(repo, s))})`), "")
  return lines.join("\n")
}

try {
  const appSource = readFileSync(path.join(frontend, "src/App.tsx"), "utf8")
  const patterns = [...appSource.matchAll(/<Route\s+(?:index\b|path="([^"]+)")/g)].map((m) => m[1] ?? "")
  const missingRoutes = patterns.filter((p) => !catalog.some((r) => r.pattern === p))
  vite = await createServer({ root: frontend, configFile: path.join(frontend, "vite.config.ts"), logLevel: "error", server: { host: "127.0.0.1", port, strictPort: true, hmr: false } })
  await vite.listen()
  browser = await chromium.launch({ headless: true, args: ["--no-sandbox", "--disable-dev-shm-usage"] })
  mkdirSync(shotDir, { recursive: true })
  if (!onlyRoute) for (const f of readdirSync(shotDir)) if (f.endsWith(".png")) rmSync(path.join(shotDir, f))
  const probe = await pageFor("staff", DESKTOP)
  await probe.page.goto(origin + "/"); await quiet(probe.page, probe.state)
  const apps = await probe.page.evaluate(async () => {
    const { APPS } = await import("/src/lib/apps.ts")
    return APPS.map((a) => ({ id: a.id, roles: a.roles, extraPrefixes: a.extraPrefixes, items: a.items.map((i) => ({ to: i.to, href: i.href, roles: i.roles, perm: i.perm })) }))
  })
  const selected = onlyRoute ? catalog.filter((r) => r.path === onlyRoute || r.pattern === onlyRoute.replace(/^\//, "")) : catalog
  const results = new Map(selected.map((r) => [r.id, {}]))
  await Promise.all([...MOBILE, DESKTOP].map(async (width) => {
    for (const route of selected) {
      if (width === DESKTOP && !DESKTOP_ROUTES.includes(route.id) && !onlyRoute) continue
      results.get(route.id)[width] = await check(route, width)
    }
    console.log("mobile-coverage: " + width + " done")
  }))
  const booking = onlyRoute && process.env.MOBILE_COVERAGE_BOOKING !== "1" ? [] : [await bookingFocus("today"), await bookingFocus("tape")]
  const routes = selected.map((r) => ({ id: r.id, pattern: r.pattern, path: r.path, auth: r.auth, marker: r.marker || null, notes: routeNotes(r, apps), results: results.get(r.id) }))
  const visits = routes.flatMap((r) => Object.values(r.results))
  const count = (s) => visits.filter((v) => v.status === s).length
  const shots = [...new Set([...visits.map((v) => v.shot), ...booking.map((b) => b.shot)].filter(Boolean))].sort()
  const report = {
    generated_at: new Date().toISOString(), browser: "Chromium " + browser.version(), widths: MOBILE, desktop: { width: DESKTOP, routes: DESKTOP_ROUTES },
    summary: { routes: routes.length, patterns: patterns.length - missingRoutes.length, visits: visits.length, pass: count("Pass"), fail: count("Fail") + booking.filter((b) => b.status === "Fail").length + missingRoutes.length, blocked: count("Blocked") },
    missingRoutes, booking, shots, routes,
    blockedExternal: [...new Set([...contexts.values()].flatMap((c) => [...c.state.external]))],
  }
  if (!onlyRoute) {
    writeFileSync(path.join(outDir, "results.json"), JSON.stringify(report, null, 2) + "\n")
    writeFileSync(path.join(outDir, "MATRIX.md"), matrix(report))
  }
  for (const r of routes) for (const [w, x] of Object.entries(r.results)) if (x.status !== "Pass") console.log(`  ${x.status.padEnd(7)} ${r.path} @${w}: ${x.reasons.join("; ")}${x.offenders.length ? " <- " + x.offenders.join(" | ") : ""}`)
  for (const b of booking) console.log(`  booking ${b.route} @390: ${b.status} ${b.field ?? ""} ${b.px ?? ""}px ${b.reason ?? ""}`)
  for (const p of missingRoutes) console.log("  Fail    App.tsx route missing from catalog: " + p)
  const s = report.summary
  console.log(`mobile-coverage: ${s.routes} routes, ${s.visits} visits — Pass ${s.pass}, Fail ${s.fail}, Blocked ${s.blocked}` + (onlyRoute ? "" : "; wrote " + rel(path.join(outDir, "MATRIX.md"))))
  if (s.fail) process.exitCode = 1
} finally {
  if (browser) await browser.close()
  if (vite) await vite.close()
}
