#!/usr/bin/env python3
"""End-to-end host-channel proof in the WP1 emulator.

Boots QEMU with the patched app + nor-chan.bin, navigates to the Muse
app (Calculator row hijack), then drives the phone stub over the
PSRAM mailbox (gdb stub transport):
  S1 unsolicited live Persian caption push with drop+corrupt injection
  S2 tap-to-talk voice turn (simulated mic ADPCM up, caption + TTS
     ADPCM down, PLAY_DONE pcm_crc verified)
  S3 stub disconnect/reconnect + resync caption
  S4 app exit/relaunch + handshake + caption
Screenshots -> reverse/shots/muse-channel/, log+summary -> channel/logs/.
Emulator only; no physical watch contact.
"""
import importlib.util
import json
import struct
import sys
import threading
import time
import types
import wave
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "phone-stub"))
sys.path.insert(0, str(ROOT / "phone-stub" / "voice"))

import wire  # noqa: E402
from phone_stub import PhoneStub  # noqa: E402
import render_fa  # noqa: E402
import protocol as voice_proto  # noqa: E402

spec = importlib.util.spec_from_file_location(
    "run_wp1", ROOT / "reverse" / "run-wp1.py")
run_wp1 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run_wp1)

SHOTS = ROOT / "reverse" / "shots" / "muse-channel"
LOGS = HERE / "logs"
GREEN = (46, 204, 113)

log_lines = []


def log(*a):
    line = f"[{time.strftime('%H:%M:%S')}] " + " ".join(str(x) for x in a)
    print(line, flush=True)
    log_lines.append(line)


def caption_record(text):
    record, mask, lines = render_fa.make_record(
        text, max_w=380, size=20, bold=True, fg=GREEN)  # ~4KB record
    log(f"caption {text!r}: record {len(record)}B mask {mask.size} "
        f"lines={lines}")
    return record


def exit_to_face(run):
    """Button press exits the app, but a press can be consumed as
    wake-only; retry until the frame looks like the watch face
    (app idle ~29 colors, face ~44, app list >100)."""
    for attempt in range(4):
        run.step("press")
        run.step("wait 2")
        colors, _ = run.frame_colors()
        log(f"exit attempt {attempt + 1}: frame colors={colors}")
        if 35 <= colors <= 100:
            return True
    return False


def find_calc_row(run):
    """Template-match the highlighted "Calculator" text row.
    The list snaps the selected row to centre; the text template
    (calc_template.png, 215x46 at x=150) matches only in that state
    (diff ~0 vs >=18 for every other row/screen, verified offline),
    unlike the generic dark-circle icon which false-matched
    Camera Remote. Returns tap y or None."""
    import numpy as np
    from PIL import Image
    tpl = np.asarray(Image.open(HERE / "calc_template.png").convert("L"),
                     dtype=np.float32)
    im = np.asarray(Image.open(SHOTS / "frame.ppm").convert("L"),
                    dtype=np.float32)
    best = (1e9, None)
    for y in range(10, 460, 2):
        patch = im[y:y + 46, 150:365]
        if patch.shape != (46, 215):
            continue
        d = float(np.mean(np.abs(patch - tpl)))
        if d < best[0]:
            best = (d, y + 23)
    log(f"calc text template best diff={best[0]:.2f} tap_y={best[1]}")
    return (best[1] if best[0] < 8.0 else None), best[0]


def navigate(run):
    """Face -> app list -> Calculator (Muse) row. Short swipes
    (~1.5 rows) so the selected Calculator row is not skipped;
    reverse at list ends (stuck diff ~21.3 = bottom)."""
    run.step("press")
    run.step("wait 2")
    direction = 1
    stuck = 0
    last_diff = None
    for i in range(28):
        y, diff = find_calc_row(run)
        if y is not None:
            run.shot("00-calc-row")
            for tap_try in range(3):
                run.step(f"tap 205 {y} 0.3")
                run.step("wait 3")
                colors, _ = run.frame_colors()
                log(f"launch tap {tap_try + 1}: frame colors={colors}")
                if colors < 60:  # Muse app idle ~29; app list >110
                    return
            raise RuntimeError("Calculator tap never launched Muse")
        if last_diff is not None and abs(diff - last_diff) < 0.01:
            stuck += 1
        else:
            stuck = 0
        last_diff = diff
        if stuck >= 2:
            direction = -direction
            stuck = 0
            log(f"navigate: list end, reversing direction={direction}")
        if direction > 0:
            run.step("swipe 205 380 205 220 12 0.04")
        else:
            run.step("swipe 205 220 205 380 12 0.04")
        run.step("wait 0.6")
    raise RuntimeError("Calculator row never found in app list")


