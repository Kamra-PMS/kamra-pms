/*  The Kamra app suite. One PMS, several apps - like a workspace suite:
    Front Desk is where the day happens; Housekeeping, Operations, Events,
    Revenue, Finance and Admin are their own rooms. Each is a section of the
    side menu, and the /apps launcher shows them all; Search (Ctrl/Cmd+K) jumps
    anywhere and the sidebar follows.

    Every app is open and included - Kamra is fully open source. */

import {
  TrendingUp,
  DoorClosed,
  AlarmClock,
  ArrowLeftRight,
  BadgeCheck,
  Banknote,
  BarChart3,
  BedDouble,
  BookOpen,
  Boxes,
  Briefcase,
  Building2,
  Calculator,
  CalendarClock,
  CalendarCog,
  CalendarDays,
  CalendarOff,
  CalendarRange,
  CalendarSync,
  Camera,
  Carrot,
  ChartGantt,
  ChartLine,
  ClipboardCheck,
  ClipboardList,
  Code2,
  Coins,
  Compass,
  ConciergeBell,
  CreditCard,
  DoorOpen,
  Dumbbell,
  ExternalLink,
  Eye,
  FileSpreadsheet,
  FileUp,
  Globe,
  HandCoins,
  Hash,
  HeartPulse,
  HelpCircle,
  History,
  Home,
  House,
  Hotel,
  Hourglass,
  Inbox,
  KeyRound,
  Landmark,
  Layers,
  LayoutDashboard,
  Link2,
  ListChecks,
  ListOrdered,
  ListTodo,
  Lock,
  Luggage,
  MessageCircle,
  MoonStar,
  Network,
  NotebookPen,
  Package,
  PackageSearch,
  PartyPopper,
  Phone,
  PhoneCall,
  PhoneIncoming,
  PhoneOutgoing,
  PiggyBank,
  Plus,
  Printer,
  Receipt,
  Scale,
  ScrollText,
  Search,
  Shapes,
  Share2,
  ShieldCheck,
  Shirt,
  Siren,
  Smartphone,
  MessagesSquare,
  SprayCan,
  Store,
  Sun,
  Tags,
  Ticket,
  TicketPercent,
  Timer,
  Tv,
  UserCog,
  Users,
  UtensilsCrossed,
  Wallet,
  Wifi,
  BadgePercent,
  BookMarked,
  Building,
  CalendarHeart,
  FileCheck,
  Gift,
  Handshake,
  LayoutGrid,
  Library,
  PanelsTopLeft,
  Rocket,
  Server,
  Vault,
  Wrench,
  Settings as SettingsIcon,
} from "lucide-react"
import { useEffect, useState } from "react"

import { call } from "./api"

import { hasPerm, type Can } from "./can"

/** "Night audit" is what most hotels call End of Day; EOD is what they type. */
const EOD_KEYWORDS = ["End of day", "EOD", "Close the day", "Roll the date"]

/** Shared tile treatment for switcher and launcher. One quiet system, not a rainbow. */
export const APP_TILE =
  "border border-zinc-200 bg-zinc-50 text-zinc-700"

export interface AppNavItem {
  to?: string
  href?: string // external (Frappe Desk, HK mobile app) - opens a new tab
  label: string
  icon: React.ComponentType<{ className?: string; strokeWidth?: number }>
  roles?: string[] // per-item gate on top of the app's gate (fallback when `perm` is set)
  /** [doctype, permission type] that shows this item (Role Permission Manager) */
  perm?: [string, string]
  /** Active only on its own path, not on the paths under it (an app's home page whose other pages share its prefix). */
  end?: boolean
  /** Sidebar section label within an app (e.g. Cashier / Billing / Books). */
  group?: string
  /** Other words search (Ctrl/Cmd+K) finds this page by. */
  keywords?: string[]
}

export interface AppDef {
  id: string
  name: string
  icon: React.ComponentType<{ className?: string; strokeWidth?: number }>
  /** @deprecated kept for callers; all apps share APP_TILE */
  tint: string
  description: string
  /** fallback only: the app shows when the user holds Property: app_<id>
   *  (Role Permission Manager); these were its defaults */
  roles: string[]
  items: AppNavItem[]
  /** extra route prefixes that belong to this app (detail pages etc.) */
  extraPrefixes?: string[]
  /** Shown even when the property's module list does not name this app.
   *  Unit owners are not a module a hotel turns off. */
  always?: boolean
}

