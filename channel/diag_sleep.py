#!/usr/bin/env python3
"""Does guest freeze without RSP access? Then with one RSP read?"""
import sys
import threading
import time
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
from run_channel import navigate, SHOTS
import run_channel
from rsp import RSP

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


def uart_tail():
    p = SHOTS / "uart0.log"
    lines = p.read_text(errors="ignore").strip().splitlines()
    return lines[-1] if lines else ""


try:
    run.start()
    run.step("waitframe 40 60")
    run.step("wait 2")
    navigate(run)
    print("launched; uart:", uart_tail(), flush=True)
    t = threading.Thread(target=keepalive, daemon=True)
    t.start()
    for i in range(3):
        time.sleep(5)
        print(f"no-RSP +{(i + 1) * 5}s uart:", uart_tail(), flush=True)
    run.shot("diag-norsp")
    rsp = RSP(12400)
    print("RSP header read:", rsp.read(0x187E0000, 64).hex(), flush=True)
    for i in range(3):
        time.sleep(5)
        print(f"after-RSP +{(i + 1) * 5}s uart:", uart_tail(), flush=True)
    run.shot("diag-afterrsp")
finally:
    stop.set()
    run.stop()
