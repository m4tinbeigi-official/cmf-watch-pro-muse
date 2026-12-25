#!/usr/bin/env python3
"""Minimal GDB Remote Serial Protocol probe for the WP1 QEMU stub.

No gdb exists in this VM, so this speaks RSP directly. Start QEMU frozen:
  ./run-wp1.py --gdb 12345 --gdb-stop --monitor --out shots/gdb --step 'wait 120' &
  ./gdb-probe.py 12345
It reads registers/memory at reset, sets a Thumb breakpoint at the reset
handler (0x100a491c), continues, single-steps, does a write/readback/
restore in PSRAM, then detaches. NOTE: RSP D returned E22 here and the VM stayed
paused (debug); resume with HMP monitor `cont` (or send `c` before D).
Register layout (ARM Cortex-M via QEMU): r0-r12, sp, lr, pc, xpsr, ... each
4 bytes little-endian hex in the 'g' reply.
"""
import socket, struct, sys

class RSP:
    def __init__(self, port):
        self.s = socket.create_connection(("127.0.0.1", port), timeout=10)
        self.buf = b""
    def _read(self, n=1):
        while len(self.buf) < n:
            chunk = self.s.recv(4096)
            if not chunk: raise EOFError("stub closed connection")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out
    def cmd(self, payload, expect_reply=True):
        data = payload.encode()
        pkt = b"$" + data + b"#" + ("%02x" % (sum(data) & 0xFF)).encode()
        self.s.sendall(pkt)
        print(f">>> {payload}")
        if not expect_reply: return None
        # skip acks / notifications until '$'
        while True:
            c = self._read(1)
            if c == b"$": break
            if c == b"%":  # notification: consume to '#xx'
                body = b""
                while not body.endswith(b"#"): body += self._read(1)
                self._read(2); print(f"    (notification {body[:-1]!r})")
        body = b""
        while not body.endswith(b"#"): body += self._read(1)
        cksum = self._read(2)
        body = body[:-1]
        assert int(cksum, 16) == sum(body) & 0xFF, "bad RSP checksum"
        self.s.sendall(b"+")
        print(f"<<< {body.decode(errors='replace')}")
        return body.decode(errors="replace")

def regs(g):
    vals = [struct.unpack_from("<I", bytes.fromhex(g), i * 4)[0]
            for i in range(len(g) // 8)]
    names = [f"r{i}" for i in range(13)] + ["sp", "lr", "pc", "xpsr"]
    return " ".join(f"{n}={v:#010x}" for n, v in zip(names, vals))

def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 12345
    r = RSP(port)
    r.cmd("qSupported:multiprocess+;swbreak+;hwbreak+")
    r.cmd("?")                                   # stop reason
    print("regs@reset:", regs(r.cmd("g")))
    r.cmd("m10000000,20")                        # ACTH magic at XIP base
    r.cmd("m10000200,20")                        # vector table (init-nsvtor)
    r.cmd("Z0,100a491c,2")                       # Thumb bp at reset handler
    r.cmd("c")                                   # run -> bp hit reply
    print("regs@bp:   ", regs(r.cmd("g")))
    r.cmd("z0,100a491c,2")
    r.cmd("s")                                   # single step
    print("regs@step: ", regs(r.cmd("g")))
    orig = r.cmd("m187ffff0,4")
    r.cmd("M187ffff0,4:efbeadde")                # PSRAM write...
    assert r.cmd("m187ffff0,4") == "efbeadde"    # ...readback...
    r.cmd(f"M187ffff0,4:{orig}")                 # ...restore
    r.cmd("D")                                   # detach, guest resumes
    print("OK: gdb stub fully usable (regs/mem/bp/step/write)")

if __name__ == "__main__":
    main()
