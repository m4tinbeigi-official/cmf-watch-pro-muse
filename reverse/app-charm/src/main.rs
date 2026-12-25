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
//! Gesture map (emulator): big tap on avatar = start/end conversation
//! (Charm's main button maps to this tap target; intercepting the
//! physical side button is future patch work -- today BUTTON exits).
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
}

const _: () = assert!(core::mem::offset_of!(Api, blit_a4) == 72);
const _: () = assert!(core::mem::size_of::<Api>() == 84);

impl Api {
    fn rect(&self, x: i16, y: i16, w: u16, h: u16, color: u16) {
        (self.fill_rect)(x, y, w, h, color);
    }
    fn text(&self, x: i16, y: i16, s: &str, color: u16) {
        (self.draw_text)(x, y, s.as_ptr(), s.len(), color);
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
const F_PHONE_REQ: u8 = 0x50; // watch->phone: kind u8, req_id u16
const F_PHONE_RESP: u8 = 0x51; // phone->watch: kind, req_id, status, meta
const F_PING: u8 = 0x31;
const F_PONG: u8 = 0x32;
const PAYLOAD_MAX: usize = 118;
const CAP_MAX: usize = 8192;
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
const ADPCM_STEP: [i32; 89] = [
    7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41, 45,
    50, 55, 60, 66, 73, 80, 88, 97, 107, 118, 130, 143, 157, 173, 190, 209, 230,
    253, 279, 307, 337, 371, 408, 449, 494, 544, 598, 658, 724, 796, 876, 963,
    1060, 1166, 1282, 1411, 1552, 1707, 1878, 2066, 2272, 2499, 2749, 3024,
    3327, 3660, 4026, 4428, 4871, 5358, 5894, 6484, 7132, 7845, 8630, 9493,
    10442, 11487, 12635, 13899, 15289, 16818, 18500, 20350, 22385, 24623,
    27086, 29794, 32767,
];
const ADPCM_INDEX: [i32; 16] = [-1, -1, -1, -1, 2, 4, 6, 8, -1, -1, -1, -1, 2, 4, 6, 8];

struct Adpcm {
    pred: i32,
    idx: i32,
}

impl Adpcm {
    fn new() -> Self {
        Adpcm { pred: 0, idx: 0 }
    }
    fn step(&mut self, code: u8) -> i16 {
        let step = ADPCM_STEP[self.idx as usize];
        let mut diff = step >> 3;
        if code & 4 != 0 { diff += step; }
        if code & 2 != 0 { diff += step >> 1; }
        if code & 1 != 0 { diff += step >> 2; }
        if code & 8 != 0 { self.pred -= diff; } else { self.pred += diff; }
        self.pred = self.pred.clamp(-32768, 32767);
        self.idx = (self.idx + ADPCM_INDEX[code as usize]).clamp(0, 88);
        self.pred as i16
    }
    fn encode(&mut self, sample: i32) -> u8 {
        let step = ADPCM_STEP[self.idx as usize];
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
        let _ = flags;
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
                // triangle wave ~440 Hz at 8 kHz, amplitude envelope
                let phase = (n * 440 / 8) % 1000;
                let tri = if phase < 500 { phase as i32 * 2 - 500 } else { 1500 - phase as i32 * 2 };
                let env = if n < 800 { n as i32 } else if n > 17844 { (18644 - n) as i32 } else { 800 };
                let sample = tri * env / 50;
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
                    (F_BLINK, CAP_IDLE, ACCENT)
                } else {
                    (F_IDLE, CAP_IDLE, ACCENT)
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
                ACCENT,
            ),
            State::Speaking => (
                if (now / 220) % 2 == 0 { F_SPEAK_A } else { F_SPEAK_B },
                CAP_SPEAK,
                GREEN,
            ),
        }
    }

    /// Everything that affects pixels, for redraw-on-change.
    fn display_key(&self, now: u32) -> (u8, u16, u16, i16, bool, bool) {
        let bob = if self.screen == Screen::Home
            && self.state == State::Idle
            && !self.muted
            && (now / 1400) % 2 == 1
        {
            3 // breathing bob
        } else {
            0
        };
        let (frame, caption, _) = self.face(now);
        (self.screen as u8, frame, caption, bob, self.muted,
         self.chan.cap_ready && self.state == State::Speaking)
    }

    fn draw(&self, api: &Api, now: u32) {
        api.rect(0, 0, W as u16, H as u16, BG);
        match self.screen {
            Screen::Home => self.draw_home(api, now),
            Screen::History => self.draw_list(api, HIST_TITLE, HIST_BODY),
            Screen::Notes => self.draw_list(api, NOTES_TITLE, NOTES_BODY),
        }
        (api.present)();
    }

