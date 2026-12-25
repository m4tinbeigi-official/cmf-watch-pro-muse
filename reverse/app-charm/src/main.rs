//! Muse Charm UI for WP1 (CMF Watch Pro 1st gen), Milestone A.
//!
//! Charm-style: the whole screen is an animated avatar face
//! (original elderly-scientist character, phone-rendered palette+RLE
//! bitmap frames in W1DAT.BIN), one-press voice-first flow, minimal
//! Persian Vazirmatn captions (A4 bitmap records).  All bitmaps are
//! blitted through the loader's private Api extension (+72 blit_a4,
//! +76 data_blit, +80 data_info; table abi_minor 1, package header
//! abi_minor stays 0).  Record order contract:
//! phone-stub/render_fa.py CHARM_TEXT + avatar.FRAMES.
//!
//! Gesture map (emulator): tap avatar = start conversation, tap again
//! while listening = end utterance; HOLD avatar (>=500 ms) = Charm
//! main-button talk start, tap again ends.  The physical side button
//! cannot be intercepted from here: stock nav handles it and deletes
//! the view (shim cmd4 -> loader_stop pushes BUTTON only to wake the
//! app to return; shim never calls loader key(1)).  Side button stays
//! the clean exit.  See channel/PARITY-NOTES.md.
//! Swipe up = menu (notes / minigame / settings); approval cards,
//! live history sync, notes transcript, offline queue + settings in
//! the loader retained store (PSRAM; survives exit/relaunch, not
//! reboot).
//! Corner tap (top-left) = mute toggle.  Swipe down = history,
//! swipe up = notes/tasks (no camera on WP1); tap/swipe returns home.
//!
//! Flow: idle -(tap)-> listening -(tap)-> thinking (1.6 s) ->
//! speaking (3.6 s, mouth frames) -> idle.  Muted + avatar tap ->
//! error/offline frame for 2 s.  Animation by millis() frame switch.
#![no_std]
#![no_main]

use core::panic::PanicInfo;

#[panic_handler]
fn panic(_: &PanicInfo) -> ! {
    loop {}
}

#[used]
#[unsafe(no_mangle)]
pub static WP2_ABI_MINOR: u16 = 0;

#[repr(C)]
#[derive(Clone, Copy, Default)]
pub struct Event {
    pub kind: u8,
    pub _pad: u8,
    pub x: i16,
    pub y: i16,
    pub delta: i16,
}

pub const TOUCH_DOWN: u8 = 1;
pub const TOUCH_UP: u8 = 2;
pub const TOUCH_MOVE: u8 = 3;
pub const BUTTON: u8 = 4;
pub const PAUSE: u8 = 5;
pub const RESUME: u8 = 6;

#[repr(C)]
pub struct Api {
    pub abi: u16,
    pub abi_minor: u16,
    pub width: u16,
    pub height: u16,
    pub fill_rect: extern "C" fn(x: i16, y: i16, w: u16, h: u16, rgb565: u16),
    pub draw_text: extern "C" fn(x: i16, y: i16, text: *const u8, len: usize, rgb565: u16),
    pub present: extern "C" fn(),
    pub next_event: extern "C" fn(event: *mut Event, timeout_ms: u32) -> bool,
    pub motor: extern "C" fn(duty_permille: u16, freq_hz: u16) -> i32,
    pub millis: extern "C" fn() -> u32,
    pub exit: extern "C" fn(code: i32) -> !,
    pub send_msg: extern "C" fn(buf: *const u8, len: u32) -> i32,
    pub recv_msg: extern "C" fn(buf: *mut u8, cap: u32, timeout_ms: u32) -> i32,
    pub load_data: extern "C" fn() -> i32,
    pub save_data: extern "C" fn() -> i32,
    pub get_time: extern "C" fn() -> i32,
    pub get_battery: extern "C" fn() -> i32,
    pub screen_on: extern "C" fn() -> i32,
    pub lv_submit: extern "C" fn() -> i32,
    pub own_back: extern "C" fn(on: i32) -> i32,
    pub blit_a4: extern "C" fn(x: i16, y: i16, w: u16, h: u16, data: *const u8, fg: u16) -> i32,
    pub data_blit: extern "C" fn(index: u16, x: i16, y: i16, fg: u16) -> i32,
    pub data_info: extern "C" fn(index: u16, w: *mut u16, h: *mut u16) -> i32,
    pub store_read: extern "C" fn(buf: *mut u8, cap: u32) -> i32,
    pub store_write: extern "C" fn(buf: *const u8, len: u32) -> i32,
}

const _: () = assert!(core::mem::offset_of!(Api, blit_a4) == 72);
const _: () = assert!(core::mem::size_of::<Api>() == 92);

impl Api {
    fn rect(&self, x: i16, y: i16, w: u16, h: u16, color: u16) {
        (self.fill_rect)(x, y, w, h, color);
    }
    fn text(&self, x: i16, y: i16, s: &str, color: u16) {
        self.bytes(x, y, s.as_bytes(), color);
    }
    fn bytes(&self, x: i16, y: i16, b: &[u8], color: u16) {
        (self.draw_text)(x, y, b.as_ptr(), b.len(), color);
    }
    fn event(&self, timeout_ms: u32) -> Option<Event> {
        let mut e = Event::default();
        if (self.next_event)(&mut e, timeout_ms) {
            Some(e)
        } else {
            None
        }
    }
    fn now(&self) -> u32 {
        (self.millis)()
    }
    fn info(&self, index: u16) -> Option<(i16, i16)> {
        let (mut w, mut h) = (0u16, 0u16);
        if (self.data_info)(index, &mut w, &mut h) == 0 {
            Some((w as i16, h as i16))
        } else {
            None
        }
    }
    fn blit(&self, index: u16, x: i16, y: i16) {
        (self.data_blit)(index, x, y, 0);
    }
    /// Blit a text record centred horizontally at top y.
    fn blit_centered(&self, index: u16, y: i16) {
        if let Some((w, _)) = self.info(index) {
            self.blit(index, (W - w) / 2, y);
        }
    }
    /// Blit a text record right-aligned (RTL) ending at x=394.
    fn blit_right(&self, index: u16, y: i16) {
        if let Some((w, _)) = self.info(index) {
            self.blit(index, W - 16 - w, y);
        }
    }
    fn disc(&self, cx: i16, cy: i16, r: i16, color: u16) {
        let mut dy = -r;
        while dy <= r {
            let mut hw = r;
            while hw > 0 && hw * hw + dy * dy > r * r {
                hw -= 1;
            }
            self.rect(cx - hw, cy + dy, (2 * hw + 1) as u16, 1, color);
            dy += 1;
        }
    }
}

// ---- layout / colours ----
const W: i16 = 410;
const H: i16 = 502;
const BG: u16 = 0x0861;
const HALO: u16 = 0x10A2;
const ACCENT: u16 = 0xFD20;
const CYAN: u16 = 0x35BC; // approx #35C4DC in 565
const GREEN: u16 = 0x264E;
const RED: u16 = 0xE8A5;
const MUTED: u16 = 0xAD55;
const WHITE: u16 = 0xFFFF;

