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
    pub send_msg: extern "C" fn() -> i32,
    pub recv_msg: extern "C" fn() -> i32,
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
    deadline: u32,   // thinking/speaking end (millis)
    error_until: u32,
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
    fn display_key(&self, now: u32) -> (u8, u16, u16, i16, bool) {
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
        (self.screen as u8, frame, caption, bob, self.muted)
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
        api.blit_centered(caption, CAPTION_Y);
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
        // big avatar tap target
        if y > 70 && y < 424 {
            if self.muted {
                self.error_until = now + 2000;
                return;
            }
            match self.state {
                State::Idle => self.state = State::Listening,
                State::Listening => {
                    self.state = State::Thinking;
                    self.deadline = now + 1600;
                }
                State::Thinking | State::Speaking => {
                    self.state = State::Idle; // tap cancels
                }
            }
        }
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
        match self.state {
            State::Thinking if now >= self.deadline => {
                self.state = State::Speaking;
                self.deadline = now + 3600;
            }
            State::Speaking if now >= self.deadline => {
                self.state = State::Idle;
            }
            _ => {}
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
    };
    let mut last_key = None;
    let mut down: Option<(i16, i16)> = None;
    loop {
        let now = api.now();
        app.tick(now);
        let key = app.display_key(now);
        if last_key != Some(key) {
            app.draw(api, now);
            last_key = Some(key);
        }
        let Some(e) = api.event(100) else {
            continue; // animation tick
        };
        match e.kind {
            BUTTON => return 0,
            PAUSE => loop {
                match api.event(u32::MAX) {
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