    fn draw_home(&self, api: &Api, now: u32) {
        let (frame, caption, halo) = self.face(now);
        let bob = self.display_key(now).3;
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
        // speaker glyph: box + cone rows
        api.rect(MUTE_CX - 12, MUTE_CY - 4, 7, 9, WHITE);
        let mut i = 0;
        while i < 11 {
            let half = 4 + i / 2;
            api.rect(MUTE_CX - 5 + i, MUTE_CY - half, 1,
                     (2 * half + 1) as u16, WHITE);
            i += 1;
        }
        if self.muted {
            // red slash over the speaker glyph
            let mut i = -15;
            while i <= 15 {
                api.rect(MUTE_CX + i - 2, MUTE_CY - i - 2, 5, 5, RED);
                i += 3;
            }
        }
    }

    fn draw_list(&self, api: &Api, title: u16, body: u16) {
        api.rect(0, 0, W as u16, 76, HALO);
        api.rect(0, 76, W as u16, 3, ACCENT);
        api.blit_right(title, 20);
        api.blit_right(body, 104);
        api.blit_centered(HINT, 452);
    }

    fn tap(&mut self, api: &Api, x: i16, y: i16) {
        let now = api.now();
        if self.screen != Screen::Home {
            self.screen = Screen::Home;
            self.state = State::Idle;
            return;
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
        // bottom-right = phone location/GPS (phone does the work)
        if x > 330 && (y < 70 || y > 432) {
            if !self.chan.connected {
                self.error_until = now + 2000;
                return;
            }
            let kind: u8 = if y < 70 { 1 } else { 2 };
            self.chan.phone_req = self.chan.phone_req.wrapping_add(1);
            let req = self.chan.phone_req;
            let mut p = [0u8; 3];
            p[0] = kind;
            p[1..3].copy_from_slice(&req.to_le_bytes());
            self.chan.send(api, F_PHONE_REQ, 0, req, &p);
            return;
        }
        // big avatar tap target
        if y > 70 && y < 424 {
            if self.muted || !self.chan.connected {
                self.error_until = now + 2000;
                return;
            }
            match self.state {
                State::Idle => {
                    // start a turn: PTT_START, then mic frames stream
                    // from poll_channel; PTT_STOP when done.
                    self.chan.turn = self.chan.turn.wrapping_add(1);
                    self.chan.up_left = MIC_FRAMES;
                    self.chan.up_seq = 0;
                    self.chan.enc = Adpcm::new();
                    self.chan.sample_idx = 0;
                    self.chan.cap_ready = false;
                    let start = [1u8, 0, 1, 30, 0, 0, 0, 0]; // ADPCM 8k mono
                    self.chan.send(api, F_PTT_START, 0, 0, &start);
                    self.state = State::Listening;
                }
                State::Listening | State::Thinking | State::Speaking => {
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
        if !self.chan.connected && now.wrapping_sub(self.chan.last_hello) >= 1500 {
            self.chan.last_hello = now;
            // HELLO: ver, max_frame u16, codec bitmap, rate bitmap
            self.chan.send(api, F_HELLO, 0, 0, &[1, 128, 0, 0b110, 0b011]);
        }
        // simulated mic uplink, a few frames per loop for animation
        if self.state == State::Listening && self.chan.up_left > 0 {
            for _ in 0..6 {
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
            let (ftype, flags) = (frame[0], frame[1]);
            let seq = u16::from_le_bytes([frame[4], frame[5]]);
            let payload = &frame[8..8 + plen];
            match ftype {
                F_HELLO => {
                    // host (re)connected: resync, drop partial turn
                    self.chan.connected = true;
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
                            self.deadline = now + 6000;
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
                        self.state = State::Speaking;
                        self.deadline = now + 6000;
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
            self.screen = Screen::Notes; // swipe up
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
    };
    let mut last_key = None;
    let mut down: Option<(i16, i16)> = None;
    loop {
        let now = api.now();
        app.tick(now);
        if app.poll_channel(api, now) {
            last_key = None;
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
            TOUCH_DOWN => down = Some((e.x, e.y)),
            TOUCH_UP => {
                if let Some((dx0, dy0)) = down.take() {
                    let dx = e.x - dx0;
                    let dy = e.y - dy0;
                    if dy.abs() > 70 && dx.abs() < 90 {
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
    if api.abi != 1 || api.abi_minor < 1 {
        return -2;
    }
    main(api)
}
