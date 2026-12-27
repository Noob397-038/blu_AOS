"""A minimal VNC viewer, for measuring: it asks the server for every update it will send, counts
them, and can drag the pointer. scripts/perf.py runs it; it is not a viewer to look through.

    vnc_probe.py PORT SECONDS [drag X0 Y0 X1 Y1 MOVES_PER_SECOND]

VNC_ENCODING chooses how the pictures are asked for: "tight" (with JPEG; what TigerVNC's own viewer
uses, and the default), "lossless" (Tight without JPEG) or "zrle". Prints one line of JSON.
"""

import json
import math
import os
import socket
import struct
import sys
import threading
import time

ENCODINGS = {"zrle": [16], "tight": [7, -24, -254], "lossless": [7, -254]}   # -24: JPEG quality 8; -254: compression 2


def main() -> None:
    port, seconds = int(sys.argv[1]), float(sys.argv[2])
    drag = [int(v) for v in sys.argv[4:9]] if len(sys.argv) > 3 and sys.argv[3] == "drag" else None
    sock = socket.create_connection(("127.0.0.1", port))
    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

    def recv(n: int) -> bytes:
        data = bytearray()
        while len(data) < n:
            chunk = sock.recv(min(n - len(data), 1 << 20))
            if not chunk:
                raise ConnectionError("the server closed the connection")
            data += chunk
        return bytes(data)

    # The handshake: protocol 3.8, no authentication (the server listens on localhost only), a shared session.
    recv(12)
    sock.sendall(b"RFB 003.008\n")
    recv(recv(1)[0])
    sock.sendall(b"\x01")
    recv(4)
    sock.sendall(b"\x01")
    width, height = struct.unpack(">HH", recv(4))
    recv(16)
    recv(struct.unpack(">I", recv(4))[0])
    sock.sendall(struct.pack(">BxxxBBBBHHHBBBxxx", 0, 32, 24, 0, 1, 255, 255, 255, 16, 8, 0))   # 32 bits a pixel
    wanted = ENCODINGS[os.environ.get("VNC_ENCODING", "tight")]
    sock.sendall(struct.pack(">BxH", 2, len(wanted)) + b"".join(struct.pack(">i", e) for e in wanted))

    lock = threading.Lock()
    stats = {"updates": 0, "bytes": 0, "pixels": 0, "moves": None}
    stop = time.monotonic() + seconds

    def ask(incremental: int) -> None:
        with lock:
            sock.sendall(struct.pack(">BBHHHH", 3, incremental, 0, 0, width, height))

    def compact() -> int:
        n = recv(1)[0]
        size = n & 0x7F
        if n & 0x80:
            n = recv(1)[0]
            size |= (n & 0x7F) << 7
            if n & 0x80:
                size |= recv(1)[0] << 14
        return size

    def tight(w: int, h: int) -> int:
        """Read past one Tight rectangle; return how many bytes it was."""
        kind = recv(1)[0] >> 4
        if kind == 0x8:                 # one colour
            recv(3)
            return 4
        if kind == 0x9:                 # JPEG
            n = compact()
            recv(n)
            return n + 3
        raw, used = w * h * 3, 1
        if kind & 0x4:                  # a filter is named
            used += 1
            if recv(1)[0] == 1:         # a palette
                colours = recv(1)[0] + 1
                recv(colours * 3)
                used += 1 + colours * 3
                raw = ((w + 7) // 8) * h if colours == 2 else w * h
        if raw < 12:
            recv(raw)
            return used + raw
        n = compact()
        recv(n)
        return used + n + 2

    def pointer() -> None:
        x0, y0, x1, y1, rate = drag

        def send(buttons: int, x: int, y: int) -> None:
            with lock:
                sock.sendall(struct.pack(">BBHH", 5, buttons, x, y))

        send(0, x0, y0)
        time.sleep(0.15)
        send(1, x0, y0)
        begun, moves = time.monotonic(), 0
        while time.monotonic() < stop - 0.3:
            k = (1 - math.cos((time.monotonic() - begun) * 2.2)) / 2      # there and back, easing at the ends
            send(1, round(x0 + (x1 - x0) * k), round(y0 + (y1 - y0) * k))
            moves += 1
            time.sleep(max(0.0, begun + moves / rate - time.monotonic()))
        send(0, x0, y0)
        stats["moves"] = moves

    ask(0)
    if drag:
        threading.Thread(target=pointer, daemon=True).start()
    first, begun = True, time.monotonic()
    sock.settimeout(0.5)
    while time.monotonic() < stop:
        try:
            kind = recv(1)[0]
        except (socket.timeout, TimeoutError):
            continue
        sock.settimeout(5)
        if kind == 0:                   # a framebuffer update
            size = pixels = 0
            for _ in range(struct.unpack(">xH", recv(3))[0]):
                _x, _y, w, h, encoding = struct.unpack(">HHHHi", recv(12))
                if encoding == 16:
                    n = struct.unpack(">I", recv(4))[0]
                    recv(n)
                    size += n
                elif encoding == 7:
                    size += tight(w, h)
                elif encoding == 0:
                    recv(w * h * 4)
                    size += w * h * 4
                else:
                    raise SystemExit(f"an encoding that was not asked for: {encoding}")
                pixels += w * h
            if not first:               # the first is the whole screen: not what is being measured
                stats["updates"] += 1
                stats["bytes"] += size
                stats["pixels"] += pixels
            first = False
            ask(1)
        elif kind == 3:                 # the clipboard
            recv(3)
            recv(struct.unpack(">I", recv(4))[0])
        elif kind == 1:                 # a colour map
            recv(3)
            recv(struct.unpack(">H", recv(2))[0] * 6)
        sock.settimeout(0.5)
    span = time.monotonic() - begun
    print(json.dumps({"mbit": round(stats["bytes"] * 8 / span / 1e6, 1),
                      "megapixels_a_second": round(stats["pixels"] / span / 1e6, 2), "moves": stats["moves"]}))


if __name__ == "__main__":
    main()