const AVATAR_W: i16 = 340;
const AVATAR_X: i16 = (W - AVATAR_W) / 2; // 35
const AVATAR_Y: i16 = 26;
const CAPTION_Y: i16 = 430;
const MUTE_CX: i16 = 36;
const MUTE_CY: i16 = 36;
const MUTE_R: i16 = 26;

// W1DAT record indices (contract with phone-stub/render_fa.py)
const F_IDLE: u16 = 0;
const F_BLINK: u16 = 1;
const F_LISTEN_A: u16 = 2;
const F_LISTEN_B: u16 = 3;
const F_THINK_A: u16 = 4;
const F_THINK_B: u16 = 5;
const F_SPEAK_A: u16 = 6;
const F_SPEAK_B: u16 = 7;
const F_MUTED: u16 = 8;
const F_ERROR: u16 = 9;
const CAP_IDLE: u16 = 10;
const CAP_LISTEN: u16 = 11;
const CAP_THINK: u16 = 12;
const CAP_SPEAK: u16 = 13;
const CAP_MUTED: u16 = 14;
const CAP_ERROR: u16 = 15;
const HIST_TITLE: u16 = 16;
const HIST_BODY: u16 = 17;
const NOTES_TITLE: u16 = 18;
const NOTES_BODY: u16 = 19;
const HINT: u16 = 20;

// ---- host channel (loader send_msg/recv_msg, <=128 B frames) ----
// Frame: type u8, flags u8, turn u16, seq u16, payload_len u16,
// payload[<=118], crc16-ccitt u16 LE over header+payload.
// Same framing as the planned BLE GATT host messages; in the emulator
// the loader transport is a PSRAM mailbox (see CHANNEL.md).
const F_HELLO: u8 = 0x01;
const F_HELLO_ACK: u8 = 0x02;
const F_PTT_START: u8 = 0x10;
const F_AUDIO_UP: u8 = 0x11;
const F_PTT_STOP: u8 = 0x12;
const F_PTT_CANCEL: u8 = 0x13;
const F_STATE: u8 = 0x20;
const F_TTS_START: u8 = 0x23;
const F_AUDIO_DOWN: u8 = 0x24;
const F_TTS_END: u8 = 0x25;
const F_PLAY_DONE: u8 = 0x26;
const F_CAPTION: u8 = 0x40;
const F_ACK: u8 = 0x41;
const F_PHONE_RESP: u8 = 0x51; // phone->watch: kind, req_id, status, meta
const F_PING: u8 = 0x31;
const F_PONG: u8 = 0x32;
// parity wire types (0x60+; channel/PARITY-NOTES.md).  Bitmaps for
// approval/history/transcript reuse the CAPTION reliable stream with
// purpose in flags bits 1-2: 0 caption, 1 approval, 2 history,
// 3 notes transcript.  Bit 0 remains FLAG_LAST.
const F_APPROVAL_REQ: u8 = 0x60; // phone->watch: id u16, kind u8
const F_APPROVAL_DECISION: u8 = 0x61; // watch->phone: id u16, dec u8
const F_HISTORY_META: u8 = 0x63; // phone->watch: count u8
const F_NOTE_START: u8 = 0x64; // watch->phone
const F_NOTE_STOP: u8 = 0x65; // watch->phone
const F_QUEUE_ITEM: u8 = 0x66; // watch->phone: qseq u16, kind u8, arg u16
const F_QUEUE_ACK: u8 = 0x67; // phone->watch: qseq u16
const LINK_TIMEOUT_MS: u32 = 15000; // silence => link down, queue mode
const PAYLOAD_MAX: usize = 118;
// Caption arena: 4608 B keeps the whole image inside the upstream
// 16 KiB WP1 app allowance (no validator deviation).  Largest proven
// records: caption 4449 B, history x3 3356 B, approval 3599 B.
const CAP_MAX: usize = 4608;
const MIC_FRAMES: u16 = 79; // simulated mic: 79 x 236 samples @8k = 2.33 s

fn crc16(data: &[u8]) -> u16 {
    let mut crc: u16 = 0xFFFF;
    for &b in data {
        crc ^= (b as u16) << 8;
        for _ in 0..8 {
            crc = if crc & 0x8000 != 0 { (crc << 1) ^ 0x1021 } else { crc << 1 };
        }
    }
    crc
}

fn crc32_update(mut crc: u32, data: &[u8]) -> u32 {
    for &b in data {
        crc ^= b as u32;
        for _ in 0..8 {
            crc = (crc >> 1) ^ (0xEDB88320 & 0u32.wrapping_sub(crc & 1));
        }
    }
    crc
}

// IMA-ADPCM (standard step/index tables)
const ADPCM_STEP: [i16; 89] = [
    7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41, 45,
    50, 55, 60, 66, 73, 80, 88, 97, 107, 118, 130, 143, 157, 173, 190, 209, 230,
    253, 279, 307, 337, 371, 408, 449, 494, 544, 598, 658, 724, 796, 876, 963,
    1060, 1166, 1282, 1411, 1552, 1707, 1878, 2066, 2272, 2499, 2749, 3024,
    3327, 3660, 4026, 4428, 4871, 5358, 5894, 6484, 7132, 7845, 8630, 9493,
    10442, 11487, 12635, 13899, 15289, 16818, 18500, 20350, 22385, 24623,
    27086, 29794, 32767,
];
const ADPCM_INDEX: [i8; 16] = [-1, -1, -1, -1, 2, 4, 6, 8, -1, -1, -1, -1, 2, 4, 6, 8];

struct Adpcm {
    pred: i32,
    idx: i32,
}

impl Adpcm {
    fn new() -> Self {
        Adpcm { pred: 0, idx: 0 }
    }
    fn step(&mut self, code: u8) -> i16 {
        let step = ADPCM_STEP[self.idx as usize] as i32;
        let mut diff = step >> 3;
        if code & 4 != 0 { diff += step; }
        if code & 2 != 0 { diff += step >> 1; }
        if code & 1 != 0 { diff += step >> 2; }
        if code & 8 != 0 { self.pred -= diff; } else { self.pred += diff; }
        self.pred = self.pred.clamp(-32768, 32767);
        self.idx = (self.idx + ADPCM_INDEX[code as usize] as i32).clamp(0, 88);
        self.pred as i16
    }
    fn encode(&mut self, sample: i32) -> u8 {
        let step = ADPCM_STEP[self.idx as usize] as i32;
        let mut diff = sample - self.pred;
        let mut code = 0u8;
        if diff < 0 {
            code = 8;
            diff = -diff;
        }
        if diff >= step {
            code |= 4;
            diff -= step;
        }
        if diff >= step >> 1 {
            code |= 2;
            diff -= step >> 1;
        }
        if diff >= step >> 2 {
            code |= 1;
        }
        self.step(code);
        code
    }
}

