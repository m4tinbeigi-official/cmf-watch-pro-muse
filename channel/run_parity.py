#!/usr/bin/env python3
"""Charm-parity proof in the WP1 emulator (see PARITY-NOTES.md).

One boot, milestones:
  M1 hold-to-talk start + tap-again-to-end (side button = exit;
     intercept impossible from app/loader, documented)
  M2 approval cards: approve AND deny, Persian Vazirmatn bitmaps
  M3 history live sync (3 entries) + notes start/stop/transcript
  M5 minigame (tap the disc, score) + settings (accent/timeout)
  M4 offline queue: stub gone >15 s, compose 3, exit/relaunch,
     reconnect -> flushed in order with ACKs; settings survive too
Screenshots -> reverse/shots/muse-parity/, log -> channel/logs/parity.log
Emulator only; no physical watch contact.
"""
import json
import struct
import sys
import threading
import time
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "phone-stub"))

import wire  # noqa: E402
from phone_stub import PhoneStub  # noqa: E402
import render_fa  # noqa: E402
import run_channel as rc  # noqa: E402  (navigate/find_calc_row/log reuse)

SHOTS = ROOT / "reverse" / "shots" / "muse-parity"
LOGS = HERE / "logs"
rc.SHOTS = SHOTS
log = rc.log


def record(text, size=18, bold=False, fg=(255, 255, 255), max_w=340):
    rec, mask, lines = render_fa.make_record(
        text, max_w=max_w, size=size, bold=bold, fg=fg)
    log(f"record {text!r}: {len(rec)}B mask {mask.size}")
    assert len(rec) <= 4608, f"record {len(rec)}B exceeds watch arena"
    return rec


