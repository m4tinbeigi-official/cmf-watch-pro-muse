#!/usr/bin/env python3
"""Diagnose H2W delivery + guest sleep: immediate handshake, keepalive."""
import sys
import threading
import time
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import wire
from phone_stub import PhoneStub
from run_channel import navigate, SHOTS
import run_channel

args = types.SimpleNamespace(
    app=str(ROOT / "reverse/build/app-patched-muse.bin"),
    nor=str(ROOT / "reverse/build/nor-chan.bin"),
    rom=str(ROOT / "emulator-work/fixtures/probe-rom.bin"),
    qemu=str(ROOT / "emulator-work/runtime/qemu-system-arm"),
    out=str(SHOTS), timeout=300, script=None, step=[],
    gdb=12400, gdb_stop=False, monitor=False, qemu_arg=[])
run = run_channel.run_wp1.Run(args)
stop = threading.Event()


def keepalive():
    while not stop.wait(4):
        try:
            run.step("swipe 205 470 260 470 4 0.03")
        except Exception as e:
            print("keepalive err", e, flush=True)


try:
    run.start()
    run.step("waitframe 40 60")
    run.step("wait 2")
    navigate(run)
    t = threading.Thread(target=keepalive, daemon=True)
    t.start()
    stub = PhoneStub(12400, log=print)
    try:
        stub.handshake(timeout=25)
    except TimeoutError:
        print("FAIL header:", stub.mb.header(), flush=True)
        lines = (SHOTS / "uart0.log").read_text(errors="ignore").strip().splitlines()
        print("FAIL uart tail:", lines[-1] if lines else "", flush=True)
        raise
    print("HANDSHAKE OK", stub.mb.header(), flush=True)
    stub.ping()
    print("PING OK", flush=True)
    time.sleep(10)
    print("after 10s idle+keepalive:", stub.mb.header(), flush=True)
    stub.ping()
    print("PING2 OK", flush=True)
    run.shot("diag-idle")
finally:
    stop.set()
    run.stop()
