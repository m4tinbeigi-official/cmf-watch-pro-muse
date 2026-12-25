# WP1 stock BLE stack — evidence map for swapping mailbox → real GATT

Static analysis only of `emulator-work/fixtures/app.bin` (stock app, fw 11.0.0.57,
XIP base `0x10000000`). No emulator run, no hardware contact. Addresses are guest
addresses; add Thumb bit (`|1`) when calling. Confidence tags: **[P]** proven by
disassembly/table decode, **[I]** inferred from Zephyr-shaped structures/strings,
**[U]** unverified.

Analysis scripts/dumps: `channel/ble/analyze_ble.py`, `decode_gatt.py`,
`gatt_tables.txt`, `dis_*.txt`. Optional UNPROVEN shim: `channel/ble/ble_shim.{h,c}`.

## Headline decision

**Registering our own GATT service via stock APIs looks feasible [P/I], and is the
recommended path.** The stock firmware itself registers a non-sppble custom service
at runtime (the FFD0 "BLE super service", §2) through the same manager/register path
we would use. MTU cap is **247** [P], so one 128 B channel frame = one notification.
The catch is coexistence: the vendor manager tracks **exactly one connection** and
ignores a second central ("Already connected", §3) — our companion must be *the*
connected central (i.e. Nothing X disconnected / not auto-reconnecting), or we must
patch the manager's connected-callback. Tunnelling through the wewear FFF0 channel
is possible in principle but means implementing its AES-CBC + authkey protocol and
fighting Nothing X for the same characteristic — strictly worse.

Stack identity [P]: Actions fork of Zephyr `bt_stack`
(`WEST_TOPDIR/framework/bluetooth/bt_stack/...` paths in binary; log modules
`bt_gatt`/`bt_att`/`bt_smp`/`bt_l2cap`/`bt_hci_core`), plus vendor `bt_manager`,
an "sppble" stream layer, and the `wewear` protocol layer. Classic Zephyr layouts,
confirmed by disassembly:

- `bt_uuid`: type u8 @0 (0=16-bit, 1=32-bit, 2=128-bit), val16 @+2, val32 @+4,
  val128 @+1 (LE storage; canonical UUID = byte-reverse). `bt_uuid_cmp` = `0x10142b62`.
- `bt_gatt_attr` stride **20 B**: `{uuid*, read, write, user_data, handle u16 @+16, perm u8 @+18}`.
- `bt_gatt_service`: `{attrs*, attr_count u16 @+4, next @+8}`.
- `bt_gatt_notify_params`: `{uuid @0, attr @+4, data @+8, len u16 @+0xc, func @+0x10, user_data @+0x14, flag @+0x16}`.
- GATT tables live in a `.data` load image; runtime PSRAM = flash + `0x7e740b4`
  for that section (verified across whole tables).

## 1. GATT server entry points

Public API is a locked wrapper layer `0x101418xx–0x10145xxx`
(lock `0x1014189e`, unlock `0x101418c6` around the impl call) [P].

| API | Wrapper | Impl | Notes |
|---|---|---|---|
| `bt_gatt_service_register(svc)` | `0x101421b0` | `0x100fae10` | see below |
| `bt_gatt_notify_cb(conn, params)` | `0x1014220a` | `0x100fafd0` | conn==NULL ⇒ iterate CCC subscribers |
| `bt_gatt_indicate(conn, params)` | `0x101421e8` | `0x100fb0b8` | props indicate bit 0x20 |
| `bt_gatt_exchange_mtu(conn, params)` | `0x10142248` | `0x100fb348` | ATT req type 2 |
| `bt_gatt_get_mtu(conn)` | `0x101421cc` | `0x10145204`→`0x10144700` | max tx.mtu over ATT channels (chan+0x66) |
| `bt_conn_set_security(conn, level)` | `0x10141a94` | — | called with level 2 on iOS/ANCS path |
| `bt_conn_get_security` (inferred) | `0x10141ab6` | — | compared `==1` before set_security |