static mut CAP_BUF: [u8; CAP_MAX] = [0; CAP_MAX];

struct Chan {
    connected: bool,
    turn: u16,
    last_hello: u32,
    // caption reassembly (reliable stream)
    cap_active: bool,
    cap_ready: bool,
    cap_total: u32,
    cap_crc: u32,
    cap_chunks: u16,
    cap_got: [u64; 2],
    cap_w: u16,
    cap_h: u16,
    cap_fg: u16,
    // simulated mic uplink
    up_left: u16,
    up_seq: u16,
    enc: Adpcm,
    sample_idx: u32,
    // downlink audio accounting
    down_active: bool,
    down_frames: u16,
    down_samples: u32,
    down_crc: u32,
    dec: Adpcm,
    // phone-provided capability requests (camera/GPS via phone)
    phone_req: u16,
    phone_last_kind: u8,
    phone_last_status: u8,
    // parity state
    last_rx: u32,
    cap_purpose: u8,
    approval_id: u16,
    hist_count: u8,
    hold_mode: bool,
    mic_div: bool,
}

impl Chan {
    fn new() -> Self {
        Chan {
            connected: false,
            turn: 0,
            last_hello: 0,
            cap_active: false,
            cap_ready: false,
            cap_total: 0,
            cap_crc: 0,
            cap_chunks: 0,
            cap_got: [0; 2],
            cap_w: 0,
            cap_h: 0,
            cap_fg: 0,
            up_left: 0,
            up_seq: 0,
            enc: Adpcm::new(),
            sample_idx: 0,
            down_active: false,
            down_frames: 0,
            down_samples: 0,
            down_crc: 0xFFFF_FFFF,
            dec: Adpcm::new(),
            phone_req: 0,
            phone_last_kind: 0,
            phone_last_status: 0,
            last_rx: 0,
            cap_purpose: 0,
            approval_id: 0,
            hist_count: 0,
            hold_mode: false,
            mic_div: false,
        }
    }

    fn send(&self, api: &Api, ftype: u8, flags: u8, seq: u16, payload: &[u8]) -> bool {
        let mut frame = [0u8; 128];
        let n = payload.len().min(PAYLOAD_MAX);
        frame[0] = ftype;
        frame[1] = flags;
        frame[2..4].copy_from_slice(&self.turn.to_le_bytes());
        frame[4..6].copy_from_slice(&seq.to_le_bytes());
        frame[6..8].copy_from_slice(&(n as u16).to_le_bytes());
        frame[8..8 + n].copy_from_slice(&payload[..n]);
        let crc = crc16(&frame[..8 + n]);
        frame[8 + n..10 + n].copy_from_slice(&crc.to_le_bytes());
        (api.send_msg)(frame.as_ptr(), (10 + n) as u32) == (10 + n) as i32
    }

    fn send_ack(&self, api: &Api, acked_type: u8, base: u16, bitmap: u32, status: u8) {
        let mut p = [0u8; 8];
        p[0] = acked_type;
        p[1..3].copy_from_slice(&base.to_le_bytes());
        p[3..7].copy_from_slice(&bitmap.to_le_bytes());
        p[7] = status;
        self.send(api, F_ACK, 0, 0, &p);
    }

    fn caption_ack(&self, api: &Api, status: u8) {
        // base = contiguous chunks from 0; bitmap = next 32 after base
        let mut base = 0u16;
        while base < self.cap_chunks && self.chunk_got(base) {
            base += 1;
        }
        let mut bitmap = 0u32;
        for i in 0..32u16 {
            if base + i < self.cap_chunks && self.chunk_got(base + i) {
                bitmap |= 1u32 << i;
            }
        }
        self.send_ack(api, F_CAPTION, base, bitmap, status);
    }

    fn chunk_got(&self, seq: u16) -> bool {
        seq < 128 && (self.cap_got[(seq / 64) as usize] >> (seq % 64)) & 1 == 1
    }

    fn caption_chunk(&mut self, api: &Api, seq: u16, flags: u8, payload: &[u8]) {
        if seq == 0 {
            if payload.len() < 8 {
                self.send_ack(api, F_CAPTION, 0, 0, 2);
                return;
            }
            let total = u32::from_le_bytes(payload[0..4].try_into().unwrap());
            let crc = u32::from_le_bytes(payload[4..8].try_into().unwrap());
            if total == 0 || total as usize > CAP_MAX {
                self.send_ack(api, F_CAPTION, 0, 0, 3);
                return;
            }
            // new caption stream (also the resync point after reconnect)
            self.cap_purpose = (flags >> 1) & 3;
            self.cap_active = true;
            self.cap_ready = false;
            self.cap_total = total;
            self.cap_crc = crc;
            self.cap_got = [0; 2];
            let data_total = total as usize;
            self.cap_chunks = if data_total <= PAYLOAD_MAX - 8 {
                1
            } else {
                1 + ((data_total - (PAYLOAD_MAX - 8) + PAYLOAD_MAX - 1)
                    / PAYLOAD_MAX) as u16
            };
            let data = &payload[8..];
            unsafe {
                CAP_BUF[..data.len()].copy_from_slice(data);
            }
            self.cap_got[0] |= 1;
        } else {
            if !self.cap_active || seq >= self.cap_chunks || seq >= 128 {
                self.caption_ack(api, 2);
                return;
            }
            let off = (PAYLOAD_MAX - 8) + (seq as usize - 1) * PAYLOAD_MAX;
            if off + payload.len() > self.cap_total as usize {
                self.caption_ack(api, 2);
                return;
            }
            unsafe {
                CAP_BUF[off..off + payload.len()].copy_from_slice(payload);
            }
            self.cap_got[(seq / 64) as usize] |= 1u64 << (seq % 64);
        }
        self.caption_ack(api, 0);
        // complete?
        let mut all = self.cap_active;
        for s in 0..self.cap_chunks {
            if !self.chunk_got(s) {
                all = false;
                break;
            }
        }
        if all {
            let crc = unsafe {
                crc32_update(0xFFFF_FFFF, &CAP_BUF[..self.cap_total as usize])
                    ^ 0xFFFF_FFFF
            };
            if crc == self.cap_crc && self.cap_total >= 24 {
                unsafe {
                    self.cap_w = u16::from_le_bytes([CAP_BUF[8], CAP_BUF[9]]);
                    self.cap_h = u16::from_le_bytes([CAP_BUF[10], CAP_BUF[11]]);
                    self.cap_fg = u16::from_le_bytes([CAP_BUF[12], CAP_BUF[13]]);
                }
                self.cap_ready = true;
                self.cap_active = false;
            } else {
                // whole-record CRC mismatch: ask for full resend
                self.cap_got = [0; 2];
                self.caption_ack(api, 4);
            }
        }
    }