/** The icon of each folding group of a module's pages (AppNavItem.group). */
export const GROUP_ICONS: Record<string, AppNavItem["icon"]> = {
  "Room views": LayoutGrid,
  "Groups and activities": CalendarHeart,
  "Several properties": Building,
  "Menu and stock": BookMarked,
  Setup: Wrench,
  Rates: BadgePercent,
  Offers: Gift,
  "Channels and partners": Handshake,
  Cashier: Vault,
  "Bills and audit": FileCheck,
  Books: Library,
  "Booking page": PanelsTopLeft,
  "Rooms and floors": Building,
  "Getting started": Rocket,
  System: Server,
}

const DESK = import.meta.env.PROD ? "" : "http://localhost:8000"

export const APPS: AppDef[] = [
  {
    id: "front-desk",
    name: "Front Desk",
    icon: Building2,
    tint: APP_TILE,
    description: "Arrivals, departures, bookings and guests - the day's work.",
    roles: ["Front Desk", "Night Auditor", "Hotel Admin", "System Manager", "Administrator"],
    items: [
      { to: "/", label: "Today", icon: Home },
      { to: "/assistant", label: "Kamra Agent", icon: MessagesSquare,
        keywords: ["AI", "Assistant", "Copilot", "Ask"] },
      { to: "/in-house", label: "In House", icon: BedDouble,
        keywords: ["Arrivals", "Departures", "In-house guests", "Who is in", "Due out"] },
      { to: "/reservations", label: "Reservations", icon: ClipboardList },
      { to: "/enquiries", label: "Enquiries", icon: PhoneIncoming, perm: ["Room Enquiry", "read"],
        keywords: ["Enquiry", "Inquiry", "Leads", "Call back", "Not booked yet"] },
      { to: "/calendar", label: "Calendar", icon: CalendarDays , perm: ["Room", "view_tape"] },
      { to: "/guests", label: "Guests", icon: Users, perm: ["Guest", "handle_guests"],
        keywords: ["Guest History", "Guest profiles", "Past guests"] },
      { to: "/billing", label: "Billing", icon: Receipt,
        keywords: ["Folios", "Bills", "Invoices"] },
      { to: "/end-of-day", label: "Night Audit", icon: MoonStar,
        keywords: EOD_KEYWORDS },
      { to: "/reports", label: "Reports", icon: ChartLine },
      { to: "/tape", label: "Tape Chart", icon: ChartGantt, group: "Room views", perm: ["Room", "view_tape"] },
      { to: "/room-board", label: "Room Board", icon: DoorOpen, group: "Room views",
        keywords: ["Rooms", "Room status", "Out of order", "Room history"] },
      { to: "/room-blocks", label: "Room Blocks", icon: Lock, group: "Room views" , perm: ["Room Block", "manage_blocks"] },
      // the hotel at a glance on the desk's screen or a TV; opens full screen
      { href: "/kamra/status-wall", label: "Status Wall", icon: Tv, group: "Room views",
        perm: ["Room", "view_board"],
        keywords: ["Hotel status", "TV", "Wall screen", "Live board"] },
      { to: "/groups", label: "Groups & Blocks", icon: Luggage, group: "Groups and activities", perm: ["Group Booking", "book_group"],
        keywords: ["Group Booking", "Group bookings", "Rooming list", "Blocks"] },
      { to: "/recreation", label: "Recreation", icon: Dumbbell, group: "Groups and activities",
        keywords: ["Gym", "Pool", "Spa", "Membership", "Walk-in"] },
      { to: "/experience-desk", label: "Experience bookings", icon: Compass, group: "Groups and activities",
        perm: ["Experience Booking", "read"],
        keywords: ["Experiences", "Tours", "Excursions", "Classes", "Activities", "Sessions"] },
      { to: "/crs", label: "Central Reservations", icon: Search, group: "Several properties" , perm: ["Itinerary", "view_trips"] },
      { to: "/all-properties", label: "All properties", icon: Hotel, group: "Several properties", perm: ["Unit Owner", "read"],
        roles: ["Hotel Admin", "System Manager", "Administrator"],
        keywords: ["Owner", "Portfolio", "Arrivals", "Reservations"] },
      { to: "/settings/front-desk", label: "Settings", icon: SettingsIcon,
        roles: ["Hotel Admin", "System Manager", "Administrator"] },
    ],
    extraPrefixes: ["/grc", "/cancelled", "/agents"],
  },
  {
    id: "housekeeping",
    name: "Housekeeping",
    icon: ClipboardCheck,
    tint: APP_TILE,
    description: "Room status board, tasks, lost & found, and the phone app.",
    roles: [
      "Housekeeping", "Housekeeping Supervisor", "Front Desk", "Hotel Admin",
      "System Manager", "Administrator",
    ],
    items: [
      // the board is oversight - supervisors and the desk; attendants work
      // from their task list and the phone app
      { to: "/housekeeping-board", label: "Housekeeping Board", icon: SprayCan,
        perm: ["Room", "view_board"],
        keywords: ["Room status", "Dirty rooms", "Assign rooms", "HK board"],
        roles: ["Housekeeping Supervisor", "Front Desk", "Hotel Admin",
                "System Manager", "Administrator"] },
      { to: "/room-board", label: "Room Board", icon: DoorOpen,
        perm: ["Room", "view_board"],
        roles: ["Housekeeping Supervisor", "Front Desk", "Hotel Admin",
                "System Manager", "Administrator"],
        keywords: ["Rooms", "Room history", "Who cleaned", "Room insights"] },
      { to: "/housekeeping", label: "Tasks", icon: ListChecks },
      { to: "/cleaning-checklists", label: "Cleaning Checklists", icon: ClipboardCheck,
        roles: ["Housekeeping Supervisor", "Hotel Admin", "System Manager", "Administrator"],
        keywords: ["Checklist", "Cleaning steps", "Room type checklist", "Inspection"] },
      // the admin's list per room: housekeeping views it and ticks a room once
      // a guest has checked in; only Admin > Room Assets changes it
      { to: "/hk-room-assets", label: "Room Assets", icon: Boxes,
        perm: ["Housekeeping Task", "do_housekeeping"],
        keywords: ["Room items", "Check room items", "Missing items", "Asset check"] },
      { to: "/laundry", label: "Laundry", icon: Shirt },
      { to: "/lost-found", label: "Lost & Found", icon: PackageSearch },
      { to: "/reports", label: "Reports", icon: ChartLine },
      { href: "/kamra/hk", label: "Phone App", icon: Smartphone },
      // the hotel at a glance on a back-office TV; opens full screen
      { href: "/kamra/status-wall", label: "Status Wall", icon: Tv,
        perm: ["Room", "view_board"],
        keywords: ["Hotel status", "TV", "Wall screen", "Live board"],
        roles: ["Housekeeping Supervisor", "Front Desk", "Hotel Admin",
                "System Manager", "Administrator"] },
      { to: "/settings/housekeeping", label: "Settings", icon: SettingsIcon,
        roles: ["Housekeeping Supervisor", "Hotel Admin", "System Manager", "Administrator"] },
    ],
  },
  {
    id: "operations",
    name: "Operations",
    icon: ListTodo,
    tint: APP_TILE,
    description: "Guest requests and ops workflows.",
    roles: ["Front Desk", "Hotel Admin", "System Manager", "Administrator"],
    items: [
      { to: "/tickets", label: "Guest Requests (Tickets)", icon: Ticket, keywords: ["tickets", "service ticket", "complaint", "sla", "request"] },
      { to: "/whatsapp", label: "WhatsApp", icon: MessageCircle },
      { href: "/kamra/status-wall", label: "Status Wall", icon: Tv,
        perm: ["Room", "view_board"] },
      { to: "/channel-inbox", label: "Channel inbox", icon: Inbox, keywords: ["reviews", "OTA messages", "Booking.com messages", "Airbnb messages", "guest reviews"] },
      { to: "/channels", label: "Channels", icon: PhoneCall,
        roles: ["Hotel Admin", "System Manager", "Administrator"] },
      { to: "/reports", label: "Reports", icon: ChartLine },
      { to: "/settings/operations", label: "Settings", icon: SettingsIcon,
        roles: ["Hotel Admin", "System Manager", "Administrator"] },
    ],
    extraPrefixes: ["/ops-sla"],
  },
  {
    id: "phones",
    name: "Phones",
    icon: Phone,
    tint: APP_TILE,
    description: "Room phones, wake-up calls, call charges and emergency calls.",
    roles: ["Front Desk", "Night Auditor", "Finance", "Hotel Admin", "System Manager", "Administrator"],
    items: [
      { to: "/phones", label: "Phone board", icon: Phone, perm: ["Phone Extension", "view_phones"], end: true,
        roles: ["Front Desk", "Night Auditor", "Hotel Admin", "System Manager", "Administrator"],
        keywords: ["Room phones", "Do not disturb", "DND", "Message waiting", "Call permission", "Telephone"] },
      { to: "/phones/wakeups", label: "Wake-up calls", icon: AlarmClock, perm: ["Phone Extension", "view_phones"],
        roles: ["Front Desk", "Night Auditor", "Hotel Admin", "System Manager", "Administrator"],
        keywords: ["Alarm", "Wake up", "Wakeup", "Morning call"] },
      { to: "/phones/calls", label: "Calls and charges", icon: PhoneOutgoing, perm: ["Phone Call", "view_calls"],
        roles: ["Front Desk", "Night Auditor", "Finance", "Hotel Admin", "System Manager", "Administrator"],
        keywords: ["Call log", "Call charges", "Telephone charges", "Call accounting", "Waive"] },
      { to: "/phones/rates", label: "Call rates", icon: Calculator, perm: ["Phone Rate", "manage_rates"],
        roles: ["Finance", "Hotel Admin", "System Manager", "Administrator"],
        keywords: ["Phone rates", "Call prices", "Tariff", "Test a number"] },
      { to: "/phones/extensions", label: "Extensions", icon: Hash, perm: ["Phone Extension", "view_phones"],
        roles: ["Front Desk", "Night Auditor", "Hotel Admin", "System Manager", "Administrator"],
        keywords: ["Phone numbers", "Departments", "SIP", "Room extensions"] },
      { to: "/phones/emergency", label: "Emergency calls", icon: Siren, perm: ["Phone Emergency Call", "view_emergencies"],
        roles: ["Front Desk", "Night Auditor", "Hotel Admin", "System Manager", "Administrator"],
        keywords: ["Emergency", "Emergency number", "Alert", "Acknowledge"] },
      { to: "/phones/system", label: "Phone system", icon: Network, perm: ["Phone Extension", "manage_phones"],
        roles: ["Hotel Admin", "System Manager", "Administrator"],
        keywords: ["PBX", "Asterisk", "Connection", "Resync", "Test connection"] },
      { to: "/settings/phones", label: "Settings", icon: SettingsIcon,
        roles: ["Hotel Admin", "System Manager", "Administrator"] },
    ],
  },
  {
    id: "fnb",
    name: "F&B",
    icon: UtensilsCrossed,
    tint: APP_TILE,
    description: "Restaurant POS, kitchen display, the menu and kitchen stock.",
    roles: ["Front Desk", "Finance", "F&B Manager", "Hotel Admin", "System Manager", "Administrator"],
    items: [
      { to: "/pos", label: "Restaurant POS", icon: UtensilsCrossed },
      { to: "/kitchen", label: "Kitchen Display", icon: ConciergeBell },
      { to: "/pos-dashboard", label: "F&B Dashboard", icon: TrendingUp },
      { to: "/reports", label: "Reports", icon: ChartLine },
      { to: "/menu-items", label: "Menu", icon: BookOpen, group: "Menu and stock" },
      { to: "/ingredients", label: "Ingredients", icon: Carrot, group: "Menu and stock",
        keywords: ["Store cupboard", "UOM", "Recipes", "Stock"] },
      { to: "/inventory", label: "Kitchen Inventory", icon: Boxes, group: "Menu and stock" },
      { to: "/outlets", label: "Outlets", icon: Store, group: "Setup" },
      { to: "/printers", label: "Printers", icon: Printer, group: "Setup",
        keywords: ["Kitchen printers", "KOT", "Print station", "Thermal"] },
      { to: "/settings/fnb", label: "Settings", icon: SettingsIcon, group: "Setup",
        roles: ["Finance", "F&B Manager", "Hotel Admin", "System Manager", "Administrator"] },
    ],
  },
  {
    id: "events",
    name: "Banquets & Groups",
    icon: CalendarRange,
    tint: APP_TILE,
    description:
      "Function prospecting, quotations and event orders - plus room blocks and pickup.",
    roles: ["Front Desk", "Revenue Manager", "Hotel Admin", "System Manager", "Administrator"],
    items: [
      { to: "/banquet", label: "Banquets", icon: PartyPopper },
      { to: "/banquet-month", label: "Month Availability", icon: CalendarRange },
      { to: "/banquet-diary", label: "Function Diary", icon: NotebookPen },
      { to: "/banquet-registers", label: "Registers", icon: ScrollText },
      { to: "/banquet-catalogue", label: "Menus & Services", icon: UtensilsCrossed },
      { to: "/events", label: "All Functions", icon: ListChecks, perm: ["Venue", "read"] },
      { to: "/groups", label: "Groups & Blocks", icon: Luggage },
      { to: "/venues", label: "Halls & Venues", icon: Landmark, perm: ["Venue", "read"] },
      { to: "/settings/events", label: "Settings", icon: SettingsIcon,
        roles: ["Revenue Manager", "Hotel Admin", "System Manager", "Administrator"] },
    ],
    extraPrefixes: ["/banquet"],
  },
  {
    id: "revenue",
    name: "Revenue",
    icon: BarChart3,
    tint: APP_TILE,
    description: "Rates, seasons, offers and the partners who sell you.",
    roles: ["Revenue Manager", "Hotel Admin", "System Manager", "Administrator"],
    items: [
      { to: "/dashboard", label: "Dashboard", icon: LayoutDashboard,
        keywords: ["Revenue Dashboard", "KPIs", "ADR", "RevPAR", "Portfolio"] },
      { to: "/owner", label: "Owner view", icon: Eye,
        keywords: ["Phone", "Mobile", "Owner", "Flash", "MTD"] },
      { to: "/reports", label: "Reports", icon: ChartLine },
      // Rates
      { to: "/rate-calendar", label: "Rate Calendar", icon: CalendarCog, group: "Rates",
        keywords: ["bar", "best available rate", "base rate", "rack rate", "tariff", "pricing", "price by date"] },
      { to: "/rate-plans", label: "Rate Plans", icon: Tags, group: "Rates" },
      { to: "/seasons", label: "Seasons", icon: Sun, group: "Rates" },
      { to: "/rate-restrictions", label: "Stay restrictions", icon: CalendarOff, group: "Rates",
        keywords: ["min stay", "max stay", "closed to arrival", "CTA", "CTD", "stop sell", "restriction", "LOS"] },
      { to: "/guardrails", label: "Guardrails", icon: ShieldCheck, group: "Rates" },
      // also in Admin: Room Types hold the base rates revenue works from
      { to: "/room-types", label: "Room Types", icon: Shapes, group: "Rates" },
      { to: "/meal-plans", label: "Meal Plans", icon: UtensilsCrossed, group: "Rates" },
      // Offers
      { to: "/packages", label: "Packages", icon: Package, group: "Offers",
        keywords: ["holiday package", "pacote", "carnaval", "reveillon", "special offer", "feriado", "closed package"] },
      { to: "/vouchers", label: "Vouchers", icon: TicketPercent, group: "Offers" },
      { to: "/long-stay", label: "Long-stay Discounts", icon: Hourglass, group: "Offers",
        keywords: ["length of stay", "LOS", "weekly", "monthly", "extended stay"] },
      { to: "/booking-window", label: "Early-bird and last-minute", icon: AlarmClock, group: "Offers",
        keywords: ["early bird", "last minute", "advance purchase", "promotion", "lead time"] },
      { to: "/experiences", label: "Experiences", icon: Compass, group: "Offers" },
      // Channels and partners
      { to: "/channel-manager", label: "Channel Manager", icon: Share2, group: "Channels and partners" },
      { to: "/ota-mappings", label: "OTA Room Mappings", icon: Link2, group: "Channels and partners" },
      { to: "/travel-agents", label: "Travel Agents", icon: Briefcase, group: "Channels and partners" },
      { to: "/companies", label: "Companies", icon: Building2, group: "Channels and partners",
        keywords: ["Accounts Receivable", "Corporate accounts", "Credit", "AR"] },
      // Setup
      { to: "/settings/revenue", label: "Settings", icon: SettingsIcon,
        roles: ["Revenue Manager", "Hotel Admin", "System Manager", "Administrator"] },
    ],
    extraPrefixes: ["/revenue-reports"],
  },
  {
    id: "finance",
    name: "Finance",
    icon: Landmark,
    tint: APP_TILE,
    description: "Cashier till, folios, ledgers, night audit and books export.",
    roles: [
      "Finance", "Front Desk", "Night Auditor", "Hotel Admin", "System Manager",
      "Administrator",
    ],
    items: [
      // Cashier
      { to: "/cashier", label: "My Till", icon: Wallet, group: "Cashier", end: true },
      { to: "/cashier/board", label: "All Tills", icon: Store, group: "Cashier" },
      { to: "/cashier/sessions", label: "Sessions", icon: Timer, group: "Cashier" },
      { to: "/cashier/petty-cash", label: "Petty Cash", icon: Banknote, group: "Cashier" },
      { to: "/shifts", label: "Shift Handover", icon: ArrowLeftRight, group: "Cashier" },
      { to: "/cashier/fx", label: "Currency Desk", icon: Coins, group: "Cashier",
        perm: ["Exchange Rate", "use_currency_desk"] },
      // Billing
      { to: "/end-of-day", label: "Night Audit", icon: MoonStar, group: "Bills and audit",
        keywords: EOD_KEYWORDS },
      { to: "/billing", label: "Billing", icon: Receipt, group: "Bills and audit" },
      { to: "/folio-history", label: "Folio History", icon: History, group: "Bills and audit" },
      { to: "/allowances", label: "Allowances to approve", icon: BadgeCheck, group: "Bills and audit",
        perm: ["Folio", "bill"],
        keywords: ["Allowance approval", "Write-off", "Manager approval"] },
      // Books
      { to: "/receivables", label: "Receivables", icon: PiggyBank, group: "Books",
        perm: ["City Ledger Account", "view_account"],
        keywords: ["AR", "Accounts receivable", "City ledger", "Direct bill", "Company invoice"] },
      { to: "/ledgers", label: "Ledgers", icon: BookOpen, group: "Books",
        keywords: ["Books check", "Trial balance", "Journal", "Reconciliation"] },
      { to: "/payables", label: "Payables", icon: HandCoins, group: "Books",
        keywords: ["Accounts payable", "Vendors", "Suppliers", "Supplier bills"],
        roles: ["Finance", "Hotel Admin", "System Manager", "Administrator"] },
      { to: "/cash-forecast", label: "Cash outlook", icon: CalendarClock, group: "Books",
        keywords: ["Cash flow", "Working capital", "Cash forecast", "Next 5 days"],
        roles: ["Finance", "Hotel Admin", "System Manager", "Administrator"] },
      { to: "/profit-and-loss", label: "Profit and loss", icon: Scale, group: "Books",
        keywords: ["P&L", "Balance sheet", "Expenses"],
        roles: ["Finance", "Hotel Admin", "System Manager", "Administrator"] },
      { to: "/transaction-codes", label: "Transaction Codes", icon: Hash, group: "Books",
        keywords: ["Txn codes", "Revenue group", "Chart of accounts"],
        roles: ["Finance", "Hotel Admin", "System Manager", "Administrator"] },
      { to: "/reason-codes", label: "Reason Codes", icon: ListOrdered, group: "Books",
        keywords: ["Void reason", "Refund reason", "Allowance"],
        roles: ["Finance", "Hotel Admin", "System Manager", "Administrator"] },
      { to: "/owner", label: "Owner view", icon: Eye,
        keywords: ["Phone", "Mobile", "Owner", "Flash", "MTD"],
        roles: ["Finance", "Night Auditor", "Hotel Admin", "System Manager", "Administrator"] },
      { to: "/reports", label: "Reports", icon: ChartLine },
      { to: "/accounting-export", label: "Accounting Export", icon: FileSpreadsheet, group: "Books",
        perm: ["Folio Ledger Entry", "export_books"] },
      { to: "/settings/finance", label: "Settings", icon: SettingsIcon,
        roles: ["Finance", "Hotel Admin", "System Manager", "Administrator"] },
    ],
    extraPrefixes: [
      "/billing/", "/cashier/", "/ledgers", "/receivables", "/folio-history",
      "/end-of-day", "/night-audit", "/reason-codes", "/transaction-codes",
      "/voids-allowances", "/balance-sheet", "/allowances",
    ],
  },
  {
    id: "booking-engine",
    name: "Booking Engine",
    icon: Globe,
    tint: APP_TILE,
    description: "Manage direct booking setup, property profile, photo gallery, FAQs, and SEO rules.",
    roles: ["Revenue Manager", "Hotel Admin", "System Manager", "Administrator"],
    items: [
      { to: "/booking-settings/links", label: "Booking links", icon: Link2 },
      { to: "/booking-settings/payments", label: "Payments", icon: CreditCard },
      { to: "/booking-settings/policies", label: "Policies", icon: ScrollText },
      { to: "/booking-settings/profile", label: "Hotel Profile", icon: Hotel, group: "Booking page" },
      { to: "/booking-settings/photos", label: "Photos", icon: Camera, group: "Booking page" },
      { to: "/booking-settings/amenities", label: "Amenities", icon: Wifi, group: "Booking page" },
      { to: "/booking-settings/faq", label: "FAQ", icon: HelpCircle, group: "Booking page" },
      { to: "/booking-settings/seo", label: "SEO", icon: Search, group: "Booking page" },
      { to: "/ical-sync", label: "Calendar sync (iCal)", icon: CalendarSync,
        keywords: ["iCal", "Airbnb", "Vrbo", "Booking.com", "ics", "calendar link", "sync calendar", "vacation rental"] },
      { to: "/settings/booking-engine", label: "Settings", icon: SettingsIcon,
        roles: ["Revenue Manager", "Hotel Admin", "System Manager", "Administrator"] },
    ],
    extraPrefixes: ["/booking-settings"],
  },
  {
    id: "admin",
    name: "Admin",
    icon: SettingsIcon,
    tint: APP_TILE,
    description: "Settings, staff and access, rooms, audit and the Marketplace.",
    roles: ["Hotel Admin", "System Manager", "Administrator"],
    // every other settings page belongs here unless a module app claims it
    extraPrefixes: ["/settings"],
    items: [
      { to: "/settings/general", label: "Settings", icon: SettingsIcon },
      { to: "/settings/staff", label: "Staff & Access", icon: UserCog },
      { to: "/activity", label: "Activity Log", icon: ScrollText },
      { to: "/marketplace", label: "Marketplace", icon: Store },
      // the setup trio, in the order you set a property up
      { to: "/floors", label: "Floors", icon: Layers, group: "Rooms and floors",
        keywords: ["Floor order", "Storeys", "Levels"] },
      { to: "/room-types", label: "Room Types", icon: Shapes, group: "Rooms and floors" },
      { to: "/rooms", label: "Rooms", icon: DoorClosed, group: "Rooms and floors",
        keywords: ["Add rooms", "Room setup", "Floors", "Room numbers"] },
      { to: "/room-assets", label: "Room Assets", icon: Boxes, group: "Rooms and floors",
        perm: ["Property", "configure"],
        keywords: ["Room inventory", "Room items", "Asset count", "Missing items", "Checklist"] },
      { to: "/unit-owners", label: "Unit owners", icon: KeyRound, group: "Rooms and floors",
        keywords: ["Owner", "Landlord", "Owner login", "Owner portal"] },
      { to: "/finish-setup", label: "Finish setup", icon: ListChecks, group: "Getting started", keywords: ["onboarding", "checklist", "getting started", "setup wizard"] },
      {
        to: "/go-live",
        label: "Go-live Import",
        icon: FileUp, group: "Getting started",
      },
      {
        to: "/setup",
        label: "New Property",
        icon: Plus, group: "Getting started",
        roles: ["System Manager", "Administrator"],
      },
      { to: "/health", label: "System Health", icon: HeartPulse, group: "System" },
      {
        to: "/developers",
        label: "Developers",
        icon: Code2, group: "System",
        roles: ["System Manager", "Administrator"],
      },
      {
        href: `${DESK}/app/build`,
        label: "Frappe Desk",
        icon: ExternalLink, group: "System",
        roles: ["Administrator", "System Manager"],
      },
    ],
  },
  {
    id: "unit-owners",
    name: "My units",
    icon: House,
    tint: APP_TILE,
    description: "Occupancy, bookings and revenue for the units you own.",
    roles: ["Owner"],
    always: true,
    items: [
      { to: "/unit-owners", label: "My units", icon: KeyRound,
        keywords: ["Owner portal", "My units", "Occupancy"] },
    ],
  },
]

