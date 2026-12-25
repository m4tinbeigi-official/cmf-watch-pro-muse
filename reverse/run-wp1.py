#!/usr/bin/env python3
"""Headless WP1 (CMF Watch Pro 1st gen) patch-test loop.

Boots the experimental QEMU machine `wp1-startup-probe` with a given
nor.bin (-bios, exact 32 MiB) + app.bin (-kernel, copied by QEMU over
NOR+0x10000, XIP at 0x10000000), injects scripted input through the
QEMU_WP1_INPUT file bridge, captures QEMU_WP1_FRAME (410x502 PPM) as PNGs,
and exits cleanly on timeout/completion. Emulator only; never touches a
physical watch. Input files are opened read-only by QEMU (guest NOR writes
live in emulator RAM), so fixtures are not modified.

Usage:
  run-wp1.py [--app PATH] [--nor PATH] [--rom PATH] [--out DIR]
             [--timeout SEC] [--script FILE] [--step '...']...
             [--gdb PORT] [--monitor] [--qemu-arg ARG]...

Defaults point at ../emulator-work/{fixtures,runtime,deps} relative to this
script, so a stock boot is just:  ./run-wp1.py --out /tmp/run1

Script steps (one per line, '#' comments; also repeatable --step):
  wait SEC                 sleep (real seconds)
  shot NAME                save current frame as <out>/NAME.png (+ .ppm kept)
  waitframe [MINCOLORS] [TIMEOUT]   wait until frame has >= MINCOLORS colors
  touch X Y DOWN           raw bridge line (DOWN 0/1), waits for .ack
  tap X Y [HOLD]           touch down, hold HOLD s (default .15), up
  swipe X1 Y1 X2 Y2 [N] [STEP_DELAY]  paced drag, N moves (default 12, .06 s)
  button DOWN              raw side-button line, waits for .ack
  press [HOLD]             button 1, hold (default .25 s), button 0
  time EPOCH TZSEC         bridge 'time' (sets RTC)
  power PCT CHARGER        bridge 'power'
  sensor NAME VALUE        bridge 'sensor'
  raw LINE...              append LINE verbatim to input file
  uartwait REGEX [TIMEOUT] wait until uart0.log matches REGEX
With no script: wait 25 s, shot watchface, press, wait 3, shot after-press.
Exit code 0 if QEMU ran until script end/timeout and was terminated cleanly.
"""
import argparse, os, re, shutil, signal, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
EW = HERE.parent / "emulator-work"

def log(*a): print(f"[{time.strftime('%H:%M:%S')}]", *a, flush=True)

