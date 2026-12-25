# Asterisk for Kamra

What an Asterisk 22 server needs so Kamra can run the hotel's phones through its built-in `asterisk` adapter
(`kamra/pbx_asterisk.py`; [Phone systems](/integrations#phone-systems-pbx)). These are the files a working hotel
uses; change the numbering plan in `kamra-outside` to your country's, and the emergency numbers to yours.

## What Kamra does with it

- It makes every room, staff and department number through ARI's dynamic configuration (PJSIP auth, aor and endpoint),
  kept in Asterisk's own database so they survive a restart.
- It gives the dial plan, as global variables, each room's call permission (`KAMRA_LEVEL_<ext>`, 0 internal only to 3
  international), do not disturb (`KAMRA_DND_<ext>`), the booking group for room-to-room calls (`KAMRA_GROUP_<ext>`),
  each department's members (`KAMRA_DEPT_<ext>`, `101&102`) and the emergency numbers (`KAMRA_EMERGENCY`).
- It rings a wake-up call by originating `Local/<ext>@kamra-wakeup`.
- The dial plan reports back to `kamra.pbx_api` with `kamra-report`, always in the background, so no call waits.

## Set it up

1. In Kamra, make a user with only the **PBX Integrator** role and access to the property, and give it an API key
   (Developers). Asterisk's reports sign in with it.
2. Put the files below on the Asterisk server, with the ARI user's password in `ari_local.conf` and Kamra's address and
   key in `kamra.env` and `kamra.header` (none of them in version control).
3. On a Kamra server at the hotel, with Asterisk on its network, allow the private address once:
   `bench --site <site> set-config kamra_pbx_allow_private 1` ([Phone systems](/integrations#phone-systems-pbx)).
4. In Kamra, as IT (System Manager), **Phones → Phone system**: Asterisk, its ARI address (`http://<asterisk>:8088/ari`),
   user `kamra` and the password; **Test connection**, then **Phones → Extensions → Make room extensions** and
   **Resync all**. The phone options are optional: codecs, media, NAT and WebRTC options, one `option=value` a line
   (`allow`, `disallow`, `webrtc`, `dtls_auto_generate_cert`, `media_encryption`, `direct_media`, `rtp_symmetric`,
   `force_rport`, `rewrite_contact`, `ice_support`, `use_avpf`, `rtcp_mux`, `bundle`, `dtmf_mode`,
   `media_use_received_transport`, `timers`, `language`, `tone_zone`, `max_audio_streams`, `max_video_streams`).
   Kamra sets the context itself.

## `ari.conf`

```ini
; ARI, Asterisk's REST interface: how Kamra makes the extensions, gives each room its call permission and rings wake-up
; calls (the Kamra repository's kamra/pbx_asterisk.py). On Asterisk's web server (http.conf), inside Kamra's network only:
; Caddy passes nothing but /ws from outside (the Sifah repository's Caddyfile), and no browser may call it.
[general]
enabled = yes
pretty = no
allowed_origins =

; the user Kamra signs in as, written by deploy.py from Bitwarden sifah-phones (never in git)
#tryinclude ari_local.conf
```

`ari_local.conf`, written on the server:

```ini
[kamra]
type = user
read_only = no
password = <the password in Kamra's Phone System>
password_format = plain
```

## `sorcery.conf`

```ini
; Where Asterisk keeps its SIP objects: the ones in pjsip.conf (the WebSocket transport, the test extensions), and the
; extensions Kamra makes through ARI's dynamic configuration, in Asterisk's own database (astdb, in the spool volume), so they
; survive a restart.
[res_pjsip]
endpoint = config,pjsip.conf,criteria=type=endpoint
endpoint = astdb,kamra_endpoint
auth = config,pjsip.conf,criteria=type=auth
auth = astdb,kamra_auth
aor = config,pjsip.conf,criteria=type=aor
aor = astdb,kamra_aor
```

## `http.conf`

```ini
; Asterisk's own small web server: only the WebSocket (/ws) the apps and tablets call over, which Caddy passes on from
; https://pbx.sifah.om/ws (the Sifah repository's Caddyfile). Plain HTTP inside Kamra's network; the encryption ends at Caddy and Cloudflare.
[general]
enabled = yes
bindaddr = 0.0.0.0
bindport = 8088
servername = ENVI Al Sifah
```

## The dial plan, `extensions.conf`

Kamra puts every extension it makes in the context `kamra-phones`; no phone option can change it.

```ini
; ENVI Al Sifah's dial plan (README.md). Kamra runs the phones (its Phones screens; the Kamra repository's kamra/pbx.py):
; it makes each tent's, staff member's and department's number through ARI and tells this dial plan, in global variables,
; what each may do - KAMRA_LEVEL_<ext> (0 internal only, 1 local, 2 national, 3 international), KAMRA_DND_<ext>,
; KAMRA_GROUP_<ext> (rooms of one booking share it; "staff" for staff), KAMRA_DEPT_<ext> (a department's members, 101&102)
; and KAMRA_DEPT_ORDER_<ext>, KAMRA_EMERGENCY and KAMRA_ROOM_TO_ROOM. This dial plan reports to Kamra with kamra-report
; (bin/), always in the background, so no call waits for it.
[general]
static = yes
writeprotect = yes

[globals]
; Kamra gives these at every resync; they are here as well so emergency calls work the moment Asterisk starts
; (owner, 16 Dec 2026: 9999 and 112, 112 sent out as 9999).
KAMRA_EMERGENCY = 9999|112
EMERGENCY_OUT_112 = 9999
KAMRA_ROOM_TO_ROOM = Same booking
; The outside line: PJSIP/<the Yeastar gateway's trunk> once it is in (task JSR-20355). Empty: no outside calls yet, and an
; emergency call rings reception (RECEPTION) instead, so a person always answers it.
OUTSIDE_TRUNK =
RECEPTION = 0

[sifah]
; 600: the echo test - say something and hear it back (the sound's way both ways).
exten => 600,1,Answer()
 same => n,Wait(1)
 same => n,Playback(demo-echotest)
 same => n,Echo()
 same => n,Hangup()

; 9xx: the test extensions call each other.
exten => _9XX,1,Dial(PJSIP/${EXTEN},30)
 same => n,Hangup()

; --- Kamra's phones: every extension Kamra makes calls from here (Kamra sets this context on each) ----------------------
[kamra-phones]
exten => _X!,1,Set(__CALLER=${CALLERID(num)})
 same => n,GotoIf($[${REGEX("^(${GLOBAL(KAMRA_EMERGENCY)})$" ${EXTEN})}]?kamra-emergency,${EXTEN},1)
 same => n,Goto(kamra-route,${EXTEN},1)
exten => _+X!,1,Set(__CALLER=${CALLERID(num)})
 same => n,Goto(kamra-outside,${EXTEN},1)
; do not disturb from the phone itself: *78 on, *79 off (Kamra keeps it and shows it on the Phone board)
exten => *78,1,Set(GLOBAL(KAMRA_DND_${CALLERID(num)})=1)
 same => n,System(/usr/local/bin/kamra-report set_dnd extension=${CALLERID(num)} on=1 &)
 same => n,Playback(beep)
 same => n,Hangup()
exten => *79,1,Set(GLOBAL(KAMRA_DND_${CALLERID(num)})=0)
 same => n,System(/usr/local/bin/kamra-report set_dnd extension=${CALLERID(num)} on=0 &)
 same => n,Playback(beep)
 same => n,Hangup()

; Emergency first, whatever the caller's permission: Kamra is told in the background (it alerts reception with the tent)
; while the call goes straight out (47 CFR 9.16, Kari's Law, as the reference).
[kamra-emergency]
exten => _X!,1,System(/usr/local/bin/kamra-report emergency extension=${CALLER} number=${EXTEN} linkedid=${CHANNEL(linkedid)} started_at=${STRFTIME(,,%Y-%m-%dT%H:%M:%S)} &)
 same => n,Set(OUT=${IF($["${GLOBAL(EMERGENCY_OUT_${EXTEN})}" != ""]?${GLOBAL(EMERGENCY_OUT_${EXTEN})}:${EXTEN})})
 same => n,GotoIf($["${GLOBAL(OUTSIDE_TRUNK)}" = ""]?noline)
 same => n,Dial(${GLOBAL(OUTSIDE_TRUNK)}/${OUT},180)
 same => n,Hangup()
 same => n(noline),Goto(kamra-route,${GLOBAL(RECEPTION)},1)

; A department, a member of staff, another tent, or an outside number.
[kamra-route]
exten => _X!,1,GotoIf($["${GLOBAL(KAMRA_DEPT_${EXTEN})}" != ""]?department)
 same => n,GotoIf($["${PJSIP_ENDPOINT(${EXTEN},context)}" != ""]?internal)
 same => n,Goto(kamra-outside,${EXTEN},1)
; a department rings its members' every device at once, or one member after another (a device's address has colons in
; it, so it only ever goes through Set and Dial, never ExecIf or IF, which split on colons)
 same => n(department),Set(M=${GLOBAL(KAMRA_DEPT_${EXTEN})})
 same => n,Set(ORDER=${GLOBAL(KAMRA_DEPT_ORDER_${EXTEN})})
 same => n,Set(I=1)
 same => n,Set(ALL=)
 same => n,While($["${CUT(M,&,${I})}" != ""])
 same => n,Set(C=${PJSIP_DIAL_CONTACTS(${CUT(M,&,${I})})})
 same => n,Set(I=$[${I} + 1])
 same => n,ContinueWhile($["${C}" = ""])
 same => n,GotoIf($["${ORDER}" != "1"]?collect)
 same => n,Dial(${C},15)
 same => n,GotoIf($["${DIALSTATUS}" = "ANSWER"]?answered)
 same => n,ContinueWhile()
 same => n(collect),GotoIf($["${ALL}" = ""]?first)
 same => n,Set(ALL=${ALL}&${C})
 same => n,ContinueWhile()
 same => n(first),Set(ALL=${C})
 same => n,EndWhile()
 same => n,GotoIf($["${ORDER}" = "1" | "${ALL}" = ""]?nobody)
 same => n,Dial(${ALL},45)
 same => n(answered),Hangup()
 same => n(nobody),Playback(vm-isunavail)
 same => n,Hangup()
; a tent or a member of staff: tent to tent as the hotel chose, and not into a tent asking not to be disturbed
 same => n(internal),Set(FROMROOM=${IF($["${GLOBAL(KAMRA_GROUP_${CALLER})}" != "" & "${GLOBAL(KAMRA_GROUP_${CALLER})}" != "staff"]?1:0)})
 same => n,Set(TOROOM=${IF($["${GLOBAL(KAMRA_GROUP_${EXTEN})}" != "" & "${GLOBAL(KAMRA_GROUP_${EXTEN})}" != "staff"]?1:0)})
 same => n,GotoIf($[${FROMROOM} = 0 | ${TOROOM} = 0]?dnd)
 same => n,GotoIf($["${GLOBAL(KAMRA_ROOM_TO_ROOM)}" = "Allow"]?dnd)
 same => n,GotoIf($["${GLOBAL(KAMRA_ROOM_TO_ROOM)}" = "Same booking" & "${GLOBAL(KAMRA_GROUP_${CALLER})}" = "${GLOBAL(KAMRA_GROUP_${EXTEN})}"]?dnd)
 same => n,Playback(feature-not-avail-line)
 same => n,Hangup()
 same => n(dnd),GotoIf($["${GLOBAL(KAMRA_DND_${EXTEN})}" = "1" & "${GLOBAL(KAMRA_GROUP_${CALLER})}" != "staff"]?busy)
 same => n,Set(C=${PJSIP_DIAL_CONTACTS(${EXTEN})})
 same => n,GotoIf($["${C}" = ""]?nobody)
 same => n,Dial(${C},45)
 same => n,Hangup()
 same => n(busy),Playback(do-not-disturb)
 same => n,Hangup()

; Outside numbers, by what the caller's stay may dial (Kamra's call permission) - Oman's numbering plan: fixed lines 2xxxxxxx,
; mobiles 7xxxxxxx and 9xxxxxxx, toll-free 800, international 00 or +.
[kamra-outside]
exten => _2XXXXXXX,1,Set(NEED=1)
 same => n,Goto(kamra-out,${EXTEN},1)
exten => _800X!,1,Set(NEED=1)
 same => n,Goto(kamra-out,${EXTEN},1)
exten => _[79]XXXXXXX,1,Set(NEED=2)
 same => n,Goto(kamra-out,${EXTEN},1)
exten => _00X!,1,Set(NEED=3)
 same => n,Goto(kamra-out,${EXTEN},1)
exten => _+X!,1,Set(NEED=3)
 same => n,Goto(kamra-out,00${EXTEN:1},1)
exten => _X!,1,Playback(cannot-complete-as-dialed)
 same => n,Hangup()

[kamra-out]
exten => _X!,1,Set(LEVEL=${IF($["${GLOBAL(KAMRA_LEVEL_${CALLER})}" = ""]?0:${GLOBAL(KAMRA_LEVEL_${CALLER})})})
 same => n,GotoIf($[${LEVEL} >= ${NEED}]?allowed)
 same => n,Playback(feature-not-avail-line)
 same => n,Hangup()
 same => n(allowed),GotoIf($["${GLOBAL(OUTSIDE_TRUNK)}" = ""]?noline)
 same => n,Set(__NUMBER=${EXTEN})
 same => n,Set(__STARTED=${STRFTIME(,,%Y-%m-%dT%H:%M:%S)})
 same => n,Set(CHANNEL(hangup_handler_push)=kamra-call-report,s,1)
 same => n,Dial(${GLOBAL(OUTSIDE_TRUNK)}/${EXTEN},120)
 same => n,Hangup()
 same => n(noline),Playback(cannot-complete-as-dialed)
 same => n,Hangup()

; The finished outside call to Kamra, which prices it and puts it on the guest's bill (answered seconds only).
[kamra-call-report]
exten => s,1,System(/usr/local/bin/kamra-report call_finished linkedid=${CHANNEL(linkedid)} extension=${CALLER} number=${NUMBER} answered_seconds=${CDR(billsec)} started_at=${STARTED} disposition=${CDR(disposition)} &)
 same => n,Return()

; --- wake-up calls: Kamra originates Local/<ext>@kamra-wakeup with KAMRA_WAKEUP (its id) and KAMRA_RING (seconds) ------------
[kamra-wakeup]
exten => _X!,1,Set(C=${PJSIP_DIAL_CONTACTS(${EXTEN})})
 same => n,GotoIf($["${C}" = ""]?nodevice)
 same => n,Dial(${C},${KAMRA_RING},U(kamra-wakeup-answered^s^1))
 same => n,Set(R=${IF($["${DIALSTATUS}" = "ANSWER"]?answered:${IF($["${DIALSTATUS}" = "BUSY"]?busy:no_answer)})})
 same => n,System(/usr/local/bin/kamra-report wakeup_result wakeup=${KAMRA_WAKEUP} result=${R} &)
 same => n,Hangup()
 same => n(nodevice),System(/usr/local/bin/kamra-report wakeup_result wakeup=${KAMRA_WAKEUP} result=no_answer note=no-phone-signed-in &)
 same => n,Hangup()

; On the room's phone when it answers: the hotel's own recorded greeting if there is one (sounds/kamra-wakeup), else a chime.
[kamra-wakeup-answered]
exten => s,1,Wait(0.5)
 same => n,Playback(kamra-wakeup)
 same => n,GotoIf($["${PLAYBACKSTATUS}" = "SUCCESS"]?done)
 same => n,Playback(beep)
 same => n,Wait(0.5)
 same => n,Playback(beep)
 same => n(done),Return()

; The other half of a wake-up call: nothing to say; it ends a moment after the greeting.
[kamra-wakeup-hold]
exten => s,1,Wait(3)
 same => n,Hangup()
```

## `kamra-report`

```sh
#!/bin/sh
# One report to Kamra's hotel phones (kamra.pbx_api.<method>): a finished call, a wake-up call's result, an emergency call,
# do not disturb from a phone, or "I have just started". The dial plan runs it in the background (System(... &)), so a call is
# never held up by it; curl tries again for about a minute if Kamra does not answer.
#
#     kamra-report <method> name=value ...        (values without spaces)
#
# Kamra's address, the property and the API user's key are in /etc/asterisk/kamra.env and kamra.header, written by deploy.py
# from Bitwarden sifah-phones (never in git). Without them it does nothing.
ENV=/etc/asterisk/kamra.env
[ -r "$ENV" ] && [ -r /etc/asterisk/kamra.header ] || exit 0
. "$ENV"
method="$1"
shift
args=""
for kv in "$@"; do
	args="$args --data-urlencode $kv"
done
# shellcheck disable=SC2086 # each name=value is one word: the dial plan sends no spaces
exec curl -sS -o /dev/null -m 15 --retry 4 --retry-delay 15 --retry-all-errors \
	-H @/etc/asterisk/kamra.header -H "Host: $KAMRA_SITE" \
	--data-urlencode "property=$KAMRA_PROPERTY" $args "$KAMRA_URL/api/method/kamra.pbx_api.$method"
```

`kamra.env`:

```sh
KAMRA_URL=http://<kamra's web front>:8080
KAMRA_SITE=<your Kamra site, e.g. pms.example.com>
KAMRA_PROPERTY='<the property's name in Kamra>'
```

`kamra.header`: `Authorization: token <api key>:<api secret>`

## Starting Asterisk

What Kamra gives the dial plan lives in Asterisk's memory, so Asterisk asks for it again when it starts:

```sh
#!/bin/sh
# Asterisk in the foreground. What Kamra gives it - each room's call permission, do not disturb, the departments - lives in
# Asterisk's memory and is lost when it restarts: once it answers, it asks Kamra to give it everything again.
(
	for _ in $(seq 60); do
		sleep 5
		asterisk -rx "core show version" >/dev/null 2>&1 && break
	done
	/usr/local/bin/kamra-report resync_request
) &
exec asterisk -f -n -vvv
```