    /// One simulated-mic ADPCM frame (synthetic 440 Hz tone, real
    /// IMA-ADPCM encoding; physical mic capture is future loader work).
    fn mic_frame(&mut self, api: &Api) {
        let mut payload = [0u8; PAYLOAD_MAX];
        for i in 0..PAYLOAD_MAX {
            let mut nibbles = 0u8;
            for half in 0..2 {
                let n = self.sample_idx;
                self.sample_idx += 1;
                // triangle wave ~440 Hz at 8 kHz (simulated mic)
                let phase = (n * 55) % 1000;
                let tri = if phase < 500 { phase as i32 - 250 }
                          else { 750 - phase as i32 };
                let sample = tri * 16;
                let code = self.enc.encode(sample);
                if half == 0 {
                    nibbles = code;
                } else {
                    nibbles |= code << 4;
                }
            }
            payload[i] = nibbles;
        }
        let flags = if self.up_left == 1 { 1 } else { 0 };
        self.send(api, F_AUDIO_UP, flags, self.up_seq, &payload);
        self.up_seq += 1;
        self.up_left -= 1;
    }
}

#[derive(Clone, Copy, PartialEq)]
enum Screen {
    Home,
    History,
    Notes,
    Approval,
    Menu,
    Game,
    Settings,
}

const ACCENTS: [u16; 4] = [ACCENT, CYAN, GREEN, 0xF81F]; // orange/cyan/green/pink
const TIMEOUTS: [u32; 3] = [3000, 6000, 10000]; // speaking caption ms
const Q_MAX: usize = 8;
// queue kinds: 1 phone camera, 2 phone location, 3 note marker
#[derive(Clone, Copy)]
struct QItem {
    qseq: u16,
    kind: u8,
    arg: u16,
}

/// Menu/settings rows: y bands 110/228/346 (118 px pitch).
fn row_of(y: i16) -> u8 {
    if y < 228 { 0 } else if y < 346 { 1 } else { 2 }
}

#[derive(Clone, Copy, PartialEq)]
enum State {
    Idle,
    Listening,
    Thinking,
    Speaking,
}

struct App {
    screen: Screen,
    state: State,
    muted: bool,
    deadline: u32,   // speaking end (millis); 0 = host-driven, no local end
    error_until: u32,
    chan: Chan,
    // settings (persisted in retained store)
    accent_idx: u8,
    timeout_idx: u8,
    mute_default: bool,
    // offline queue (persisted; store-and-forward, ACK removes head)
    queue: [QItem; Q_MAX],
    q_count: usize,
    next_qseq: u16,
    q_sent_at: u32, // last QUEUE_ITEM transmission (retry timer)
    // notes
    note_recording: bool,
    // minigame: tap the moving disc before the timer ends
    game_score: u16,
    game_miss: u16,
    game_tx: i16,
    game_ty: i16,
    game_end: u32,
    game_rng: u32,
}

impl App {
    fn accent(&self) -> u16 {
        ACCENTS[(self.accent_idx & 3) as usize]
    }
    fn caption_timeout(&self) -> u32 {
        TIMEOUTS[(self.timeout_idx % 3) as usize]
    }
    /// Retained-store blob (48 B): ver, accent, timeout, mute_def,
    /// next_qseq u16, q_count, pad, then 8 x {qseq u16, kind, pad,
    /// arg u16}.  Loader wraps it with magic+cksum in PSRAM.
    fn save_store(&self, api: &Api) {
        let mut b = [0u8; 48];
        b[0] = 1;
        b[1] = self.accent_idx;
        b[2] = self.timeout_idx;
        b[3] = self.mute_default as u8;
        b[4..6].copy_from_slice(&self.next_qseq.to_le_bytes());
        b[6] = self.q_count as u8;
        for i in 0..self.q_count.min(Q_MAX) {
            let o = 8 + i * 6;
            b[o..o + 2].copy_from_slice(&self.queue[i].qseq.to_le_bytes());
            b[o + 2] = self.queue[i].kind;
            b[o + 4..o + 6].copy_from_slice(&self.queue[i].arg.to_le_bytes());
        }
        (api.store_write)(b.as_ptr(), 48);
    }
    fn load_store(&mut self, api: &Api) {
        let mut b = [0u8; 48];
        let n = (api.store_read)(b.as_mut_ptr(), 48);
        if n < 8 || b[0] != 1 {
            return; // defaults; first save creates the blob
        }
        self.accent_idx = b[1] & 3;
        self.timeout_idx = b[2] % 3;
        self.mute_default = b[3] != 0;
        self.muted = self.mute_default;
        self.next_qseq = u16::from_le_bytes([b[4], b[5]]);
        if self.next_qseq == 0 {
            self.next_qseq = 1;
        }
        self.q_count = (b[6] as usize).min(Q_MAX);
        for i in 0..self.q_count {
            let o = 8 + i * 6;
            if o + 6 > n as usize {
                self.q_count = i;
                break;
            }
            self.queue[i] = QItem {
                qseq: u16::from_le_bytes([b[o], b[o + 1]]),
                kind: b[o + 2],
                arg: u16::from_le_bytes([b[o + 4], b[o + 5]]),
            };
        }
    }
    fn enqueue(&mut self, api: &Api, kind: u8, arg: u16) {
        if self.q_count >= Q_MAX {
            self.error_until = api.now() + 2000;
            return;
        }
        let qseq = self.next_qseq;
        self.next_qseq = self.next_qseq.wrapping_add(1).max(1);
        self.queue[self.q_count] = QItem { qseq, kind, arg };
        self.q_count += 1;
        self.q_sent_at = 0; // flush promptly when link is up
        self.save_store(api);
    }
    /// Send queue head when connected; retry every 3 s until ACK.
    /// One in flight => strict order, no loss across disconnect or
    /// exit/relaunch (entries live in the retained store).
    fn flush_queue(&mut self, api: &Api, now: u32) {
        if !self.chan.connected || self.q_count == 0 {
            return;
        }
        if self.q_sent_at != 0 && now.wrapping_sub(self.q_sent_at) < 3000 {
            return;
        }
        let it = self.queue[0];
        let mut p = [0u8; 5];
        p[0..2].copy_from_slice(&it.qseq.to_le_bytes());
        p[2] = it.kind;
        p[3..5].copy_from_slice(&it.arg.to_le_bytes());
        if self.chan.send(api, F_QUEUE_ITEM, 0, it.qseq, &p) {
            self.q_sent_at = now;
        }
    }
    fn game_place(&mut self) {
        // LCG; target kept inside the play field below the header
        self.game_rng = self.game_rng.wrapping_mul(1664525).wrapping_add(1013904223);
        self.game_tx = 60 + ((self.game_rng >> 16) % 290) as i16;
        self.game_ty = 150 + ((self.game_rng >> 8) % 280) as i16;
    }
    fn game_start(&mut self, now: u32) {
        self.game_score = 0;
        self.game_miss = 0;
        self.game_rng = 0x1234_5678 ^ now;
        self.game_tx = 205;
        self.game_ty = 280;
        self.game_end = now + 30000;
    }
}

