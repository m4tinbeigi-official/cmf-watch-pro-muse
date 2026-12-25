//! Muse UI prototype for the CMF Watch Pro (1st gen, "WP1") experimental
//! canvas loader: 410x502, rectangles + legacy 16px-cell text, touch,
//! elapsed time, exit. Canvas API minor 0 only.
//!
//! Deliberately does NOT depend on cmf-watch-sdk's `cmf-wp2-app` crate:
//! that crate stamps ABI minor 3 and its `__start` returns -2 when the
//! loader's table is older, and the WP1 loader rejects packages whose
//! header abi_minor is newer than 0. So this app carries its own minimal
//! runtime: the append-only ABI-1.0 prefix of the Api table (field order
//! as in cmf-watch-sdk sdk/cmf-wp2-app/src/lib.rs, MIT, fmctools) and a
//! WP2_ABI_MINOR symbol of 0 for the packager.
//!
//! No phone messaging exists on WP1 yet, so answers are fake-streamed
//! from local strings. Persian text will later arrive as phone-rendered
//! bitmaps; the legacy font is ASCII/Cyrillic only.
//!
//! Layout constants are mirrored in ../preview.py (host preview render).
#![no_std]
#![no_main]

use core::panic::PanicInfo;

#[panic_handler]
fn panic(_: &PanicInfo) -> ! {
    loop {}
}

/// Read by `wp2apps pack` from the ELF symbol table; must stay 0 for WP1.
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
pub const BUTTON: u8 = 4; // WP1 side button: exit by returning
pub const PAUSE: u8 = 5;
pub const RESUME: u8 = 6;

/// ABI 1.0 prefix of the loader's Api table. Later fields (1.1 host
/// messages, 1.2 lv_submit, ...) are intentionally not declared: the
/// WP1 table does not provide them.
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
    pub motor: extern "C" fn(duty_permille: u16, freq_hz: u16) -> i32, // unsupported on WP1; never called
    pub millis: extern "C" fn() -> u32,
    pub exit: extern "C" fn(code: i32) -> !,
}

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
}

// ---- layout (410x502, 16px per text cell) — mirror in ../preview.py ----
pub const W: i16 = 410;
pub const H: i16 = 502;
pub const BG: u16 = 0x0861;
pub const PANEL: u16 = 0x10A2;
pub const USER_BG: u16 = 0x245F;
pub const CLAUDE_BG: u16 = 0x2945;
pub const ACCENT: u16 = 0xFD20;
pub const TEXT: u16 = 0xFFFF;
pub const MUTED: u16 = 0xAD55;
pub const BTN_BG: u16 = 0x18C3;

pub const HEADER_H: i16 = 56;
pub const USER_X: i16 = 70;
pub const USER_Y: i16 = 76;
pub const USER_W: u16 = 324;
pub const USER_H: u16 = 64;
pub const CLAUDE_X: i16 = 16;
pub const CLAUDE_Y: i16 = 156;
pub const CLAUDE_W: u16 = 324;
pub const CLAUDE_H: u16 = 150;
pub const STATUS_Y: i16 = 318;
pub const BTN_X: i16 = 16;
pub const BTN_W: u16 = 378;
pub const BTN_H: u16 = 44;
pub const BTN_Y: [i16; 3] = [344, 396, 448];

struct Prompt {
    label: &'static str,
    ask: [&'static str; 2],
    answer: &'static [&'static str],
}

const PROMPTS: [Prompt; 3] = [
    Prompt {
        label: "1  Event tonight?",
        ask: ["What time is the", "event tonight?"],
        answer: &[
            "The event starts at",
            "19:30. Leave by",
            "18:45 to arrive",
            "with time to spare.",
        ],
    },
    Prompt {
        label: "2  Channel post idea",
        ask: ["Give me a channel", "post idea"],
        answer: &[
            "Post the CMF watch",
            "hack: Muse UI on a",
            "410x502 canvas,",
            "16 KiB, no phone app",
            "yet.",
        ],
    },
    Prompt {
        label: "3  Tehran weather",
        ask: ["Tehran weather", "tomorrow?"],
        answer: &[
            "Sunny, 24C high,",
            "9C low. Light wind",
            "from the west in",
            "the afternoon.",
        ],
    },
];