class Run:
    def __init__(self, args):
        self.args = args
        self.out = Path(args.out).resolve()
        self.out.mkdir(parents=True, exist_ok=True)
        self.input = self.out / "input.txt"
        self.frame = self.out / "frame.ppm"
        self.uart = self.out / "uart0.log"
        self.proc = None
        self.t0 = None

    def start(self):
        a = self.args
        # -L dir must contain probe-rom.bin (exact 64 KiB); symlink, don't copy.
        rom = Path(a.rom).resolve()
        link = self.out / "probe-rom.bin"
        if link.is_symlink() or link.exists(): link.unlink()
        link.symlink_to(rom)
        self.input.write_text("")
        for f in (self.frame, self.uart, Path(str(self.input) + ".ack")):
            if f.exists(): f.unlink()
        env = dict(os.environ)
        deps = EW / "deps/extracted/usr/lib/x86_64-linux-gnu"
        if deps.is_dir():
            env["LD_LIBRARY_PATH"] = str(deps) + os.pathsep + env.get("LD_LIBRARY_PATH", "")
        env.update(QEMU_WP1_FRAME=str(self.frame), QEMU_WP1_INPUT=str(self.input),
                   QEMU_WP1_MOTOR_LOG=str(self.out / "motor.log"))
        cmd = [str(Path(a.qemu).resolve()), "-M", "wp1-startup-probe",
               "-L", str(self.out),
               "-bios", str(Path(a.nor).resolve()),
               "-kernel", str(Path(a.app).resolve()),
               "-display", "none",
               "-serial", "none",
               "-chardev", f"file,id=wp1-console,path={self.uart}",
               "-icount", "shift=3,align=off"]
        if a.monitor:
            cmd += ["-monitor", f"unix:{self.out}/monitor.sock,server,nowait"]
        else:
            cmd += ["-monitor", "none"]
        if a.gdb:
            cmd += ["-gdb", f"tcp::{a.gdb}"] + (["-S"] if a.gdb_stop else [])
        cmd += a.qemu_arg
        log("cmd:", " ".join(cmd))
        self.qlog = open(self.out / "qemu.log", "wb")
        self.proc = subprocess.Popen(cmd, env=env, stdout=self.qlog,
                                     stderr=subprocess.STDOUT)
        self.t0 = time.time()

    def elapsed(self): return time.time() - self.t0

    def check_alive(self):
        rc = self.proc.poll()
        if rc is not None:
            raise RuntimeError(f"QEMU exited early rc={rc}; see {self.out}/qemu.log")

    def send(self, line, wait_ack=True, ack_timeout=5.0):
        """Append one bridge line; wait until .ack offset covers it.

        Bridge polls input every 33 ms real time but defers the next line
        until 50 ms (touch) / 80 ms (button) of *guest* time after a state
        transition, and defers a swipe release by one extra poll. The .ack
        file holds the consumed byte offset, so waiting for it is the only
        reliable 'guest saw it' signal."""
        self.check_alive()
        with open(self.input, "a") as f: f.write(line + "\n")
        target = self.input.stat().st_size
        log(f"{self.elapsed():6.2f}s -> {line}")
        if not wait_ack: return
        ack = Path(str(self.input) + ".ack")
        deadline = time.time() + ack_timeout
        while time.time() < deadline:
            try:
                if int(ack.read_text().strip() or 0) >= target: return
            except (OSError, ValueError):
                pass
            self.check_alive(); time.sleep(0.02)
        log(f"WARNING: no ack for {line!r} within {ack_timeout}s (guest asleep?)")

    def frame_colors(self):
        try:
            from PIL import Image
            im = Image.open(self.frame); im.load()
            c = im.getcolors(maxcolors=1 << 20)
            return len(c) if c else 1 << 20, im
        except Exception:
            return 0, None

    def shot(self, name):
        n, im = self.frame_colors()
        dst = self.out / f"{name}.png"
        if im is not None:
            im.save(dst)
        elif self.frame.exists():
            dst = self.out / f"{name}.ppm"; shutil.copy(self.frame, dst)
        else:
            log(f"{self.elapsed():6.2f}s shot {name}: NO FRAME FILE"); return None
        log(f"{self.elapsed():6.2f}s shot {name}: {dst} colors={n}")
        return dst

    def wait(self, sec):
        end = time.time() + sec
        while time.time() < end:
            self.check_alive(); time.sleep(min(0.1, max(0, end - time.time())))

    def step(self, line):
        parts = line.split()
        if not parts or line.startswith("#"): return
        op, rest = parts[0], parts[1:]
        if op == "wait": self.wait(float(rest[0]))
        elif op == "shot": self.shot(rest[0])
        elif op == "waitframe":
            want = int(rest[0]) if rest else 8
            timeout = float(rest[1]) if len(rest) > 1 else 40
            end = time.time() + timeout
            while time.time() < end:
                n, _ = self.frame_colors()
                if n >= want:
                    log(f"{self.elapsed():6.2f}s frame ready colors={n}"); return
                self.check_alive(); time.sleep(0.25)
            log(f"WARNING: frame still <{want} colors after {timeout}s")
        elif op == "touch": self.send(f"touch {rest[0]} {rest[1]} {rest[2]}")
        elif op == "tap":
            x, y = rest[0], rest[1]; hold = float(rest[2]) if len(rest) > 2 else 0.15
            self.send(f"touch {x} {y} 1"); self.wait(hold); self.send(f"touch {x} {y} 0")
        elif op == "swipe":
            x1, y1, x2, y2 = map(int, rest[:4])
            n = int(rest[4]) if len(rest) > 4 else 12
            delay = float(rest[5]) if len(rest) > 5 else 0.06
            self.send(f"touch {x1} {y1} 1"); self.wait(delay)
            for i in range(1, n + 1):
                x = round(x1 + (x2 - x1) * i / n); y = round(y1 + (y2 - y1) * i / n)
                # Moves must be paced: unpaced moves in one bridge poll batch
                # collapse to the final position (no swipe velocity).
                self.send(f"touch {x} {y} 1"); self.wait(delay)
            self.wait(0.1); self.send(f"touch {x2} {y2} 0")
        elif op == "button": self.send(f"button {rest[0]}")
        elif op == "press":
            hold = float(rest[0]) if rest else 0.25
            self.send("button 1"); self.wait(hold); self.send("button 0")
        elif op == "time": self.send(f"time {rest[0]} {rest[1]}")
        elif op == "power": self.send(f"power {rest[0]} {rest[1]}")
        elif op == "sensor": self.send(f"sensor {rest[0]} {rest[1]}")
        elif op == "raw": self.send(line[4:])
        elif op == "uartwait":
            pat = re.compile(rest[0]); timeout = float(rest[1]) if len(rest) > 1 else 40
            end = time.time() + timeout
            while time.time() < end:
                try:
                    if pat.search(self.uart.read_text(errors="replace")):
                        log(f"{self.elapsed():6.2f}s uart matched {rest[0]!r}"); return
                except OSError: pass
                self.check_alive(); time.sleep(0.25)
            log(f"WARNING: uart never matched {rest[0]!r} within {timeout}s")
        else:
            raise ValueError(f"unknown step: {line!r}")

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.send_signal(signal.SIGTERM)
            try: self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill(); self.proc.wait(timeout=5)
            log(f"QEMU stopped rc={self.proc.returncode} after {self.elapsed():.1f}s")