impl App {
    /// (avatar frame, caption record, halo colour) for time `now`.
    fn face(&self, now: u32) -> (u16, u16, u16) {
        if now < self.error_until {
            return (F_ERROR, CAP_ERROR, RED);
        }
        if self.muted && self.state == State::Idle {
            return (F_MUTED, CAP_MUTED, RED);
        }
        match self.state {
            State::Idle => {
                // blink 180 ms every 2.8 s
                if now % 2800 > 2620 {
                    (F_BLINK, CAP_IDLE, self.accent())
                } else {
                    (F_IDLE, CAP_IDLE, self.accent())
                }
            }
            State::Listening => (
                if (now / 350) % 2 == 0 { F_LISTEN_A } else { F_LISTEN_B },
                CAP_LISTEN,
                CYAN,
            ),
            State::Thinking => (
                if (now / 400) % 2 == 0 { F_THINK_A } else { F_THINK_B },
                CAP_THINK,
                self.accent(),
            ),
            State::Speaking => (
                if (now / 220) % 2 == 0 { F_SPEAK_A } else { F_SPEAK_B },
                CAP_SPEAK,
                GREEN,
            ),
        }
    }

    /// Everything that affects pixels, packed for redraw-on-change.
    fn display_key(&self, now: u32) -> u64 {
        let bob = self.screen == Screen::Home
            && self.state == State::Idle
            && !self.muted
            && (now / 1400) % 2 == 1;
        let (frame, caption, halo) = self.face(now);
        let game_t = if self.screen == Screen::Game {
            self.game_end.saturating_sub(now) / 1000
        } else {
            0
        };
        (self.screen as u64)
            | (frame as u64) << 3
            | (caption as u64) << 8
            | (halo as u64) << 13
            | (bob as u64) << 29
            | (self.muted as u64) << 30
            | (self.chan.connected as u64) << 31
            | (self.chan.cap_ready as u64) << 32
            | (self.chan.cap_purpose as u64) << 33
            | (self.chan.approval_id as u64) << 35
            | (self.chan.hist_count as u64) << 43
            | (self.q_count as u64) << 47
            | (self.note_recording as u64) << 51
            | (self.accent_idx as u64) << 52
            | (self.timeout_idx as u64) << 54
            | (self.mute_default as u64) << 56
            | ((self.game_score as u64) & 63) << 57
            | ((game_t as u64) & 63) << 0 // overlaps screen bits only in Game
            ^ ((self.game_tx as u64) << 20)
            ^ ((self.game_ty as u64) << 40)
            ^ ((self.game_miss as u64) << 10)
    }

    fn draw(&self, api: &Api, now: u32) {
        api.rect(0, 0, W as u16, H as u16, BG);
        match self.screen {
            Screen::Home => self.draw_home(api, now),
            Screen::History => self.draw_history(api),
            Screen::Notes => self.draw_notes(api),
            Screen::Approval => self.draw_approval(api),
            Screen::Menu => self.draw_menu(api),
            Screen::Game => self.draw_game(api, now),
            Screen::Settings => self.draw_settings(api),
        }
        self.draw_badges(api);
        (api.present)();
    }

    fn draw_home(&self, api: &Api, now: u32) {
        let (frame, caption, halo) = self.face(now);
        let bob = if self.state == State::Idle && !self.muted
            && (now / 1400) % 2 == 1 { 3 } else { 0 };
        // halo disc behind avatar
        api.disc(W / 2, 218, 196, halo);
        api.disc(W / 2, 218, 191, HALO);
        if api.info(frame).is_none() {
            api.text(70, 220, "W1DAT.BIN missing", RED);
            api.text(70, 248, "or loader too old", MUTED);
            return;
        }
        api.blit(frame, AVATAR_X, AVATAR_Y + bob);
        if self.state == State::Speaking && self.chan.cap_ready {
            // live caption bitmap pushed by the phone stub (MUB1 A4)
            let (w, h, fg) = (self.chan.cap_w, self.chan.cap_h, self.chan.cap_fg);
            let y = if h > 64 { H - h as i16 - 8 } else { CAPTION_Y };
            unsafe {
                (api.blit_a4)((W - w as i16) / 2, y, w, h,
                              CAP_BUF.as_ptr().add(24), fg);
            }
        } else {
            api.blit_centered(caption, CAPTION_Y);
        }
        // mute toggle, top-left corner
        api.disc(MUTE_CX, MUTE_CY, MUTE_R, HALO);
        // speaker glyph: box + cone; red slash when muted
        api.rect(MUTE_CX - 12, MUTE_CY - 4, 7, 9, WHITE);
        api.rect(MUTE_CX - 5, MUTE_CY - 6, 4, 13, WHITE);
        api.rect(MUTE_CX - 1, MUTE_CY - 9, 4, 19, WHITE);
        api.rect(MUTE_CX + 3, MUTE_CY - 12, 4, 25, WHITE);
        if self.muted {
            let mut i = -15;
            while i <= 15 {
                api.rect(MUTE_CX + i - 2, MUTE_CY - i - 2, 5, 5, RED);
                i += 3;
            }
        }
    }

    /// Blit the live bitmap in CAP_BUF (approval/history/transcript/
    /// caption share the arena; screens are exclusive).  Right-aligned
    /// when `right`, else centred, at top y.
    fn blit_live(&self, api: &Api, y: i16, right: bool) {
        let (w, h, fg) = (self.chan.cap_w, self.chan.cap_h, self.chan.cap_fg);
        let x = if right { W - 16 - w as i16 } else { (W - w as i16) / 2 };
        unsafe {
            (api.blit_a4)(x, y, w, h, CAP_BUF.as_ptr().add(24), fg);
        }
    }

    fn draw_badges(&self, api: &Api) {
        if self.q_count > 0 {
            let t = [b'Q', b'0' + self.q_count as u8];
            api.bytes(14, 468, &t, ACCENT);
        }
        if !self.chan.connected && self.screen == Screen::Home {
            api.text(169, 8, "OFFLINE", RED);
        }
    }

    fn header(&self, api: &Api, title: u16) {
        api.rect(0, 0, W as u16, 76, HALO);
        api.rect(0, 76, W as u16, 3, self.accent());
        api.blit_right(title, 20);
    }
    fn draw_history(&self, api: &Api) {
        self.header(api, HIST_TITLE);
        if self.chan.cap_ready && self.chan.cap_purpose == 2 {
            // live-synced entries pushed by the phone (Vazirmatn bitmap)
            self.blit_live(api, 120, true);
            let mut t = *b"LIVE x0";
            t[6] = b'0' + self.chan.hist_count.min(9);
            api.bytes(14, 92, &t, GREEN);
        } else {
            api.blit_right(HIST_BODY, 104);
        }
        api.blit_centered(HINT, 452);
    }

