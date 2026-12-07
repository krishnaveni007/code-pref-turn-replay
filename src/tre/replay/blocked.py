#!/usr/bin/env python3
"""Catch-all listener for hosts the replay redirects to 127.0.0.1 (github.com, api.github.com, linear, graphite...).

Runs as root inside the container on 127.0.0.1:80 and :443. Each connection is logged to <log-dir>/blocked.jsonl
with the requested host (HTTP Host header or TLS SNI) and then closed, so the client sees a failed connection, as on
an unreachable network. Counted as `blocked_calls`.
"""
import json
import os
import socket
import sys
import threading
import time

LOG = os.path.join(sys.argv[1] if len(sys.argv) > 1 else "/logs/agent/replay", "blocked.jsonl")


def sni(data: bytes) -> str | None:
    try:
        if data[0] != 0x16:
            return None
        i = 43  # record(5) + handshake hdr(4) + version(2) + random(32)
        i += 1 + data[i]  # session id
        i += 2 + int.from_bytes(data[i:i + 2], "big")  # cipher suites
        i += 1 + data[i]  # compression
        end = i + 2 + int.from_bytes(data[i:i + 2], "big")
        i += 2
        while i < end:
            typ, ln = int.from_bytes(data[i:i + 2], "big"), int.from_bytes(data[i + 2:i + 4], "big")
            if typ == 0:
                n = int.from_bytes(data[i + 7:i + 9], "big")
                return data[i + 9:i + 9 + n].decode(errors="replace")
            i += 4 + ln
    except (IndexError, ValueError):
        return None
    return None


def handle(conn: socket.socket, port: int) -> None:
    conn.settimeout(2)
    try:
        data = conn.recv(4096)
    except OSError:
        data = b""
    host = sni(data) if port == 443 else None
    if not host and data:
        for line in data.split(b"\r\n"):
            if line.lower().startswith(b"host:"):
                host = line[5:].strip().decode(errors="replace")
    with open(LOG, "a") as fh:
        fh.write(json.dumps({"t": round(time.time(), 2), "port": port, "host": host}) + "\n")
    conn.close()


def serve(port: int) -> None:
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("127.0.0.1", port))
    s.listen(64)
    while True:
        c, _ = s.accept()
        threading.Thread(target=handle, args=(c, port), daemon=True).start()


if __name__ == "__main__":
    for p in (80, 443):
        threading.Thread(target=serve, args=(p,), daemon=True).start()
    threading.Event().wait()
