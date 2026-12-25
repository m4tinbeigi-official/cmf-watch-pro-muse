//! Muse Persian UI for WP1 (CMF Watch Pro 1st gen), Milestone A.
//!
//! All Persian text arrives as pre-shaped Vazirmatn A4 alpha-mask
//! bitmaps (host-rendered by ../../phone-stub/render_fa.py, records in
//! W1DAT.BIN in the NOR app volume).  The watch never shapes text:
//! the loader's private Api extension (table abi_minor 1, appended
//! after the original 72-byte ABI-1.0 table) provides
//!   +72 blit_a4(x,y,w,h,data,fg)   mask from app memory (future BLE)
//!   +76 data_blit(index,x,y,fg)    mask record from W1DAT.BIN
//!   +80 data_info(index,&w,&h)
//! Package header abi_minor stays 0 (WP1 validator requirement).
//!
//! Record indices (contract with phone-stub/render_fa.py DEMO):
//!   0 header «میوز»   1 user bubble   2 Muse bubble
//!   3 mic «صحبت کن»   4 «دارم گوش میدم…»   5 «دارم جواب میدم…»
//!   6 status «دکمه رو بزن و حرف بزن»
//!
//! Tap the mic button: idle -> recording -> playing -> idle.
//! Side button (BUTTON) exits by returning 0.
#![no_std]
#![no_main]

use core::panic::PanicInfo;

#[panic_handler]
fn panic(_: &PanicInfo) -> ! {
    loop {}
}

/// Read by the packager from the ELF symbol table; must stay 0 for WP1.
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
pub const BUTTON: u8 = 4;
pub const PAUSE: u8 = 5;
pub const RESUME: u8 = 6;

/// ABI 1.0 table (72 B) + private extension appended at +72.
#[repr(C)]
pub struct Api {
    pub abi: u16,
    pub abi_minor: u16, // 1 = blit extension present (our loader)
    pub width: u16,
    pub height: u16,
    pub fill_rect: extern "C" fn(x: i16, y: i16, w: u16, h: u16, rgb565: u16),
    pub draw_text: extern "C" fn(x: i16, y: i16, text: *const u8, len: usize, rgb565: u16),
    pub present: extern "C" fn(),
    pub next_event: extern "C" fn(event: *mut Event, timeout_ms: u32) -> bool,
    pub motor: extern "C" fn(duty_permille: u16, freq_hz: u16) -> i32,
    pub millis: extern "C" fn() -> u32,
    pub exit: extern "C" fn(code: i32) -> !,
    pub send_msg: extern "C" fn() -> i32,
    pub recv_msg: extern "C" fn() -> i32,
    pub load_data: extern "C" fn() -> i32,
    pub save_data: extern "C" fn() -> i32,
    pub get_time: extern "C" fn() -> i32,
    pub get_battery: extern "C" fn() -> i32,
    pub screen_on: extern "C" fn() -> i32,
    pub lv_submit: extern "C" fn() -> i32,
    pub own_back: extern "C" fn(on: i32) -> i32,
    // ---- private extension, +72.. ----
    pub blit_a4: extern "C" fn(x: i16, y: i16, w: u16, h: u16, data: *const u8, fg: u16) -> i32,
    pub data_blit: extern "C" fn(index: u16, x: i16, y: i16, fg: u16) -> i32,
    pub data_info: extern "C" fn(index: u16, w: *mut u16, h: *mut u16) -> i32,
}

const _: () = assert!(core::mem::offset_of!(Api, blit_a4) == 72);
const _: () = assert!(core::mem::offset_of!(Api, data_blit) == 76);
const _: () = assert!(core::mem::offset_of!(Api, data_info) == 80);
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
    /// (w,h) of a W1DAT record, None if data file/record missing.
    fn info(&self, index: u16) -> Option<(i16, i16)> {
        let (mut w, mut h) = (0u16, 0u16);
        if (self.data_info)(index, &mut w, &mut h) == 0 {
            Some((w as i16, h as i16))
        } else {
            None
        }
    }
    /// Blit record with its own fg colour (fg=0 in loader contract).
    fn blit(&self, index: u16, x: i16, y: i16) {
        (self.data_blit)(index, x, y, 0);
    }
    fn disc(&self, cx: i16, cy: i16, r: i16, color: u16) {
        let mut dy = -r;
        while dy <= r {
            // half-width from circle equation, integer sqrt by scan
            let mut hw = r;
            while hw > 0 && hw * hw + dy * dy > r * r {
                hw -= 1;
            }
            self.rect(cx - hw, cy + dy, (2 * hw + 1) as u16, 1, color);
            dy += 1;
        }
    }
}

// ---- layout (410x502) ----
const W: i16 = 410;
const H: i16 = 502;
const BG: u16 = 0x0861;
const PANEL: u16 = 0x10A2;
const USER_BG: u16 = 0x245F;
const CLAUDE_BG: u16 = 0x2945;
const ACCENT: u16 = 0xFD20;
const TEXT: u16 = 0xFFFF;
const MUTED: u16 = 0xAD55;
const BTN_BG: u16 = 0x18C3;
const REC_BG: u16 = 0x6800; // dark red
const REC_DOT: u16 = 0xF800;
const PLAY_BG: u16 = 0x0320; // dark green
const PLAY_DOT: u16 = 0x07E0;