fn answer_len(p: &Prompt) -> usize {
    p.answer.iter().map(|l| l.len() + 1).sum()
}

fn draw(api: &Api, selected: usize, revealed: usize, streaming: bool) {
    let p = &PROMPTS[selected];
    api.rect(0, 0, W as u16, H as u16, BG);
    // header
    api.rect(0, 0, W as u16, HEADER_H as u16, PANEL);
    api.rect(0, HEADER_H, W as u16, 3, ACCENT);
    api.text(16, 8, "Muse", TEXT);
    api.text(346, 8, "WP1", MUTED);
    api.text(16, 32, "on-watch prototype", MUTED);
    // user bubble
    api.rect(USER_X, USER_Y, USER_W, USER_H, USER_BG);
    api.text(USER_X + 16, USER_Y + 12, p.ask[0], TEXT);
    api.text(USER_X + 16, USER_Y + 36, p.ask[1], TEXT);
    // Muse bubble, fake-streamed by revealed char count
    api.rect(CLAUDE_X, CLAUDE_Y, CLAUDE_W, CLAUDE_H, CLAUDE_BG);
    api.text(CLAUDE_X + 16, CLAUDE_Y + 12, "Muse", ACCENT);
    let mut left = revealed;
    for (i, line) in p.answer.iter().enumerate() {
        if left == 0 {
            break;
        }
        let n = left.min(line.len());
        api.text(
            CLAUDE_X + 16,
            CLAUDE_Y + 40 + 20 * i as i16,
            &line[..n],
            TEXT,
        );
        left = left.saturating_sub(line.len() + 1);
    }
    if streaming {
        api.text(CLAUDE_X + 16, CLAUDE_Y + CLAUDE_H as i16 - 24, "...", ACCENT);
    }
    // status + preset buttons
    api.text(
        16,
        STATUS_Y,
        if streaming { "Streaming..." } else { "Tap a prompt" },
        MUTED,
    );
    for (i, prompt) in PROMPTS.iter().enumerate() {
        let y = BTN_Y[i];
        if i == selected {
            api.rect(BTN_X, y, BTN_W, BTN_H, ACCENT);
            api.rect(BTN_X + 2, y + 2, BTN_W - 4, BTN_H - 4, BTN_BG);
        } else {
            api.rect(BTN_X, y, BTN_W, BTN_H, BTN_BG);
        }
        api.text(BTN_X + 16, y + 14, prompt.label, TEXT);
    }
    (api.present)();
}

fn in_rect(x: i16, y: i16, rx: i16, ry: i16, rw: u16, rh: u16) -> bool {
    x >= rx && x < rx + rw as i16 && y >= ry && y < ry + rh as i16
}

fn main(api: &Api) -> i32 {
    let mut selected = 0usize;
    let mut revealed = 0usize;
    let mut streaming = true;
    draw(api, selected, revealed, streaming);
    loop {
        let wait = if streaming { 60 } else { u32::MAX };
        let Some(e) = api.event(wait) else {
            // stream tick
            revealed += 3;
            if revealed >= answer_len(&PROMPTS[selected]) {
                revealed = answer_len(&PROMPTS[selected]);
                streaming = false;
            }
            draw(api, selected, revealed, streaming);
            continue;
        };
        match e.kind {
            BUTTON => return 0,
            PAUSE => loop {
                match api.event(u32::MAX) {
                    Some(ev) if ev.kind == RESUME => {
                        draw(api, selected, revealed, streaming);
                        break;
                    }
                    Some(ev) if ev.kind == BUTTON => return 0,
                    _ => {}
                }
            },
            TOUCH_DOWN => {
                let mut hit = false;
                for i in 0..3 {
                    if in_rect(e.x, e.y, BTN_X, BTN_Y[i], BTN_W, BTN_H) {
                        selected = i;
                        revealed = 0;
                        streaming = true;
                        hit = true;
                    }
                }
                if !hit
                    && streaming
                    && in_rect(e.x, e.y, CLAUDE_X, CLAUDE_Y, CLAUDE_W, CLAUDE_H)
                {
                    // tap the answer to finish streaming instantly
                    revealed = answer_len(&PROMPTS[selected]);
                    streaming = false;
                }
                draw(api, selected, revealed, streaming);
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
    if api.abi != 1 {
        return -2;
    }
    main(api)
}
