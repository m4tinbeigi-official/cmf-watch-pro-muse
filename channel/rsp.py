"""Minimal GDB RSP client: guest RAM read/write for the mailbox.

This is the emulator mailbox transport: the host (phone stub) reads and
writes a fixed PSRAM mailbox in the guest. PacketSize is 0x1000 and the
binary 'X' packet is unsupported (empty reply), so writes use hex 'M'
packets chunked to 1024 B and reads use 'm' chunked likewise.

IMPORTANT (verified 2026-12-25): QEMU's gdb stub stops the vCPU when a
client connects / interrupts, and memory commands run while stopped.
The guest stays frozen until a 'c' (continue) packet is sent -- a
single RSP read without continue froze the watch permanently (guest
clock stopped, input bridge unacked). So every read/write here is a
transaction: interrupt (\\x03) if running, do the memory ops, then
continue. The guest is paused only for the duration of the transfer.
"""

import socket


class RSP:
    def __init__(self, port, host="127.0.0.1"):
        self.s = socket.create_connection((host, port), timeout=15)
        self.buf = b""
        self.running = False
        self.depth = 0  # >0 inside begin()/end() transaction
        # On reconnect QEMU may push an initial stop reply; drain it
        # (short timeout) so it cannot desync the first command.
        self.s.settimeout(0.5)
        try:
            self._reply()
        except (TimeoutError, OSError):
            pass
        self.s.settimeout(15)
        self.cmd("qSupported:multiprocess+")
        self.resume()

    def begin(self):
        """Batch several reads/writes into one stop/continue cycle.
        Frequent stop/continue polling starves the guest, so callers
        batch and poll at a modest rate."""
        self._stop()
        self.depth += 1

    def end(self):
        self.depth -= 1
        if self.depth == 0:
            self.resume()

    def _r(self, n=1):
        while len(self.buf) < n:
            c = self.s.recv(65536)
            if not c:
                raise EOFError("gdb stub closed")
            self.buf += c
        o, self.buf = self.buf[:n], self.buf[n:]
        return o

    def _packet(self, payload):
        d = payload.encode()
        self.s.sendall(b"$" + d + b"#" + ("%02x" % (sum(d) & 0xFF)).encode())

    def _reply(self):
        while True:
            c = self._r(1)
            if c == b"$":
                b = b""
                while not b.endswith(b"#"):
                    b += self._r(1)
                self._r(2)
                self.s.sendall(b"+")
                return b[:-1].decode(errors="replace")
            if c == b"%":  # notification: consume and keep waiting
                b = b""
                while not b.endswith(b"#"):
                    b += self._r(1)
                self._r(2)
                self.s.sendall(b"+")
            # '+'/'-' acks and stray bytes are skipped

    def _stop(self):
        if self.running:
            self.s.sendall(b"\x03")
            self._reply()  # stop reply (T..)
            self.running = False

    def close(self):
        try:
            self.resume()  # never leave the guest frozen on disconnect
        except OSError:
            pass
        try:
            self.s.close()
        except OSError:
            pass

    def resume(self):
        if not self.running:
            self._packet("c")
            self.running = True

    def cmd(self, payload):
        """Send a command while stopped; leaves the guest stopped."""
        self._stop()
        self._packet(payload)
        while True:
            r = self._reply()
            # async stop replies (T../S..) can arrive ahead of the
            # command reply after reconnect/interrupt; skip them
            if r[:1] in ("T", "S") and len(r) <= 32 and ":" in r:
                continue
            return r

    def write(self, addr, data):
        try:
            for i in range(0, len(data), 1024):
                chunk = data[i:i + 1024]
                r = self.cmd(f"M{addr + i:x},{len(chunk):x}:{chunk.hex()}")
                if r != "OK":
                    raise IOError(f"RSP write @{addr + i:#x}: {r!r}")
        finally:
            if self.depth == 0:
                self.resume()

    def read(self, addr, n):
        try:
            out = b""
            while len(out) < n:
                k = min(1024, n - len(out))
                out += bytes.fromhex(self.cmd(f"m{addr + len(out):x},{k:x}"))
            return out
        finally:
            if self.depth == 0:
                self.resume()