**Register impl `0x100fae10`** [P]: atomic lock; rejects GAP (0x1800)/GATT (0x1801)
as first-attr UUID with -120; assigns sequential handles where `handle==0`,
continuing after the last registered service; inserts into handle-sorted service
list (head literal `0x18042ee8`); then calls `0x100faa5c(first,last)`
(service-changed indicate, [I]) and `0x100fa440` (DB hash update, [I]).
"Unable to register handle 0x%04x" string xrefs here. Only BL caller of the impl is
the wrapper; the wrapper's only app caller is the manager register (below).
**No `bt_gatt_service_unregister` found** [P-negative]: service-list head
`0x18042ee8` is referenced only by register and foreach-attr. Assume registration
is permanent for the boot session — attrs/UUIDs/CCC storage must stay alive.

**Notify path** [P]: `bt_gatt_notify_cb` impl `0x100fafd0` validates conn state
byte+0xd==7 (connected, else -128), resolves handle via uuid/attr (checks char
props notify bit 0x10 when a decl attr is passed); conn==NULL path iterates CCC
subscribers via foreach-attr `0x100fab2c` matching CCC uuid 0x2902.
Internal `gatt_notify(conn, handle, params)` `0x100fa658`: ATT opcode **0x1b**;
if conn flag byte+8 bit2 set, opcode **0x23** (Handle Value Multiple Notification,
EATT) with coalescing into a per-conn pending buffer. Alloc failure logs
"No buffer available to send notification", returns **-12** (backpressure signal).
Tail-sends via `0x10144824`. Internal indicate `0x100fa5a8`: opcode **0x1d**, ATT
request alloc `0x100f9cdc(timeout=30000 ms)`.
CCC-foreach internal `0x100fa790`: CCC cfg store is **8 entries × 12 B**
([I] `CONFIG_BT_GATT_CCC_MAX=8`-like) — a hard ceiling on simultaneously
subscribed CCCs across all services; our service needs 1.
`bt_att_create_pdu(conn, opcode, len)` `0x100f9648` returns NULL
("No ATT channel for MTU %zu") if `len+1 > chan tx.mtu` ⇒ notify value ≤ MTU-3.

**Write-receive path** [P]: ATT write dispatch `0x100f92ec` → perm check
`0x10145208` (attr perm byte @+0x12 vs requested, encryption level via
`0x10143598`, ATT errors 2/3/5/15…) → `blx attr->write` (`[attr+8]`) with
Zephyr shape `(conn, attr, buf, len, offset, flags)`, return = bytes consumed or
negative ATT error. Sppble value attrs have read/write = 0 in the initial image;
callbacks are patched in at stream-create time.

Stock attr callbacks [P]: CCC read `0x10144ff9`, CCC write `0x100fa12d`;
primary-service read `0x10145039`; char-decl read `0x10145185`; GAP name read
`0x10144f71`, appearance `0x10144f3b`, PPCP `0x100fa884`; DIS string read
`0x101463af`, PnP ID `0x100fee21`, battery level `0x100fee7d`; Client Supported
Features read/write `0x10144fb1`/`0x100fa499`, Database Hash read `0x100fc0c9`.

**Vendor manager layer** (`bt_manager`, state global `0x18022e20`: +0 conn,
+0xa mtu u16, +0xc flags, +0x100 busy) [P]:

- `bt_manager_register_service(desc)` `0x100ee178`: appends desc node to list
  `0x180e2b24`, calls register wrapper with `desc+4`
  (desc = `{?, bt_gatt_service @+4, list node @+0x10}`). Callers: `0x100840cc`,
  `0x1008967c`, `0x1008f97c`, `0x100eed5a`, `0x100ef340` (super service).
- Manager send `0x100ee1c8(?, attr, data, len)`: **rejects len > mtu-3 with -27**
  (no fragmentation at this layer); props & 0x10 → notify_cb wrapper; else
  props & 0x20 → indicate wrapper (static params `0x180e2b0c`); else logs
  "Wait todo". Reached only via sppble stream ops tables — the stream layer above
  presumably chunks (stream buf 5000 B, §2) [I].
- MTU exchange initiation `0x100ee0b0`: on connect the watch itself calls exchange
  with static params (runtime `0x1800c884` = {func `0x100ee03d`, mtu u16 = 0};
  0 ⇒ stack max). Callback `0x100ee03c` stores `bt_gatt_get_mtu(conn)` to
  state+0xa, logs "Exchange %s mtu:%d".
- Manager init `0x100ee2a4` (caller `0x100ea4f2`): zeroes 0x138 B state, 5
  delayed-work items, registers conn callbacks (structs runtime
  `0x1800c854`/`0x1800c888` via wrappers `0x10141ad2`/`0x10141cf0`).