    fn draw_notes(&self, api: &Api) {
        self.header(api, NOTES_TITLE);
        if self.chan.cap_ready && self.chan.cap_purpose == 3 {
            self.blit_live(api, 130, true); // phone transcript bitmap
        } else {
            api.blit_right(NOTES_BODY, 104);
        }
        // record button (bottom zone)
        let (col, label) = if self.note_recording {
            (RED, "STOP")
        } else {
            (GREEN, "REC NOTE")
        };
        api.rect(85, 408, 240, 64, HALO);
        api.disc(125, 440, 16, col);
        api.text(155, 432, label, WHITE);
    }

    fn draw_approval(&self, api: &Api) {
        api.rect(24, 90, 362, 230, HALO);
        api.rect(24, 90, 362, 4, ACCENT);
        api.text(150, 112, "APPROVE?", ACCENT);
        if self.chan.cap_ready && self.chan.cap_purpose == 1 {
            self.blit_live(api, 180, false); // Persian card bitmap
        }
        // deny left (red), approve right (green, RTL-primary side)
        api.rect(24, 356, 170, 96, RED);
        api.text(72, 396, "NO", WHITE);
        api.rect(216, 356, 170, 96, GREEN);
        api.text(264, 396, "YES", WHITE);
    }

    fn draw_menu(&self, api: &Api) {
        api.text(150, 36, "MENU", self.accent());
        for (i, label) in ["NOTES", "GAME", "SETTINGS"].iter().enumerate() {
            let y = 110 + i as i16 * 118;
            api.rect(45, y, 320, 92, HALO);
            api.rect(45, y, 6, 92, self.accent());
            api.text(90, y + 38, label, WHITE);
        }
    }

    fn draw_game(&self, api: &Api, now: u32) {
        let left = self.game_end.saturating_sub(now) / 1000;
        let mut t = *b"SCORE 00   00s";
        t[6] = b'0' + (self.game_score / 10) as u8;
        t[7] = b'0' + (self.game_score % 10) as u8;
        t[11] = b'0' + (left / 10) as u8;
        t[12] = b'0' + (left % 10) as u8;
        api.bytes(28, 24, &t, WHITE);
        api.text(14, 56, "X", RED); // exit corner
        if left == 0 {
            api.text(110, 230, "TIME UP", ACCENT);
            api.text(78, 270, "TAP TO RESTART", MUTED);
        } else {
            api.disc(self.game_tx, self.game_ty, 42, self.accent());
            api.disc(self.game_tx, self.game_ty, 18, WHITE);
        }
    }

    fn draw_settings(&self, api: &Api) {
        api.text(110, 36, "SETTINGS", self.accent());
        api.text(14, 36, "X", RED);
        let rows: [(&str, &str); 3] = [
            ("ACCENT", ["ORANGE", "CYAN", "GREEN", "PINK"]
                [(self.accent_idx & 3) as usize]),
            ("CAPTION TIME", ["3s", "6s", "10s"]
                [(self.timeout_idx % 3) as usize]),
            ("MUTE DEFAULT", if self.mute_default { "ON" } else { "OFF" }),
        ];
        for (i, (label, value)) in rows.iter().enumerate() {
            let y = 110 + i as i16 * 118;
            api.rect(45, y, 320, 92, HALO);
            api.text(70, y + 18, label, MUTED);
            api.text(70, y + 48, value, WHITE);
            if i == 0 {
                api.disc(330, y + 46, 20, self.accent());
            }
        }
    }

    fn start_talk(&mut self, api: &Api, hold: bool) {
        let now = api.now();
        if self.muted || !self.chan.connected {
            self.error_until = now + 2000;
            return;
        }
        self.chan.turn = self.chan.turn.wrapping_add(1);
        self.chan.up_left = MIC_FRAMES;
        self.chan.up_seq = 0;
        self.chan.enc = Adpcm::new();
        self.chan.sample_idx = 0;
        self.chan.cap_ready = false;
        self.chan.hold_mode = hold;
        let start = [1u8, 0, 1, 30, 0, 0, 0, 0]; // ADPCM 8k mono
        self.chan.send(api, F_PTT_START, 0, 0, &start);
        self.state = State::Listening;
    }

    /// Press-again-to-end: stop the utterance early with true totals.
    fn end_talk(&mut self, api: &Api) {
        let frames = self.chan.up_seq;
        let mut end = [0u8; 8];
        end[0..2].copy_from_slice(&frames.to_le_bytes());
        end[2..6].copy_from_slice(&(frames as u32 * 236).to_le_bytes());
        end[6..8].copy_from_slice(&((frames as u32 * 236 / 8) as u16).to_le_bytes());
        self.chan.send(api, F_PTT_STOP, 0, 0, &end);
        self.chan.up_left = 0;
        self.state = State::Thinking;
    }

    fn tap(&mut self, api: &Api, x: i16, y: i16) {
        let now = api.now();
        match self.screen {
            Screen::Approval => {
                if y >= 356 {
                    let decision: u8 = if x >= 216 { 1 } else { 0 };
                    let mut p = [0u8; 3];
                    p[0..2].copy_from_slice(
                        &self.chan.approval_id.to_le_bytes());
                    p[2] = decision;
                    self.chan.send(api, F_APPROVAL_DECISION, 0,
                                   self.chan.approval_id, &p);
                    self.chan.cap_ready = false;
                    self.screen = Screen::Home;
                    self.state = State::Idle;
                }
                return;
            }
            Screen::Menu => {
                self.screen = match row_of(y) {
                    0 => Screen::Notes,
                    1 => {
                        self.game_start(now);
                        Screen::Game
                    }
                    _ => Screen::Settings,
                };
                return;
            }
            Screen::Game => {
                if x < 70 && y < 100 {
                    self.screen = Screen::Home;
                } else if now >= self.game_end {
                    self.game_start(now);
                } else {
                    let dx = (x - self.game_tx) as i32;
                    let dy = (y - self.game_ty) as i32;
                    if dx * dx + dy * dy <= 48 * 48 {
                        self.game_score += 1;
                        self.game_place();
                    } else {
                        self.game_miss += 1;
                    }
                }
                return;
            }
            Screen::Settings => {
                if x < 70 && y < 100 {
                    self.screen = Screen::Home;
                    return;
                }
                match row_of(y) {
                    0 => self.accent_idx = (self.accent_idx + 1) & 3,
                    1 => self.timeout_idx = (self.timeout_idx + 1) % 3,
                    _ => {
                        self.mute_default = !self.mute_default;
                        self.muted = self.mute_default;
                    }
                }
                self.save_store(api); // applied now + persisted
                return;
            }
            Screen::Notes => {
                if y >= 400 {
                    // record toggle; offline => queue a note marker
                    self.note_recording = !self.note_recording;
                    if self.chan.connected {
                        self.chan.send(api,
                            if self.note_recording { F_NOTE_START }
                            else { F_NOTE_STOP }, 0, 0, &[]);
                    } else if self.note_recording {
                        self.enqueue(api, 3, 0);
                    }
                } else {
                    self.screen = Screen::Home;
                    self.state = State::Idle;
                }
                return;
            }
            Screen::History => {
                self.screen = Screen::Home;
                self.state = State::Idle;
                return;
            }
            Screen::Home => {}
        }
        // mute toggle corner target
        let dx = (x - MUTE_CX) as i32;
        let dy = (y - MUTE_CY) as i32;
        let mr = (MUTE_R + 8) as i32;
        if dx * dx + dy * dy <= mr * mr {
            self.muted = !self.muted;
            if self.muted {
                self.state = State::Idle;
            }
            return;
        }
        // phone-capability corners: top-right = phone camera,
        // bottom-right = phone location/GPS (phone does the work).
        // Store-and-forward: always queued (persisted), flushed in
        // order when the link is up, removed on QUEUE_ACK.  Online
        // this is immediate; offline it survives disconnect/relaunch.
        if x > 330 && (y < 70 || y > 432) {
            let kind: u8 = if y < 70 { 1 } else { 2 };
            self.chan.phone_req = self.chan.phone_req.wrapping_add(1);
            let req = self.chan.phone_req;
            self.enqueue(api, kind, req);
            return;
        }
        // big avatar tap target
        if y > 70 && y < 424 {
            match self.state {
                State::Idle => self.start_talk(api, false),
                State::Listening => self.end_talk(api), // press again = end
                State::Thinking | State::Speaking => {
                    self.chan.send(api, F_PTT_CANCEL, 0, 0, &[0]);
                    self.chan.up_left = 0;
                    self.state = State::Idle; // tap cancels
                }
            }
        }
    }