const HEADER_H: i16 = 56;
const BUBBLE_W: i16 = 340;
const PAD: i16 = 16;
const BTN_X: i16 = 16;
const BTN_W: i16 = 378;
const BTN_H: i16 = 68;
const BTN_Y: i16 = H - 16 - BTN_H; // 418

const REC_HEADER: u16 = 0;
const REC_USER: u16 = 1;
const REC_CLAUDE: u16 = 2;
const REC_MIC: u16 = 3;
const REC_REC: u16 = 4;
const REC_PLAY: u16 = 5;
const REC_STATUS: u16 = 6;

#[derive(Clone, Copy, PartialEq)]
enum State {
    Idle,
    Recording,
    Playing,
}

fn draw(api: &Api, state: State) {
    api.rect(0, 0, W as u16, H as u16, BG);
    // header: «میوز» right-aligned (RTL), WP1 tag on the left
    api.rect(0, 0, W as u16, HEADER_H as u16, PANEL);
    api.rect(0, HEADER_H, W as u16, 3, ACCENT);
    if let Some((w, h)) = api.info(REC_HEADER) {
        api.blit(REC_HEADER, W - PAD - w, (HEADER_H - h) / 2);
    }
    api.text(16, 20, "WP1", MUTED);

    let Some((uw, uh)) = api.info(REC_USER) else {
        api.text(16, 120, "W1DAT.BIN missing", REC_DOT);
        api.text(16, 148, "or loader too old", MUTED);
        (api.present)();
        return;
    };
    let (cw, ch) = api.info(REC_CLAUDE).unwrap_or((0, 0));

    // user bubble, anchored right
    let user_x = W - PAD - BUBBLE_W;
    let user_y = HEADER_H + 16;
    let user_h = uh + 28;
    api.rect(user_x, user_y, BUBBLE_W as u16, user_h as u16, USER_BG);
    api.blit(REC_USER, user_x + BUBBLE_W - PAD - uw, user_y + 14);

    // Muse bubble, anchored left, accent strip on its right (RTL start)
    let claude_x = PAD;
    let claude_y = user_y + user_h + 16;
    let claude_h = ch + 28;
    api.rect(claude_x, claude_y, BUBBLE_W as u16, claude_h as u16, CLAUDE_BG);
    api.rect(claude_x + BUBBLE_W - 4, claude_y, 4, claude_h as u16, ACCENT);
    api.blit(REC_CLAUDE, claude_x + BUBBLE_W - PAD - 4 - cw, claude_y + 14);

    // status line, idle only, centred
    if state == State::Idle {
        if let Some((sw, _)) = api.info(REC_STATUS) {
            api.blit(REC_STATUS, (W - sw) / 2, claude_y + claude_h + 22);
        }
    }

    // mic button
    let (bg, frame, label) = match state {
        State::Idle => (BTN_BG, ACCENT, REC_MIC),
        State::Recording => (REC_BG, REC_DOT, REC_REC),
        State::Playing => (PLAY_BG, PLAY_DOT, REC_PLAY),
    };
    api.rect(BTN_X, BTN_Y, BTN_W as u16, BTN_H as u16, frame);
    api.rect(BTN_X + 2, BTN_Y + 2, (BTN_W - 4) as u16, (BTN_H - 4) as u16, bg);
    if let Some((lw, lh)) = api.info(label) {
        api.blit(label, (W - lw) / 2, BTN_Y + (BTN_H - lh) / 2);
    }
    // state indicator on the left inside the button
    let cy = BTN_Y + BTN_H / 2;
    match state {
        State::Idle => {
            // simple mic glyph: capsule + stem + base, accent colour
            api.disc(BTN_X + 34, cy - 8, 8, ACCENT);
            api.rect(BTN_X + 26, cy - 8, 17, 14, ACCENT);
            api.disc(BTN_X + 34, cy + 6, 8, ACCENT);
            api.rect(BTN_X + 32, cy + 12, 5, 8, ACCENT);
            api.rect(BTN_X + 24, cy + 20, 21, 3, ACCENT);
        }
        State::Recording => api.disc(BTN_X + 34, cy, 10, REC_DOT),
        State::Playing => api.disc(BTN_X + 34, cy, 10, PLAY_DOT),
    }
    (api.present)();
}

fn main(api: &Api) -> i32 {
    let mut state = State::Idle;
    draw(api, state);
    loop {
        let Some(e) = api.event(u32::MAX) else {
            continue;
        };
        match e.kind {
            BUTTON => return 0,
            PAUSE => loop {
                match api.event(u32::MAX) {
                    Some(ev) if ev.kind == RESUME => {
                        draw(api, state);
                        break;
                    }
                    Some(ev) if ev.kind == BUTTON => return 0,
                    _ => {}
                }
            },
            TOUCH_DOWN => {
                if e.x >= BTN_X
                    && e.x < BTN_X + BTN_W
                    && e.y >= BTN_Y
                    && e.y < BTN_Y + BTN_H
                {
                    state = match state {
                        State::Idle => State::Recording,
                        State::Recording => State::Playing,
                        State::Playing => State::Idle,
                    };
                    draw(api, state);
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
        return -2; // needs our loader's blit extension
    }
    main(api)
}