## 2. Service / characteristic inventory

Decoded from attr tables (`channel/ble/gatt_tables.txt`, 73 attr candidates).
Props bits: 0x02 read, 0x04 write-w/o-rsp, 0x08 write, 0x10 notify, 0x20 indicate.
Perm: 1 read, 2 write, 3 rw, 0xc encrypt-read+encrypt-write.

Standard services (flash tables `0x101566e0`, `0x1015691c`) [P]:

- **GATT 0x1801**: 0x2a05 Service Changed (indicate, CCC perm 3),
  0x2b29 Client Supported Features (props 0xa, perm 3), 0x2b2a Database Hash (read).
- **GAP 0x1800**: 0x2a00 Device Name (read), 0x2a01 Appearance (read),
  0x2a04 PPCP (read) = interval_min 0x18 (30 ms), interval_max 0x28 (50 ms),
  latency 0, timeout 0x1f4 (5 s) — from read cb `0x100fa884` constants [P].
- **DIS 0x180a**: 0x2a24 Model = `"lark"`, 0x2a29 Manufacturer = `"Manufacturer"`
  (placeholder!), 0x2a50 PnP ID.
- **Battery 0x180f**: 0x2a19 Battery Level (props 0x12 read+notify, CCC perm 3).
- **No HRS (0x180d), no HID GATT service (0x1812)** in UUID pool/tables [P-negative].
  HID strings exist (likely BR/EDR). ANCS/AMS are client roles only (below).

Vendor sppble services — all same shape [P]: write char (props 0xc =
write+write-w/o-rsp, perm 2), notify char (props 0x10, perm 3), CCC perm 3,
6 attrs each, stream buf 5000 B unless noted:

| Service UUID | Write / Notify chars | Identity |
|---|---|---|
| `02f00000-0000-0000-0000-00000000fe00` | `…ff01` / `…ff02`, buf 10000 | unknown (OTA candidate only) [U] |
| `f48a23c0-f69a-11e8-8eb2-f2801f1b9fd1` | `f48a24c1-…` / `f48a25c2-…` | unknown [U] |
| `e49a3001-f69a-11e8-8eb2-f2801f1b9fd1` | `e49a3002-…` / `e49a3003-…` | unknown [U] |
| **0xFFF0** | 0xFFF2 write / 0xFFF1 notify | **wewear = Nothing X main channel** [P]: desc template `0x10152468`, `wewear_app_init` `0x10089134` → stream-create `0x100896bc`, "wewear service start"; send `wewear_ble_send_data` `0x10088f28(buf,len)` writes to a pipe, not directly notify |
| `77d4e67c-2fe2-2334-0d35-9ccd078f529c` | `77d4ff01-…` / `77d4ff02-…` | **ble_fate factory** [P]: `fate_app_init` `0x1008f478`; `fate_cmd_unlock/lock/set_sn/get_sn/…` strings |
| `02f00000-0000-0000-0000-00000000ffe0` | `…ffe1` / `…ffe2` | **wewear_ftp** [P]: `wewear_ftp_app_init` `0x10094530`, stream-create variant `0x100eeda8` (other callers `0x1008441c`, `0x100e6634`, `0x100e6e52` — possibly OTA/other channels) |

**0xFFD0 "BLE super service"** (9 attrs, table flash `0x10198894`, runtime
`0x1800c948`) [P] — the key precedent:
- 0xFFD1 write (props 0xc, perm 2), write cb `0x100ef1f1` parses 3-byte
  group/code/param, logs "BLE super service %s" / "group %d cpde %d param %d".
- 0xFFD2 notify (props 0x10, **CCC perm 0xc = encryption required to subscribe**).
- 0xFFD3 write+notify (props 0x1c, perm 3), test write cb `0x100ef13d`
  ("Test write len %d"), CCC perm 3.
- CCC cfg-changed callbacks `0x100ef10a`/`0x100ef194`/`0x100ef160` set flag bits.
- Registered at runtime by `0x100ef334`: RAM desc `0x1800c9fc`, desc+4 = attrs
  `0x1800c948`, desc+8 = 9, calls manager register; caller `0x100ee34a` (manager
  init area). **A non-sppble custom service registered through manager/stack at
  runtime, with plain C callbacks — exactly our use case.**