    /// Drain host frames, drive mic uplink, HELLO keepalive.
    /// Returns true if display state may have changed.
    fn poll_channel(&mut self, api: &Api, now: u32) -> bool {
        let mut changed = false;
        if self.chan.connected
            && now.wrapping_sub(self.chan.last_rx) >= LINK_TIMEOUT_MS
        {
            // 15 s of silence: link down.  Queue mode from here;
            // HELLOs resume so a returning phone resyncs + flushes.
            self.chan.connected = false;
            self.chan.cap_active = false;
            changed = true;
        }
        self.flush_queue(api, now);
        if !self.chan.connected && now.wrapping_sub(self.chan.last_hello) >= 1500 {
            self.chan.last_hello = now;
            // HELLO: ver, max_frame u16, codec bitmap, rate bitmap
            self.chan.send(api, F_HELLO, 0, 0, &[1, 128, 0, 0b110, 0b011]);
        }
        // simulated mic uplink, a few frames per loop for animation
        if self.state == State::Listening && self.chan.up_left > 0 {
            // hold-to-talk streams slower (1 frame / 2 polls) so
            // press-again-to-end has a usable window before the
            // simulated utterance completes on its own
            self.chan.mic_div = !self.chan.mic_div;
            let n = if self.chan.hold_mode {
                if self.chan.mic_div { 1 } else { 0 }
            } else {
                3
            };
            for _ in 0..n {
                if self.chan.up_left == 0 {
                    break;
                }
                self.chan.mic_frame(api);
            }
            if self.chan.up_left == 0 {
                let mut end = [0u8; 8];
                end[0..2].copy_from_slice(&MIC_FRAMES.to_le_bytes());
                end[2..6].copy_from_slice(&(MIC_FRAMES as u32 * 236).to_le_bytes());
                end[6..8].copy_from_slice(&2330u16.to_le_bytes());
                self.chan.send(api, F_PTT_STOP, 0, 0, &end);
                self.state = State::Thinking;
                changed = true;
            }
        }
        for _ in 0..16 {
            let mut buf = [0u8; 128];
            let n = (api.recv_msg)(buf.as_mut_ptr(), 128, 0);
            if n <= 0 {
                break;
            }
            let frame = &buf[..n as usize];
            if frame.len() < 10 {
                continue;
            }
            let plen = u16::from_le_bytes([frame[6], frame[7]]) as usize;
            if frame.len() != 10 + plen || plen > PAYLOAD_MAX {
                continue;
            }
            let crc = u16::from_le_bytes([frame[8 + plen], frame[9 + plen]]);
            if crc16(&frame[..8 + plen]) != crc {
                // corrupt frame: NAK caption chunks so sender retransmits
                if frame[0] == F_CAPTION {
                    self.chan.caption_ack(api, 1);
                }
                continue;
            }
            self.chan.last_rx = now;
            let (ftype, flags) = (frame[0], frame[1]);
            let seq = u16::from_le_bytes([frame[4], frame[5]]);
            let payload = &frame[8..8 + plen];
            match ftype {
                F_HELLO => {
                    // host (re)connected: resync, drop partial turn.
                    // Queue flush resumes from poll_channel head.
                    self.chan.connected = true;
                    self.q_sent_at = 0;
                    self.chan.cap_active = false;
                    self.chan.up_left = 0;
                    if self.state != State::Idle {
                        self.state = State::Idle;
                    }
                    self.chan.send(api, F_HELLO_ACK, 0, 0, &[1, 128, 0, 1, 1]);
                    changed = true;
                }
                F_HELLO_ACK => {
                    self.chan.connected = true;
                    self.q_sent_at = 0;
                    changed = true;
                }
                F_QUEUE_ACK => {
                    if payload.len() >= 2 && self.q_count > 0 {
                        let qseq = u16::from_le_bytes(
                            [payload[0], payload[1]]);
                        if qseq == self.queue[0].qseq {
                            for i in 1..self.q_count {
                                self.queue[i - 1] = self.queue[i];
                            }
                            self.q_count -= 1;
                            self.q_sent_at = 0;
                            self.save_store(api);
                            changed = true;
                        }
                    }
                }
                F_APPROVAL_REQ => {
                    if payload.len() >= 2 {
                        self.chan.approval_id =
                            u16::from_le_bytes([payload[0], payload[1]]);
                    }
                    changed = true;
                }
                F_HISTORY_META => {
                    if !payload.is_empty() {
                        self.chan.hist_count = payload[0];
                    }
                    changed = true;
                }
                F_PHONE_RESP => {
                    // phone did the thing (camera/GPS); record + ACK.
                    // Metadata stays phone-side; watch only needs status
                    // (and, later, a caption/thumbnail stream).
                    if payload.len() >= 4 {
                        self.chan.phone_last_kind = payload[0];
                        let req = u16::from_le_bytes([payload[1], payload[2]]);
                        self.chan.phone_last_status = payload[3];
                        self.chan.send_ack(api, F_PHONE_RESP, req, 0, 0);
                    }
                    changed = true;
                }
                F_PING => {
                    self.chan.send(api, F_PONG, 0, seq, &[]);
                }
                F_STATE => {
                    self.chan.send_ack(api, F_STATE, seq, 0, 0);
                    match payload.first() {
                        Some(1) => self.state = State::Thinking,
                        Some(2) => {
                            self.state = State::Speaking;
                            self.deadline = now + self.caption_timeout();
                        }
                        Some(3) => self.state = State::Idle,
                        Some(4) => {
                            self.error_until = now + 2000;
                            self.state = State::Idle;
                        }
                        _ => {}
                    }
                    changed = true;
                }
                F_CAPTION => {
                    let was_ready = self.chan.cap_ready;
                    self.chan.caption_chunk(api, seq, flags, payload);
                    if self.chan.cap_ready && !was_ready {
                        match self.chan.cap_purpose {
                            1 => {
                                // approval card pops over everything
                                self.screen = Screen::Approval;
                                self.state = State::Idle;
                            }
                            2 => {} // history: shown on swipe-down
                            3 => {
                                self.screen = Screen::Notes;
                                self.note_recording = false;
                            }
                            _ => {
                                self.state = State::Speaking;
                                self.deadline =
                                    now + self.caption_timeout();
                            }
                        }
                    }
                    changed = true;
                }
                F_TTS_START => {
                    self.chan.down_active = true;
                    self.chan.down_frames = 0;
                    self.chan.down_samples = 0;
                    self.chan.down_crc = 0xFFFF_FFFF;
                    self.chan.dec = Adpcm::new();
                    self.state = State::Speaking;
                    self.deadline = now + 15000;
                    changed = true;
                }
                F_AUDIO_DOWN => {
                    if self.chan.down_active {
                        self.chan.down_frames += 1;
                        for &byte in payload {
                            for code in [byte & 0xF, byte >> 4] {
                                let s = self.chan.dec.step(code);
                                self.chan.down_crc = crc32_update(
                                    self.chan.down_crc, &s.to_le_bytes());
                                self.chan.down_samples += 1;
                            }
                        }
                    }
                }
                F_TTS_END => {
                    self.chan.down_active = false;
                    let mut end = [0u8; 12];
                    end[0..2].copy_from_slice(&self.chan.down_frames.to_le_bytes());
                    end[2..6].copy_from_slice(&self.chan.down_samples.to_le_bytes());
                    let dur = (self.chan.down_samples / 16) as u16;
                    end[6..8].copy_from_slice(&dur.to_le_bytes());
                    let crc = self.chan.down_crc ^ 0xFFFF_FFFF;
                    end[8..12].copy_from_slice(&crc.to_le_bytes());
                    self.chan.send(api, F_PLAY_DONE, 0, 0, &end);
                    self.deadline = now + 2500;
                    changed = true;
                }
                _ => {}
            }
        }
        changed
    }