/** Which app owns a path? Longest matching item route wins; "/" only exact.
 *  A page listed in two apps (End of Day, Room Types) belongs to
 *  the first one *among* the apps given - pass the user's visible apps so
 *  the page opens inside an app they can actually see. */
export function appForPath(pathname: string, among: AppDef[] = APPS, keep?: string): AppDef {
  const pool = among.length ? among : APPS
  // The app you are in stays put: a page it lists (Rooms from Housekeeping,
  // Reports from Finance) or a drill-in (a folio, a GRC, a guest) opens
  // inside it. Only another app's own menu page switches apps.
  const kept = keep ? pool.find((a) => a.id === keep) : undefined
  if (kept) {
    const owns = (a: AppDef) =>
      [...a.items.filter((i) => i.to).map((i) => i.to!), ...(a.extraPrefixes ?? [])].some(
        (p) => (p === "/" ? pathname === "/" : pathname === p || pathname.startsWith(p.endsWith("/") ? p : p + "/")),
      )
    if (owns(kept)) return kept
    const menuApp = pool.find((a) => a.items.some((i) => i.to === pathname))
    return menuApp ?? kept
  }
  let best: { app: AppDef; len: number } | null = null
  for (const app of pool) {
    const prefixes = [
      ...app.items.filter((i) => i.to).map((i) => i.to!),
      ...(app.extraPrefixes ?? []),
    ]
    for (const p of prefixes) {
      const hit =
        p === "/" ? pathname === "/" : pathname === p || pathname.startsWith(p + "/") || pathname.startsWith(p)
      if (hit && (!best || p.length > best.len))
        best = { app, len: p.length }
    }
  }
  return best?.app ?? APPS[0]
}