ANCS/AMS **client** (iOS) [P]: ANCS svc `7905f431-b5ce-4e99-a40f-4b1e122d00d0`
(struct flash `0x1018e494`), Notification Source `9fbf120d-6301-42d9-8c58-25e699a21dbd`,
Control Point `69d1d8f3-45e1-49a8-9821-9bbdfdaad9d9`, Data Source
`22eac6e9-24d6-4bb5-be44-b36ace7c7bfb`; AMS svc `89d3502b-0f36-433a-8ef4-c502ad55f8dc`,
Remote Command `9b3c81d8-57b1-4a8a-b8df-0e56f7ca51c2`, Entity Update
`2f7cabce-808d-411f-9a0c-bb92ba96c102`, Entity Attribute
`c6b2f38c-23ab-46d8-a6ab-a3a870bbd5d7`. Subscribe/discovery code + strings
~`0x1015a4dc–0x1015b500` ("subscribe ANCS N/DS", "subscribe AMS RC/EU", app-id
table incl. `com.nothing.watchmanager`). Discovery APIs exist (impls
`0x100fba08`, `0x100fbb94` [I]).

**MTU** [P]: default ATT channel MTU **23** (`0x100f92d2` stores 0x17 at channel
creation). Exchange handling `0x100f9c8c`: peer MTU ≤22 rejected; response
advertises **247** (0xf7); negotiated MTU clamped `min(peer, 247)`. So
**stack MTU cap = 247**, ATT payload 244, notify value ≤244 B. A 128 B channel
frame fits one notification at MTU ≥131. The watch initiates exchange on connect
(params mtu=0). (The WP2/toolkit note "MTU 23" does not hold for the WP1 stack;
likely the phone app never requests more, or a WP2 difference [U].)

**Connection parameters** [P]: PPCP 30–50 ms / latency 0 / timeout 5 s (above).
Manager "conn speed" table at `0x1015a460`, entries {interval_min, interval_max,
latency, timeout} in 1.25 ms / 10 ms units: speed0 {6,15,0,600} = 7.5–18.75 ms,
speed1 {0x24,0x48,0,600} = 45–90 ms, speed2 {0x20,0x30,4,600} = 40–60 ms lat 4,
speed3 {15,15,0,600} = 18.75 ms; applied via param update ("ble_conn_speed %d"
xref `0x100ed602`, "int (0x%04x, 0x%04x) lat %d to %d" xref `0x100ed8b0`).
Which speed is active during wewear transfer / who requests changes: [U].
**Advertising** [P]: interval table `0x1015a45a` = 0xa0/0x200/0x320 × 0.625 ms =
100/320/500 ms by speed; adv data template `0x10156114` = bt_data array
{flags, incomplete-16-bit-UUID list (2 B, value in RAM [U]), manufacturer data
0x12 B at runtime `0x1800d241` containing BT_MAC (6 B) + APP_PID (4 B) + flags},
built in `0x100ed6e4–0x100ed7a0` from properties `BT_MAC`/`APP_PID`
("Advertising started speed %d"). Device name not a literal in the binary
(no "CMF Watch Pro" string) — presumably set from property/config [U].
**PHY/DLE**: HCI init strings "Failed to read DLE max data len" (xref
`0x100f32e8`), "Failed to set LE PHY (%d)" (xref `0x100f48c2`) ⇒ stack reads DLE
limits and sets default PHY at init [P]; values (2M PHY? DLE 251?) [U]. No
app-level PHY/data-len update calls found [P-negative, shallow].

## 3. Pairing, authkey, coexistence

Two distinct layers:

**(a) BLE SMP bonding** [P/I]: Zephyr `bt_smp` with LE Secure Connections
("JustWorks failed, authenticated keys present", "Failed to generate DHKey",
"Unknown pairing method", repairing/auth-requirements strings). Bond storage
settings keys: `BT_KEYS`, `BT_PARIED_INFO` [sic], `BT_PARIED_INDEX`, `BT_IRK`,
`BT_HASH`, `BT_SC`, `BT_CF`, `BT_CCC` (CCC/SC/CF persistence in gatt.c).
No `bt_conn_auth_cb` struct found in rodata/data (scanned pointer sequences) and
no passkey strings ⇒ **default IO capability NoInputNoOutput → Just Works** [I].
Pairing confirmation is app-level UI instead: `pair_prompt_view`,
"ble_pairing phone name %s--%s" (handler `0x10049924`), `MSG_BT_PAIRING_EVENT`,
notify pair request/success/fail views (`0x10053010`, `0x100540f0`).
iOS path explicitly raises security: `ios_pair` (`0x1003f80a`) checks
`bt_conn_get_security()==1` then `bt_conn_set_security(conn, 2)`
(BT_SECURITY_L2 = encryption, no MITM) — needed for ANCS [P].
Only stock char requiring encryption: FFD2 CCC (perm 0xc) [P]. All sppble
write/notify chars are perm 2/3 — **no link encryption required** [P]; the
security is in the wewear application protocol instead.