    fn swipe(&mut self, dy: i16) {
        if self.screen != Screen::Home {
            self.screen = Screen::Home;
            self.state = State::Idle;
        } else if dy > 0 {
            self.screen = Screen::History; // swipe down
        } else {
            self.screen = Screen::Menu; // swipe up: notes/game/settings
        }
    }

    fn tick(&mut self, now: u32) {
        // Host-driven flow; only the speaking caption times out locally.
        if self.state == State::Speaking
            && self.deadline != 0
            && now >= self.deadline
            && !self.chan.down_active
        {
            self.state = State::Idle;
            self.chan.cap_ready = false;
            self.deadline = 0;
        }
    }
}

fn main(api: &Api) -> i32 {
    let mut app = App {
        screen: Screen::Home,
        state: State::Idle,
        muted: false,
        deadline: 0,
        error_until: 0,
        chan: Chan::new(),
        accent_idx: 0,
        timeout_idx: 1,
        mute_default: false,
        queue: [QItem { qseq: 0, kind: 0, arg: 0 }; Q_MAX],
        q_count: 0,
        next_qseq: 1,
        q_sent_at: 0,
        note_recording: false,
        game_score: 0,
        game_miss: 0,
        game_tx: 205,
        game_ty: 280,
        game_end: 0,
        game_rng: 1,
    };
    app.load_store(api); // settings + offline queue survive relaunch
    let mut last_key = None;
    // x,y start; cx,cy current; since; hold_fired
    let mut down: Option<(i16, i16, i16, i16, u32, bool)> = None;
    loop {
        let now = api.now();
        app.tick(now);
        if app.poll_channel(api, now) {
            last_key = None;
        }
        // hold-to-talk: avatar held >=500 ms starts the conversation
        // (Charm main-button model); tap again ends it.  Side button
        // remains the clean exit (stock nav owns it, see header).
        if let Some((hx, hy, cx, cy, since, fired)) = down {
            // still finger only: a swipe must not trigger hold-talk
            if !fired && now.wrapping_sub(since) >= 500
                && (cx - hx).abs() <= 24 && (cy - hy).abs() <= 24
                && app.screen == Screen::Home
                && app.state == State::Idle
                && hy > 70 && hy < 424 && hx > 60 && hx < 350
            {
                app.start_talk(api, true);
                down = Some((hx, hy, cx, cy, since, true));
                last_key = None;
            }
        }
        let key = app.display_key(now);
        if last_key != Some(key) {
            app.draw(api, now);
            last_key = Some(key);
        }
        let Some(e) = api.event(30) else {
            continue; // animation / channel tick
        };
        match e.kind {
            BUTTON => return 0,
            PAUSE => loop {
                // Screen asleep: keep the host channel alive (HELLO,
                // caption push, reconnect) while waiting for RESUME.
                let now = api.now();
                app.poll_channel(api, now);
                match api.event(100) {
                    Some(ev) if ev.kind == RESUME => {
                        last_key = None;
                        break;
                    }
                    Some(ev) if ev.kind == BUTTON => return 0,
                    _ => {}
                }
            },
            TOUCH_DOWN => down = Some((e.x, e.y, e.x, e.y, api.now(), false)),
            TOUCH_MOVE => {
                if let Some(d) = &mut down {
                    d.2 = e.x;
                    d.3 = e.y;
                }
            }
            TOUCH_UP => {
                if let Some((dx0, dy0, _, _, _, hold_fired)) = down.take() {
                    let dx = e.x - dx0;
                    let dy = e.y - dy0;
                    if hold_fired {
                        // release after hold-talk: keep listening
                        // until tap-again-to-end
                    } else if dy.abs() > 70 && dx.abs() < 90 {
                        app.swipe(dy);
                    } else if dx.abs() <= 24 && dy.abs() <= 24 {
                        app.tap(api, e.x, e.y);
                    }
                }
            }
            _ => {}
        }
    }
}

#[unsafe(no_mangle)]
#[unsafe(link_section = ".entry")]
pub unsafe extern "C" fn _start(api: *const Api) -> i32 {
    if api.is_null() {
        return -2;
    }
    let api = unsafe { &*api };
    if api.abi != 1 || api.abi_minor < 2 { // need retained store
        return -2;
    }
    main(api)
}