/** The apps this user can reach: their roles must allow it AND the
 *  property must actually run it. Roles alone were never enough - Front
 *  Desk unlocks both F&B and Banquets, so a serviced-apartment operator
 *  had no way to not see them. */
export function visibleApps(roles: string[], modules?: string[], can: Can = null): AppDef[] {
  return APPS.filter(
    (a) =>
      hasPerm(can, roles, "Property", appPerm(a.id), a.roles) &&
      (!modules?.length || modules.includes(a.id)),
  )
}

/** The Property permission type that opens an app: app_front_desk, ... */
export const appPerm = (id: string) => `app_${id.replace(/-/g, "_")}`

/** Is this menu item for this user? Its permission, else its role list. */
export function itemVisible(item: AppNavItem, roles: string[], can: Can = null): boolean {
  if (item.perm) return hasPerm(can, roles, item.perm[0], item.perm[1], item.roles)
  return !item.roles || item.roles.some((r) => roles.includes(r))
}

/** What the menu keeps in Simple mode (Settings, Property), besides the
 *  everyday pages. It only shortens the menu: search and All modules still
 *  open the rest, and who may open a page does not change. */
const SIMPLE_PAGES = [
  "/enquiries", "/room-board", "/housekeeping", "/kamra/hk", "/lost-found",
  "/pos", "/kitchen", "/menu-items",
  "/rate-calendar", "/rate-plans", "/meal-plans", "/channel-manager",
  "/cashier", "/accounting-export",
  "/booking-settings/links", "/booking-settings/payments", "/booking-settings/policies",
  "/booking-settings/profile", "/booking-settings/photos", "/ical-sync",
  "/settings/general", "/settings/staff", "/room-types", "/rooms", "/finish-setup",
]
export const inSimple = (item: AppNavItem) =>
  SIMPLE_PAGES.includes(item.to ?? item.href ?? "") || EVERYDAY.desk.includes(item.to ?? "")