def main():
    SHOTS.mkdir(parents=True, exist_ok=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    summary = {}
    args = types.SimpleNamespace(
        app=str(ROOT / "reverse/build/app-patched-muse.bin"),
        nor=str(ROOT / "reverse/build/nor-chan.bin"),
        rom=str(ROOT / "emulator-work/fixtures/probe-rom.bin"),
        qemu=str(ROOT / "emulator-work/runtime/qemu-system-arm"),
        out=str(SHOTS), timeout=900, script=None, step=[],
        gdb=12400, gdb_stop=False, monitor=False, qemu_arg=[])
    run = rc.run_wp1.Run(args)
    stub = None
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

    def tap(x, y, hold=0.15):
        keepalive_on.clear()
        time.sleep(0.5)
        run.step(f"tap {x} {y} {hold}")
        keepalive_on.set()

    def swipe(x1, y1, x2, y2):
        keepalive_on.clear()
        time.sleep(0.5)
        run.step(f"swipe {x1} {y1} {x2} {y2} 12 0.04")
        run.step("wait 0.8")
        keepalive_on.set()

    def ping():
        stub.send(wire.PING, 9)
        stub.pump(timeout=0.3)

    try:
        run.start()
        run.step("waitframe 40 60")
        run.step("wait 2")
        for attempt in range(3):
            try:
                rc.navigate(run)
                break
            except RuntimeError:
                log(f"navigate attempt {attempt + 1} failed, back to face")
                run.step("press")
                run.step("wait 2")
        else:
            raise RuntimeError("navigation failed 3x")
        keepalive_on.set()
        stub = PhoneStub(12400, log=log)
        stub.handshake(timeout=30)
        ping()
        run.shot("01-idle-connected")

        # ---- M1 hold-to-talk, tap-again-to-end ----
        log("== M1 hold-to-talk ==")
        keepalive_on.clear()
        time.sleep(0.5)
        holder = threading.Thread(
            target=lambda: run.step("tap 205 230 1.4"), daemon=True)
        holder.start()
        first = stub.wait_frame({wire.PTT_START}, timeout=10)
        during_hold = holder.is_alive()
        log(f"PTT_START received during_hold={during_hold}")
        holder.join(timeout=5)
        keepalive_on.set()
        run.step("wait 1")
        run.shot("02-hold-listening")
        tap(205, 230)  # press again = end utterance early
        turn = stub.recv_turn(timeout=30, first=first)
        summary["m1"] = {"ptt_start_during_hold": during_hold, **turn}
        assert turn["uplink_frames"] < 79, "utterance not ended early"
        stub.send_state(3)
        run.step("wait 1")
        run.shot("03-after-end-idle")
        ping()

        # ---- M2 approval cards: approve, then deny ----
        log("== M2 approval approve ==")
        rec = record("پست کانال رو ساعت ۲۱ منتشر کنم؟", size=20, bold=True)
        summary["m2_approve_card"] = stub.send_approval(7, rec, kind=1)
        run.step("wait 1")
        run.shot("04-approval-card")
        tap(300, 400)  # YES (right)
        decision = stub.wait_decision(7, timeout=15)
        assert decision == 1
        summary["m2_approve_decision"] = decision
        run.step("wait 1")
        run.shot("05-after-approve-home")
        ping()
        log("== M2 approval deny ==")
        rec = record("پرداخت رو تأیید می‌کنی؟", size=20, bold=True)
        summary["m2_deny_card"] = stub.send_approval(8, rec, kind=2)
        run.step("wait 1")
        run.shot("06-approval-card-2")
        tap(110, 400)  # NO (left)
        decision = stub.wait_decision(8, timeout=15)
        assert decision == 0
        summary["m2_deny_decision"] = decision
        run.step("wait 1")
        ping()

        # ---- M3 history live sync + notes ----
        log("== M3 history sync ==")
        rec = record("پست آماده شد\nجلسه فردا ۹:۱۵\nقهوه ثبت شد", size=16)
        summary["m3_history"] = stub.send_history(3, rec)
        swipe(205, 150, 205, 400)  # swipe down = history
        run.shot("07-history-live")
        tap(205, 300)  # back home
        ping()
        log("== M3 notes flow ==")
        swipe(205, 400, 205, 150)  # swipe up = menu
        run.shot("08-menu")
        tap(205, 156)  # NOTES row
        run.step("wait 0.8")
        run.shot("09-notes")
        tap(205, 440)  # REC
        stub.wait_frame({wire.NOTE_START}, timeout=15)
        log("NOTE_START received")
        run.step("wait 1")
        run.shot("10-notes-recording")
        tap(205, 440)  # STOP
        stub.wait_frame({wire.NOTE_STOP}, timeout=15)
        log("NOTE_STOP received")
        rec = record("یادداشت: جلسه فردا ساعت ۹", size=18)
        summary["m3_transcript"] = stub.send_transcript(rec)
        run.step("wait 1")
        run.shot("11-notes-transcript")
        tap(205, 200)  # back home
        ping()

        # ---- M5 minigame ----
        log("== M5 minigame ==")
        swipe(205, 400, 205, 150)
        tap(205, 274)  # GAME row
        run.step("wait 0.8")
        run.shot("12-game-start")
        # find the accent-orange target disc centroid and tap it
        from PIL import Image
        import numpy as np
        im = np.asarray(Image.open(SHOTS / "frame.ppm").convert("RGB"),
                        dtype=np.int32)
        # frame.ppm colours are scaled ~0.7x: accent disc ~(175,113,0)
        mask = (im[:, :, 0] > 140) & (im[:, :, 1] > 80) & \
               (im[:, :, 1] < 150) & (im[:, :, 2] < 40)
        mask[:110, :] = False
        ys, xs = np.nonzero(mask)
        assert len(xs) > 500, f"target disc not found ({len(xs)} px)"
        tx, ty = int(xs.mean()), int(ys.mean())
        log(f"game target centroid=({tx},{ty}) px={len(xs)}")
        tap(tx, ty)
        run.step("wait 0.8")
        run.shot("13-game-score1")
        summary["m5_game_target"] = [tx, ty]
        tap(35, 50)  # X exit corner
        run.step("wait 0.8")
        ping()

        # ---- M5 settings ----
        log("== M5 settings ==")
        swipe(205, 400, 205, 150)
        tap(205, 392)  # SETTINGS row
        run.step("wait 0.8")
        run.shot("14-settings-default")
        tap(205, 156)  # ACCENT: orange -> cyan
        run.step("wait 0.5")
        tap(205, 274)  # CAPTION TIME: 6s -> 10s
        run.step("wait 0.8")
        run.shot("15-settings-changed")
        tap(35, 50)  # back home
        run.step("wait 0.8")
        run.shot("16-home-cyan-accent")
        ping()

        # ---- M4 offline queue + persistence ----
        log("== M4 offline queue ==")
        stub.close()
        stub = None
        log("stub disconnected; waiting 17s for watch link-down (15s)")
        run.step("wait 17")
        run.shot("17-offline")
        tap(370, 35)   # queue phone-camera request
        run.step("wait 1")
        tap(370, 465)  # queue phone-location request
        run.step("wait 1")
        swipe(205, 400, 205, 150)  # menu
        tap(205, 156)  # notes
        run.step("wait 0.8")
        tap(205, 440)  # REC offline -> queue note marker
        run.step("wait 1")
        run.shot("18-queued-notes-q3")
        tap(205, 200)  # home
        run.step("wait 0.8")
        run.shot("19-home-q3-offline")

        log("== M4 exit/relaunch, reconnect, flush ==")
        keepalive_on.clear()
        time.sleep(0.5)
        run.step("press")  # side button = clean exit to face
        run.step("wait 2")
        run.shot("20-back-face")
        for attempt in range(3):
            try:
                rc.navigate(run)
                break
            except RuntimeError:
                log(f"navigate attempt {attempt + 1} failed, back to face")
                run.step("press")
                run.step("wait 2")
        else:
            raise RuntimeError("navigation failed 3x")
        keepalive_on.set()
        stub = PhoneStub(12400, log=log)
        stub.handshake(timeout=30, expect_new_epoch=True)
        deadline = time.time() + 40
        while len(stub.queue_log) < 3 and time.time() < deadline:
            stub.pump(timeout=0.5)
            if int(time.time()) % 3 == 0:
                ping()
        log(f"queue flushed after relaunch: {stub.queue_log}")
        kinds = [k for _, k, _ in stub.queue_log]
        qseqs = [q for q, _, _ in stub.queue_log]
        assert kinds == [1, 2, 3], f"queue order wrong: {stub.queue_log}"
        assert qseqs == sorted(qseqs) and len(set(qseqs)) == 3
        summary["m4_queue_flushed"] = stub.queue_log
        run.step("wait 2")
        ping()
        run.shot("21-after-flush-q0")

        # settings survived exit/relaunch (retained store)
        swipe(205, 400, 205, 150)
        tap(205, 392)  # SETTINGS
        run.step("wait 0.8")
        run.shot("22-settings-after-relaunch")
        tap(35, 50)
        run.step("wait 0.8")
        ping()
        run.shot("23-home-after-relaunch")
        keepalive_on.clear()
        time.sleep(0.5)
        run.step("press")
        run.step("wait 2")
        run.shot("24-back-face-again")
        summary["bad_frames"] = stub.bad_frames
        log("ALL PARITY SCENARIOS PASSED")
    finally:
        keepalive_stop.set()
        if stub:
            stub.close()
        run.stop()
        (LOGS / "parity.log").write_text("\n".join(rc.log_lines) + "\n")
        (LOGS / "parity-summary.json").write_text(
            json.dumps(summary, indent=2, ensure_ascii=False) + "\n")
        log(f"parity summary: {json.dumps(summary, ensure_ascii=False)}")


if __name__ == "__main__":
    main()