**(b) Wewear application auth** [P]: `0x10088f8c` (first call in wewear_app_init)
loads properties via `0x1013ddc2(key,buf,len)` + hex-decode `0x1012cab4`:
`APP_SECRET` 32 hex → 16 B at `0x1800d16b`; `APP_PID` 8 hex → 4 B at
`0x1800d167`; `APP_SESSION_KEY` 32 hex → 16 B at `0x1800d147`; copies 16 B
"key1" from `0x1801d190` to `0x180d84bc` and logs it. Shell strings
`GETSECRET`/`SETSECRET` at `0x1017d358`/`0x1017d362`.
Crypto (disasm `channel/ble/dis_wewear_auth.txt`): payload path is **AES-CBC
decrypt + padding check + CRC check** ("aes_cbc_decrypt fault", "not correct
fill", "crc check fail!", fn ~`0x10089748`); authkey derivation `0x10089a60` =
**sha256 over 48 B** (16 B random + 16 B random + 16 B APP_SECRET, update len
0x30 at `0x10089aa0`); session key `0x10089b50` = **sha256 over 32 B**
(nonce + authkey [I]), persisted back to `APP_SESSION_KEY` property
("SESSION_KEY init:", "CFG_APP_SESSION_KEY: %d"). This matches the WP2 toolkit
note (authkey = sha256(r1‖r2‖secret)[:16], session = sha256(nonce‖authkey)[:16],
AES-CBC fixed IV + CRC32-LE tail) — now with WP1 binary evidence for the hash
inputs; IV value, CRC variant, and exact handshake message order remain [U]
without tracing the full wewear state machine. **Implication:** a
Gadgetbridge-style companion on the stock channel must extract/know APP_SECRET
(per-device, provisioned; GETSECRET shell or pairing exchange [U]) and implement
this handshake — it cannot just write plaintext frames to FFF2.

**Coexistence — the hard constraint** [P]: manager state holds a **single conn
pointer** (`0x18022e20`+0). Connected callback `0x100ed954`: if state.conn
already set, logs **"Already connected"** (`0x100eda46`) and returns — the second
central is not adopted by the manager (not explicitly disconnected there, but
sppble/manager send, MTU state, and conn-speed all key off the single stored
conn; advertising restart/speed logic also assumes one link). Whether the
*stack* conn pool (`CONFIG_BT_MAX_CONN`) even allows a second LE connection, and
whether advertising continues while connected, is [U] — but at the manager layer
a second central is useless for stock services, and our own service would still
receive ATT writes at stack level only if the controller accepts the connection
and advertising is running. **Plan on: our companion replaces Nothing X as the
one connected central** (user disconnects/forgets in Nothing X, or companion
connects first after boot), unless we patch the connected callback + adv policy
in our patched app — possible in principle since we already patch the app, but
untested and it would also need MAX_CONN ≥ 2 in the stack config [U].

## 4. Decision + companion spec

**Own service via stock APIs: YES, with the coexistence caveat.** Evidence:
super-service precedent (runtime registration, plain callbacks, CCC cfg-changed
hooks); register impl appends handles dynamically and signals service-changed;
notify_cb/write-callback shapes are standard Zephyr; no encryption perm needed
unless we choose it. Constraints:

- **Lifetime**: no unregister ⇒ service + attrs + UUID structs + CCC storage must
  live in persistent RAM for the boot session. Loader image is freed on view
  exit, so allocate from stock malloc (`0x1013de53`, per `reverse/common/stock.h`)
  and intentionally leak, or register once from a persistent shim. Re-registering
  on every app launch would append duplicate services/handles — guard with a
  magic in a known RAM cell / check existing handles [design decision].
- **RAM cost**: attrs 20 B × n (6 attrs = 120 B) + 2×128-bit UUID structs
  (20 B each) + chrc structs (8 B each) + CCC struct + svc/desc ≈ <512 B [P sizes].
- **CCC ceiling**: 8 cfg entries total across stack [I]; stock already uses
  several (battery, service-changed, sppble ×6, super ×2 — but entries are
  per-subscription, allocated on subscribe). Our 1 CCC should fit; if the store
  is full, subscribe fails silently-ish [U]. Mitigation: none known short of
  patching; verify on hardware/emulator peer.
- **Timing**: register after manager init (super service registers inside it).
  Registering while a central is connected triggers service-changed indication
  ([I] `0x100faa5c`) ⇒ central must rediscover; Android caches services —
  companion should `refresh()`/rediscover if our UUID is missing. Cleanest:
  register at loader/app start before companion connects.
- **Threading**: write callback runs in BT RX context [I, Zephyr]; copy frame to
  a ring and return promptly; notify from app thread via notify_cb wrapper
  (locked wrapper layer is the safe entry). Handle -12 (no buffer) as
  backpressure: retry after short sleep, never spin.
- **MTU**: frames are 128 B; require negotiated MTU ≥131, else fragment above
  GATT (not in current wire format) or refuse. Watch initiates exchange to its
  cap 247, but Android may cap lower; companion also `requestMtu(247)`.

**Android companion — own-service case:**
1. Scan: filter by manufacturer data (contains BT_MAC+APP_PID [P]) and/or device
   name [U exact name/adv UUID16 value — capture on hardware]; our service UUID
   will **not** be in adv data (adv template is stock; patching adv data is
   possible but separate work). So scan unfiltered-by-service, match name/manuf,
   then discover.
2. Connect (LE, autoConnect=false first time), `requestMtu(247)` immediately,
   wait for MTU callback (watch also initiates exchange; accept ≥131, prefer 247).
3. Discover services; find our 128-bit service; if absent (registered after
   connect / cached DB), force refresh + rediscover once.
4. Subscribe: write CCC 0x0001 on notify char (perm 3 in our design ⇒ no bonding
   needed). Optionally bond (Just Works) only if we set encrypt perms — v1: don't.
5. Uplink: write-without-response to write char (props 0x0c), one 128 B frame per
   write; pace by `onCharacteristicWrite` / write queue, not blind flooding.
6. Downlink: notifications, one frame each; reassemble by existing
   type/turn/seq/crc16 framing (unchanged from mailbox).
7. Reconnect: remember MAC (adv manuf data carries it), direct connect; CCC
   subscription is not persistent without bonding (BT_CCC persistence exists for
   bonded peers [I]) ⇒ re-subscribe every connection. Handle "Already connected"
   case: if Nothing X holds the link, our connection will either fail or be
   ignored by manager — surface "disconnect Nothing X" UX. [U exact failure mode]

**Tunnel-through-stock case (fallback only):** use FFF0 wewear (write FFF2,
notify FFF1, subscribe CCC perm 3): must implement wewear framing + AES-CBC +
authkey/session handshake with per-device APP_SECRET (§3b), coexist/conflict
with Nothing X on the same chars, and demultiplex from real wewear traffic.
FFD3 (super test char, write+notify, perm 3, CCC perm 3) is a tempting
plaintext tunnel, but its write cb only logs ("Test write len %d") and nothing
forwards payloads to an app — usable only if we patch that callback in our
patched app, at which point registering our own service is cleaner. FFD2 CCC
needs encrypted link. **Recommendation: own service; FFD3-callback-patch as
plan B if registration proves impossible on hardware.**

## 5. Throughput reality check vs CHANNEL.md

CHANNEL.md assumed MTU 247 + 30 ms interval, 1 frame/interval ≈ 3.9 KB/s,
TTS downlink 8 KB/s needs ~2.1 frames/interval, MTU 23 impractical. Findings:

- **MTU 247 cap confirmed** [P]; 128 B frame = 1 notification with 116 B headroom.
  Could even pack 1 frame + piggyback, or grow frame to ≤244 B later.
- **Interval**: PPCP asks 30–50 ms, but manager conn-speed table includes
  7.5–18.75 ms (speed0) and 18.75 ms fixed (speed3) [P]. If speed0/3 is used
  during active transfer, 1 frame/interval = 6.8–17 KB/s — TTS 8 KB/s fits at
  1 frame/interval at ≤15.6 ms, or 2/interval at 30 ms. Which speed the manager
  picks when, and whether Android grants it, is [U].
- **Notifications per interval / TX queue depth**: not directly measured.
  Evidence: notify alloc failure returns -12 (finite ATT/HCI buffer pool;
  "alloc hci tx rbuf failed" string); EATT multiple-notification coalescing
  exists behind a conn flag (who sets it [U]) — if enabled, several frames can
  ride one PDU. Sppble stream bufs are 5000 B (10000 for fe00) and manager send
  caps at mtu-3 with the stream layer chunking above [I] — stock design clearly
  expects multi-notification streaming (OTA/FTP/watchfaces), so ≥2–4
  notifications/interval is plausible but **unproven**.
- Caption record 2.8–4.4 KB = 22–35 frames: at 30 ms × 2/interval ≈ 0.33–0.53 s;
  at 1/interval ≈ 0.66–1.05 s. Audio uplink 4 KB/s = 32 frames/s: needs
  1/interval @30 ms (33/s, marginal) or faster interval / 2 per interval.
  **Verdict: CHANNEL.md estimates are sound; the swing factors are negotiated
  interval and notifications-per-interval, both hardware-measurable in an
  afternoon once a companion exists.** Design the shim with a small TX queue +
  -12 backpressure + optional 2-frames-per-PDU packing if MTU allows (256 > 244,
  so no — packing needs smaller frames; skip).

## 6. Shim skeleton (optional, UNPROVEN)

`channel/ble/ble_shim.h` / `ble_shim.c`: freestanding thumbv7em skeleton against
wrapper addresses (register `0x101421b1`, notify_cb `0x1014220b`, get_mtu
`0x101421cd`, manager register `0x100ee179`, malloc `0x1013de53`), frame
interface `ble_shim_send/recv` matching the loader mailbox shim (≤128 B frames).
Compile-check only; **never run, not proven to register/notify on emulator or
hardware.**

## 7. Unverified + next experiment

Unverified [U]: physical install/OTA/rollback; real BLE behaviour of any kind;
user's watch fw version (patch locked to 11.0.0.57) and charger; adv device
name + adv UUID16 value + flags byte; `CONFIG_BT_MAX_CONN` and whether
advertising runs while connected (second-central at stack level); CCC cfg store
exact capacity/semantics; EATT flag setter; TX buffer pool depth /
notifications-per-interval; active conn-speed selection; PHY (2M?) and DLE
values; wewear IV/CRC/handshake order and APP_SECRET provisioning; unregister
(absent in binary — assumed permanent); write-callback thread context/stack size;
whether register-after-connect service-changed indication reaches Android and
forces rediscovery; manager behaviour when our companion is the connected
central but wewear auth never happens (timeouts? adv restart? "busy" flag
state+0x100).

**Next experiment (pick one):**

A. *Emulator virtual BLE peer*: QEMU `wp1-hci` H4 chardev exists but has no radio
backend/peer — host must emulate controller + central + ATT + SMP (e.g.
Netsim-style loopback). Prerequisites: H4 framing spec from emulator code,
HCI command set the stack issues at init (DLE/PHY reads), a minimal ATT server
peer script. Payoff: prove register/notify/write-callback + MTU exchange
without hardware. Cost: high; SMP/Just-Works emulation is the long pole, and
our v1 design needs no bonding, so a no-pairing ATT peer may suffice.

B. *Hardware (preferred when prerequisites met)*: prerequisites = charger +
watch on, fw confirmed 11.0.0.57, rollback evidence for patched app, explicit
go from user. Steps: (1) passive scan capture (name, adv UUID, manuf data,
interval); (2) connect with a generic BLE explorer, request MTU 247, dump GATT
DB, confirm inventory + FFD3 write/notify behaviour; (3) test second-central
while Nothing X connected; (4) only then flash patched app with shim
registering our service and measure interval/notifications-per-interval/-12
backpressure with caption-sized bursts. Steps 1–3 need no flashing and answer
most [U] items above.