/** The main menu by department, in the order the day uses the pages. */
const EVERYDAY = {
  desk: ["/", "/reservations", "/calendar", "/in-house", "/housekeeping-board", "/guests", "/billing", "/end-of-day", "/reports", "/assistant"],
  finance: ["/", "/billing", "/end-of-day", "/cashier", "/receivables", "/payables", "/reports"],
  revenue: ["/", "/dashboard", "/rate-calendar", "/rate-plans", "/channel-manager", "/reservations", "/calendar", "/reports"],
}
export const EVERYDAY_PAGES = EVERYDAY.desk

/** The top of the menu: the everyday pages this user may open, from the apps
 *  they see. Finance and revenue staff get their own list, even where they may
 *  open Front Desk too. Empty for the other departments (a housekeeper, a
 *  cook): their own app is already short, and this list would hide their work. */
export function everydayItems(apps: AppDef[], roles: string[], can: Can = null): AppNavItem[] {
  const has = (...r: string[]) => r.some((x) => roles.includes(x))
  const manager = has("Hotel Admin", "System Manager", "Administrator")
  // A revenue manager who may also use Front Desk still starts from rates. A
  // receptionist who also holds Finance (the till) keeps the desk's pages.
  const pages = !manager && has("Revenue Manager") ? EVERYDAY.revenue
    : !manager && has("Finance") && !has("Front Desk", "Night Auditor") ? EVERYDAY.finance
      : apps.some((a) => a.id === "front-desk") ? EVERYDAY.desk : []
  // Today opens for finance and revenue without the Front Desk app
  const today = APPS[0].items.find((i) => i.to === "/")!
  const items = [today, ...apps.flatMap((a) => a.items).filter((i) => itemVisible(i, roles, can))]
  return pages.flatMap((to) => items.find((i) => i.to === to) ?? []).map((i) => ({ ...i, group: undefined }))
}

/** A connected app from the App Registry (kamra.apps.my_apps): an add-on on
 *  its own site, paired in Marketplace. The server already filtered it to
 *  the roles its manifest names. */
export interface ConnectedApp {
  app_id: string
  name: string
  icon?: string | null
  url: string
}

/** The connected apps this person may open. Empty until it answers, and on
 *  any error: the built-in apps never wait on it. */
export function useConnectedApps(): ConnectedApp[] {
  const [apps, setApps] = useState<ConnectedApp[]>([])
  useEffect(() => {
    let live = true
    call<ConnectedApp[]>("kamra.apps.my_apps")
      // the server only stores https addresses; never render another scheme
      // (javascript:, data:) as a link even if one slipped into the row
      .then((rows) => live && setApps((rows ?? []).filter((a) => /^https?:\/\//i.test(a.url))))
      .catch(() => undefined)
    return () => {
      live = false
    }
  }, [])
  return apps
}