def main():
    SHOTS.mkdir(parents=True, exist_ok=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    summary = {}
    args = types.SimpleNamespace(
        app=str(ROOT / "reverse/build/app-patched-muse.bin"),
        nor=str(ROOT / "reverse/build/nor-chan.bin"),
        rom=str(ROOT / "emulator-work/fixtures/probe-rom.bin"),
        qemu=str(ROOT / "emulator-work/runtime/qemu-system-arm"),
        out=str(SHOTS), timeout=600, script=None, step=[],
        gdb=12400, gdb_stop=False, monitor=False, qemu_arg=[])
    run = run_wp1.Run(args)
    stub = None
    # Guest early-suspends if untouched; a small horizontal swipe at
    # the bottom (dx=55: neither tap nor page swipe in the app) every
    # 4 s keeps it awake without disturbing state. Disabled while
    # navigating stock UI (would scroll the app list).
    keepalive_on = threading.Event()
    keepalive_stop = threading.Event()

    def keepalive():
        while not keepalive_stop.wait(4):
            if keepalive_on.is_set():
                try:
                    run.step("swipe 205 470 260 470 4 0.03")
                except Exception as e:
                    log("keepalive err", e)

    threading.Thread(target=keepalive, daemon=True).start()
    try:
        run.start()
        run.step("waitframe 40 60")
        run.step("wait 2")
        navigate(run)
        keepalive_on.set()
        stub = PhoneStub(12400, log=log)
        try:
            stub.handshake(timeout=20)
        except TimeoutError:
            log("handshake timeout, retrying navigation once")
            keepalive_on.clear()
            run.step("press")
            run.step("wait 2")
            navigate(run)
            keepalive_on.set()
            stub.handshake(timeout=30)
        run.shot("01-charm-idle-connected")

        # S1: unsolicited live caption with drop + corrupt injection
        log("== S1 live caption push (drop seq5, corrupt seq2) ==")
        rec = caption_record("فردا ساعت ۹:۱۵ جلسه با تیم داری، یادت نره!")
        summary["s1_caption"] = stub.send_caption(
            rec, drop_seq=5, corrupt_seq=2)
        run.step("wait 1")
        run.shot("02-live-caption")
        log("waiting for speaking deadline -> idle")
        run.step("wait 8")
        run.shot("03-back-idle")

        # S2: tap-to-talk voice turn (pause keepalive so its swipe
        # cannot interleave with the tap; retry tap if missed)
        log("== S2 voice turn ==")
        first = None
        for attempt in range(3):
            keepalive_on.clear()
            time.sleep(0.6)
            run.step("tap 205 230")
            keepalive_on.set()
            try:
                first = stub.wait_frame({wire.PTT_START}, timeout=8)
                break
            except TimeoutError:
                log(f"tap attempt {attempt + 1}: no PTT_START, retrying")
        assert first is not None, "tap-to-talk never started"
        run.shot("04-listening")
        summary["s2_uplink"] = stub.recv_turn(timeout=60, first=first)
        stub.send_state(1)  # thinking
        run.step("wait 1")
        run.shot("05-thinking")
        rec2 = caption_record(
            "باشه، ساعت ۲۱:۰۰ پست رو آماده می‌کنم.")
        summary["s2_caption"] = stub.send_caption(rec2)
        run.step("wait 1")
        run.shot("06-turn-speaking")
        # TTS downlink from fixture WAV (formant synth, not speech)
        wav = wave.open(str(ROOT / "voice/fixtures/tts-fixture-not-speech.wav"))
        frames = wav.readframes(wav.getnframes())
        samples = list(struct.unpack(f"<{len(frames)//2}h", frames))
        adpcm = voice_proto.AdpcmEncoder().encode(samples)
        summary["s2_downlink"] = stub.stream_tts(adpcm, len(samples))
        play = stub.wait_play_done(timeout=60)
        summary["s2_play_done"] = play
        host_pcm = voice_proto.AdpcmDecoder().decode(adpcm)
        host_crc = zlib.crc32(
            struct.pack(f"<{len(host_pcm)}h", *host_pcm)) & 0xFFFFFFFF
        summary["s2_pcm_crc_match"] = host_crc == play["play_done_pcm_crc32"]
        summary["s2_host_pcm_crc32"] = host_crc
        log(f"pcm crc host={host_crc:#010x} watch={play['play_done_pcm_crc32']:#010x} "
            f"match={summary['s2_pcm_crc_match']}")
        assert summary["s2_pcm_crc_match"]
        assert play["play_done_frames"] == summary["s2_downlink"]["downlink_frames"]
        run.shot("07-after-play-done")
        run.step("wait 4")

        # S3: stub disconnect / reconnect / resync
        log("== S3 reconnect ==")
        stub.close()
        time.sleep(1)
        stub = PhoneStub(12400, log=log)
        stub.handshake(timeout=30)
        stub.ping()
        rec3 = caption_record("دوباره وصل شدم، از همین‌جا ادامه بدیم؟")
        summary["s3_caption"] = stub.send_caption(rec3)
        run.step("wait 1")
        run.shot("08-reconnected-caption")
        run.step("wait 8")

        # S3b: phone-provided capabilities (protocol/stub level):
        # top-right corner tap = phone camera, bottom-right = GPS.
        log("== S3b phone camera/GPS requests ==")
        summary["s3b_phone"] = []
        for name, tap in [("camera", "tap 370 35"),
                          ("location", "tap 370 465")]:
            f = None
            for attempt in range(3):
                keepalive_on.clear()
                time.sleep(0.6)
                run.step(tap)
                keepalive_on.set()
                try:
                    f = stub.wait_frame({wire.ACK}, timeout=8)
                    break
                except TimeoutError:
                    log(f"phone {name} tap attempt {attempt + 1} missed")
            assert f is not None, f"phone {name} request never ACKed"
            acked, req = f[4][0], struct.unpack_from("<H", f[4], 1)[0]
            assert acked == wire.PHONE_RESP, (name, acked)
            summary["s3b_phone"].append(
                {"kind": name, "req_id": req, "resp_acked": True})
            log(f"phone {name} req={req} resp ACKed by watch")

        # S4: exit + relaunch
        log("== S4 exit/relaunch ==")
        keepalive_on.clear()
        time.sleep(0.6)
        # button exits to the watch face (verified screenshot);
        # full navigation relaunches the app (mailbox epoch bumps)
        run.step("press")
        run.step("wait 2")
        run.shot("09-back-face")
        navigate(run)
        keepalive_on.set()
        stub.handshake(timeout=30, expect_new_epoch=True)
        rec4 = caption_record("بعد از اجرای دوباره هم اینجام!")
        summary["s4_caption"] = stub.send_caption(rec4)
        run.step("wait 1")
        run.shot("10-relaunched-caption")
        keepalive_on.clear()
        time.sleep(0.6)
        run.step("press")
        run.step("wait 2")
        run.shot("11-back-face-again")

        summary["mailbox_stats"] = stub.mb.stats
        summary["bad_frames"] = stub.bad_frames
        log("ALL SCENARIOS PASSED")
    finally:
        keepalive_stop.set()
        if stub:
            stub.close()
        run.stop()
        (LOGS / "run.log").write_text("\n".join(log_lines) + "\n")
        (LOGS / "summary.json").write_text(
            json.dumps(summary, indent=2, ensure_ascii=False) + "\n")
        log(f"summary: {json.dumps(summary, ensure_ascii=False)}")


if __name__ == "__main__":
    main()
