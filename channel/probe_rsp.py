import socket, sys, time
class RSP:
    def __init__(self, port):
        self.s=socket.create_connection(("127.0.0.1",port),timeout=10); self.buf=b""
    def _read(self,n=1):
        while len(self.buf)<n:
            c=self.s.recv(65536)
            if not c: raise EOFError
            self.buf+=c
        o,self.buf=self.buf[:n],self.buf[n:]; return o
    def cmd(self,p):
        d=p.encode(); self.s.sendall(b"$"+d+b"#"+("%02x"%(sum(d)&0xff)).encode())
        while True:
            c=self._read(1)
            if c==b"$": break
            if c==b"%":
                b=b""
                while not b.endswith(b"#"): b+=self._read(1)
                self._read(2)
        b=b""
        while not b.endswith(b"#"): b+=self._read(1)
        self._read(2); self.s.sendall(b"+"); return b[:-1].decode(errors="replace")
r=RSP(int(sys.argv[1]))
print("supported:",r.cmd("qSupported:multiprocess+")[:80])
# NO stop: try memory write/read while guest runs
t0=time.time()
print("write:",r.cmd("M187f0000,8:78563412efbeadde"))
print("read :",r.cmd("m187f0000,8"))
# throughput: 4KB write + read
data="ab"*4096
t0=time.time(); print("write4k:",r.cmd(f"M187f1000,1000:{data}"),f"{time.time()-t0:.3f}s")
t0=time.time(); v=r.cmd("m187f1000,1000"); print("read4k len",len(v),v[:16],f"{time.time()-t0:.3f}s")
# binary write X packet
payload=bytes(range(256))*16
pkt=b"X187f2000,1000:"+payload
# escape } # $ *
esc=b""
for b in pkt:
    if b in b"}$#*": esc+=b"}"+bytes([b^0x20])
    else: esc+=bytes([b])
r.s.sendall(b"$"+esc+b"#"+("%02x"%(sum(esc)&0xff)).encode())
# read reply manually
buf=b""
while not buf.endswith(b"#"):
    buf+=r._read(1)
r._read(2); r.s.sendall(b"+"); print("X write reply:",buf)
v=r.cmd("m187f2000,100")
print("X readback head:",v[:64])
print("expected      :",payload[:32].hex())