def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--app", default=str(EW / "fixtures/app.bin"))
    p.add_argument("--nor", default=str(EW / "fixtures/nor.bin"))
    p.add_argument("--rom", default=str(EW / "fixtures/probe-rom.bin"))
    p.add_argument("--qemu", default=str(EW / "runtime/qemu-system-arm"))
    p.add_argument("--out", default=str(HERE / "run-out"))
    p.add_argument("--timeout", type=float, default=120, help="hard wall-clock cap")
    p.add_argument("--script", help="file of steps, one per line")
    p.add_argument("--step", action="append", default=[], help="one step (repeatable)")
    p.add_argument("--gdb", type=int, metavar="PORT", help="enable gdb stub on PORT")
    p.add_argument("--gdb-stop", action="store_true", help="with --gdb, freeze CPU at start (-S)")
    p.add_argument("--monitor", action="store_true", help="HMP monitor unix socket in --out")
    p.add_argument("--qemu-arg", action="append", default=[], help="extra QEMU arg (repeatable)")
    args = p.parse_args()
    for name in ("app", "nor", "rom", "qemu"):
        if not Path(getattr(args, name)).is_file():
            p.error(f"--{name} not found: {getattr(args, name)}")
    steps = []
    if args.script:
        steps += [l.strip() for l in Path(args.script).read_text().splitlines()]
    steps += args.step
    if not steps:
        steps = ["waitframe 40 60", "wait 2", "shot watchface",
                 "press", "wait 3", "shot after-press"]
    run = Run(args)
    deadline = time.time() + args.timeout
    try:
        run.start()
        for s in steps:
            if time.time() > deadline:
                log("hard timeout reached; stopping"); break
            run.step(s)
    finally:
        run.stop()
    log(f"artifacts in {run.out} (uart0.log, qemu.log, *.png)")

if __name__ == "__main__":
    main()
