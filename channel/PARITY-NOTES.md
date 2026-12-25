# Charm parity additions — protocol + persistence notes (WP1 emulator)

Date: 2026-12-25. Emulator only; no physical watch/flash/OTA/BLE.
Proof: `channel/run_parity.py`, log `channel/logs/parity.log`,
summary `channel/logs/parity-summary.json`, screenshots
`reverse/shots/muse-parity/`. Regression: `channel/run_channel.py`.

App image 15,904 B of the upstream 16 KiB WP1 allowance
(`validateWp1App` passes; **no validator deviation** — the caption
arena shrank 8192→4608 B to fit; largest proven records: caption
4449 B, history×3 3356 B, approval 3599 B, transcript 2250 B).
Loader image 7,157 B (`validateWp1Loader` passes).

## Wire types added (0x60+ range)

Bitmaps reuse the reliable CAPTION stream (window/ACK/retransmit
unchanged); purpose rides in flags bits 1–2 (bit 0 = FLAG_LAST):
0 caption, 1 approval card, 2 history, 3 notes transcript. All
bitmaps are phone-rendered Vazirmatn A4 records, same as captions.
The watch keeps one 4608 B arena shared by caption/approval/
history/transcript (screens are exclusive; a new bitmap replaces
the previous purpose).

| Type | Name | Direction | Payload |
|---|---|---|---|
| 0x60 | APPROVAL_REQ | phone→watch | id u16, kind u8; card bitmap follows as CAPTION purpose=1, card pops over any screen |
| 0x61 | APPROVAL_DECISION | watch→phone | id u16, decision u8 (1 approve / 0 deny); tap YES (right, green) / NO (left, red) |
| 0x63 | HISTORY_META | phone→watch | count u8; entries bitmap follows as CAPTION purpose=2 (one combined multi-line record, shown on swipe-down with `LIVE xN`) |
| 0x64/0x65 | NOTE_START / NOTE_STOP | watch→phone | empty; transcript returns as CAPTION purpose=3, shown on notes screen |
| 0x66 | QUEUE_ITEM | watch→phone | qseq u16, kind u8 (1 phone camera, 2 phone location, 3 note marker), arg u16 |
| 0x67 | QUEUE_ACK | phone→watch | qseq u16 |

Link liveness: the watch marks the link down after 15 s without any
received frame (stub PINGs keep it up), shows `OFFLINE`, resumes
HELLO every 1.5 s; a returning phone HELLO/HELLO_ACK resyncs and
queue flushing resumes. The stub also auto-answers watch HELLOs in
`pump()` and ACKs QUEUE_ITEMs (acting only on first sight of a
qseq; camera/location kinds also get the placeholder PHONE_RESP).

## Offline queue semantics

Store-and-forward, always: phone-camera/location corner taps and
offline note-record enqueue a persisted entry (`Qn` badge on
screen); the head entry is sent when connected, retried every 3 s
until QUEUE_ACK, one in flight ⇒ strict order, no loss across
disconnect or app exit/relaunch. Online this is immediate (the
existing PHONE_REQ direct path is replaced; stub still answers
PHONE_REQ for compatibility).

## Persistence mechanism + limits (honest)

Stock FS write is **not safely reachable** from what is proven:
whether the FAT app volume mounts at `/NOR:/` for `fs_open` is
unproven (reverse/notes-stock-app.md: mount unproven, no FS/KV
entry points pinned), and the loader's FAT access is read-only XIP
parsing. A PSRAM retained blob was tried first and **failed**: the
mailbox PSRAM region is clobbered between app launches
(`guest_epoch` resets to 1 on relaunch, parity run 2026-12-25), so
PSRAM does not survive exit/relaunch in this emulator.

What works: a preallocated file **`W1STOR.BIN`** (4 KiB, injected
into the NOR app volume at build time by `reverse/build.py
channel`). The loader locates its first cluster with the same
read-only FAT parse as W1DAT.BIN, then reads/writes the blob
inside that file's own clusters through the uncached XIP alias
(`fat_base + 0x4000000`), exposed as Api +84 `store_read` / +88
`store_write` (table abi_minor 2; old offsets unchanged). Layout:
magic `MRT1`, len, byte-sum checksum, ≤64 B data; app blob (48 B)
= settings (accent, caption timeout, mute default) + queue
(≤8 entries) + next qseq. FAT metadata is never modified.

- Survives: app exit/relaunch and stub disconnect — **proven**:
  3 queued items flushed in order (qseq 1 camera, 2 location,
  3 note) after relaunch+reconnect, each QUEUE_ACKed; changed
  accent (cyan) + caption timeout (10 s) still set after relaunch
  (screenshots 21/22).
- Does **not** survive: QEMU restart (emulator NOR is RAM-backed;
  the host NOR image file is never touched — no host-file faking),
  reboot, or power loss. On physical hardware, XIP-alias writes
  would not program flash; real persistence still needs the stock
  FS/KV write path or a reserved NOR sector with erase handling.

## Side-button talk: blocker evidence + fallback

Intercept is impossible from app/loader as built: the stock
framework owns the side button and deletes the view; the shim
handler (reverse/shim/shim.c) only ever calls `loader_key(2)`
pause on cmd8 and `loader_key(3)` resume on cmd7 — **no call site
for key(1) exists**; cmd4 (delete) calls `loader_stop()`, which
pushes a BUTTON event solely to wake the app thread so it returns
before teardown. By the time the app sees BUTTON, the view is
already being deleted and stock nav is leaving; refusing to return
only leaks the loader image on a dead screen. Real intercept needs
patching the stock button/nav handler (address not pinned, shim
outside this stage's ownership).

Fallback implemented (Charm model on touch): **hold avatar ≥500 ms
= start conversation, tap again while listening = end utterance**
(early PTT_STOP with true frame/sample totals); tap while
thinking/speaking cancels; side button remains the clean exit.
Loader now forwards LVGL PRESSING as TOUCH_MOVE (event kind 3) so
a swipe (finger moves >24 px) cannot trigger hold-talk — this bug
was caught in the first parity run. Note: PTT_START delivery to
the stub lagged the physical release in the log (mailbox polling);
the listening screenshot + early-stop frame count (<79) are the
proof, not the arrival timestamp.

## UI additions

Swipe up = menu (NOTES / GAME / SETTINGS), swipe down = history
(live bitmap when synced, baked list otherwise). Notes: REC/STOP
button, transcript bitmap. Minigame: tap-the-disc, 30 s, score +
countdown, X corner exits, tap restarts after time-up. Settings:
accent (orange/cyan/green/pink, applied to halo/menu immediately),
caption timeout (3/6/10 s speaking deadline), mute default
(applied immediately and at startup); every change is saved to the
retained store. Menu/game/settings labels are ASCII (loader 8×8
font); all Persian content (approval/history/transcript/captions)
is phone-rendered Vazirmatn bitmaps with correct RTL/joining,
verified by viewing screenshots.

## Unverified

Everything physical (install/OTA/rollback, real BLE/mic/speaker,
PSRAM retention in sleep, heap headroom on hardware), stock FS/KV
write path, side-button intercept (needs stock nav patch), real
phone camera/GPS/STT (stub placeholders/transcript), approval
expiry/multi-card queueing (one card at a time; a second
APPROVAL_REQ overwrites), history entries as separate records
(batch bitmap instead), queue kinds beyond camera/location/note.
