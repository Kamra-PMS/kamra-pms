# Phones - room phones, wake-up calls and call charges

The **Phones** app runs the hotel's phones from Kamra: what each room's phone may do, wake-up calls, the charges for
outside calls and emergency calls. The front desk and night staff work on the **Phone board**; finance keeps the
**Call rates**; the hotel's IT person connects the phone system once. Kamra decides and the phone system follows, so a
check-in, a room move or a check-out reaches the room's phone by itself.

## Before you start

1. **Turn the module on** with **Module on** in **Settings → Phones**. It is off until a hotel turns it on.
2. **Connect the phone system** in **Phones → Phone system**: pick it (Kamra ships **Asterisk (ARI)**; other phone
   systems plug in the same way, see [Phone systems](/integrations#phone-systems-pbx)), give its address, user and
   password, and press **Test connection**. For Asterisk, [Asterisk for Kamra](/phones-asterisk) has the files it needs.
   The address and the phone options are IT's (System Manager): Kamra's server connects to that address, and the options
   reach every phone.
3. **Make the extensions** in **Phones → Extensions**: **Make room extensions** gives every room a phone number, its room
   number. Add staff and departments (reception, room service, housekeeping) with **Add extension**. A department
   rings its members all at once or one after another, and any room may always call it.
4. **Set the rules** in **Settings → Phones**: what a stay may dial, calls between rooms, the emergency numbers, how a
   wake-up call rings, and the tax on calls.
5. **Add the call rates** in **Phones → Call rates** (below). Without a rate a call is recorded but costs nothing.

## Watch the rooms' phones

**Phones → Phone board** shows every room with a phone: the guest, the call permission, **Do not disturb**, the next
wake-up call (red when one was not answered), **Message waiting**, a charge waiting for a decision, and whether the room's
phones are signed in. Filter by **Occupied**, **Vacant**, **Do not disturb**, **Wake-up problems** or **Not applied**, or
search by room or guest.

A room with no guest can call only reception, the hotel's departments and the emergency numbers.

## Change what a guest's phone may do

1. On the **Phone board**, tap the room.
2. Change **Call permission** (**Internal only**, **Local**, **National** or **International**), **Do not disturb** or
   **Message waiting**. The phone system gets it at once.

A new stay gets the permission set in **Settings → Phones**, and the guest's name shows on the room's calls. Check-in
and check-out clear **Do not disturb** and **Message waiting**.

## Book a wake-up call

1. Open the room on the **Phone board**, or go to **Phones → Wake-up calls** and press **Add wake-up call**.
2. Pick the stay, the date and time (the hotel's own clock), and **Once** or **Daily until check-out**.

Kamra rings the room on the minute. Not answered, it tries again after the set minutes; after the last try the call
turns red on the board and in **Wake-up calls**, and the front desk is told. Press **Mark handled** once someone has
called or knocked. Check-out cancels a stay's wake-up calls; a room move takes them along.

## See the calls and their charges

**Phones → Calls and charges** lists every finished call: the room, the guest, the number, the zone, how long it was
answered, the amount and whether it was charged. Numbers show their last digits hidden unless you may settle calls.

An answered outside call from a room with a guest is priced from the call rates and posted to the guest's bill as
**Telephone**, once. A call whose bill was already closed waits as **Waiting for a decision**: a manager presses
**Charge** (it goes on an extra bill of the stay) or **Waive** (with the reason).

## Set the call rates

**Phones → Call rates** prices answered calls. Each rate covers numbers by **Zone** (Fixed, Mobile, Toll-free,
International ...) and, if you like, a **Prefix** (44 for the UK): the most specific rate wins. A rate has a connection
fee, a first period and its price, then a price for every started step, and a minimum. Use **Test a number** to see
which rate a number gets and what a call costs.

## Emergency calls

The emergency numbers in **Settings → Phones** always work, from every phone, whatever its permission. Kamra alerts
everyone allowed to see emergency calls at the same moment, on every screen, with the room and the guest, until
someone presses **Acknowledge**. **Phones → Emergency calls** keeps the record.

## Who can do what

| Permission | Front Desk, Night Auditor | Finance | Hotel Admin |
| --- | --- | --- | --- |
| The Phone board, wake-up calls, extensions (see) | yes | | yes |
| Call permission, do not disturb, wake-up calls (change) | yes | | yes |
| Calls and charges (see) | yes | yes | yes |
| Charge or waive a call, full numbers | | yes | yes |
| Call rates | | yes | yes |
| Emergency calls and their alert | yes | | yes |
| Extensions and the phone system (change) | | | yes |

The phone system's address and phone options are changed by IT (System Manager) alone. A full number is stored once:
those who may charge or waive a call read it, in the Phones app and in Frappe's own lists and API; everyone else sees it
with its last four digits hidden.

A hotel changes these in Role Permission Manager, as for the rest of Kamra ([Roles and access](/roles-and-access)).
