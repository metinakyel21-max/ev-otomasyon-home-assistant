#!/usr/bin/env python3
"""A dependency-free Home Assistant websocket client.

`tools/deploy_evim.py` reached for aiohttp, which is not installed on this
machine -- so the resource-registration and dashboard-save steps would have
failed even once ssh was open. RFC 6455 client framing is about eighty lines,
which is less surface than the dependency it replaces, so it is written here.

    from ha_ws import ws_session
    results, err = ws_session(host, port, token, [{"type": "lovelace/resources"}])

`results` is the list of `result` messages in the order the commands were sent.
Errors are returned, never raised, so callers can report them as a failed step.
"""
import base64
import json
import os
import secrets
import socket
import struct

__all__ = ["ws_session", "WSError"]


class WSError(Exception):
    pass


class _WS:
    """Minimal synchronous client: text frames, client-masked, no extensions."""

    def __init__(self, host, port, path="/api/websocket", timeout=25):
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.settimeout(timeout)
        self.buf = b""
        key = base64.b64encode(os.urandom(16)).decode()
        req = (f"GET {path} HTTP/1.1\r\n"
               f"Host: {host}:{port}\r\n"
               "Upgrade: websocket\r\n"
               "Connection: Upgrade\r\n"
               f"Sec-WebSocket-Key: {key}\r\n"
               "Sec-WebSocket-Version: 13\r\n\r\n")
        self.sock.sendall(req.encode())
        head = self._read_until(b"\r\n\r\n")
        if b" 101 " not in head.split(b"\r\n")[0]:
            raise WSError(f"upgrade reddedildi: {head.split(chr(13).encode())[0][:80]!r}")

    # -- transport ---------------------------------------------------------
    def _read_until(self, marker):
        while marker not in self.buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise WSError("bağlantı el sıkışma sırasında kapandı")
            self.buf += chunk
        head, self.buf = self.buf.split(marker, 1)
        return head + marker

    def _read_exactly(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(max(4096, n - len(self.buf)))
            if not chunk:
                raise WSError("bağlantı beklenmedik şekilde kapandı")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    # -- framing -----------------------------------------------------------
    def send(self, obj):
        payload = json.dumps(obj).encode()
        n = len(payload)
        header = bytearray([0x81])                     # FIN + text
        if n < 126:
            header.append(0x80 | n)
        elif n < (1 << 16):
            header.append(0x80 | 126)
            header += struct.pack(">H", n)
        else:
            header.append(0x80 | 127)
            header += struct.pack(">Q", n)
        mask = secrets.token_bytes(4)
        header += mask
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(bytes(header) + masked)

    def recv(self):
        """Return the next JSON message, answering pings and joining fragments."""
        data, opcode = b"", None
        while True:
            b0, b1 = self._read_exactly(2)
            fin = b0 & 0x80
            op = b0 & 0x0F
            length = b1 & 0x7F
            if length == 126:
                length = struct.unpack(">H", self._read_exactly(2))[0]
            elif length == 127:
                length = struct.unpack(">Q", self._read_exactly(8))[0]
            if b1 & 0x80:                              # server frames are unmasked
                mask = self._read_exactly(4)
                body = bytes(c ^ mask[i % 4]
                             for i, c in enumerate(self._read_exactly(length)))
            else:
                body = self._read_exactly(length)

            if op == 0x8:                              # close
                raise WSError("sunucu bağlantıyı kapattı")
            if op == 0x9:                              # ping -> pong
                mask = secrets.token_bytes(4)
                self.sock.sendall(bytes([0x8A, 0x80 | len(body)]) + mask +
                                  bytes(b ^ mask[i % 4] for i, b in enumerate(body)))
                continue
            if op == 0xA:                              # pong
                continue
            if op in (0x1, 0x2):
                opcode, data = op, body
            elif op == 0x0:
                data += body
            if fin and opcode is not None:
                return json.loads(data.decode())

    def close(self):
        try:
            mask = secrets.token_bytes(4)
            self.sock.sendall(bytes([0x88, 0x80]) + mask)
        except Exception:
            pass
        try:
            self.sock.close()
        except Exception:
            pass


def ws_session(host, port, token, messages, timeout=25):
    """Authenticate, send each command, collect its result. Returns (list, err)."""
    ws = None
    try:
        ws = _WS(host, port, timeout=timeout)
        hello = ws.recv()
        if hello.get("type") != "auth_required":
            return None, f"beklenmeyen ilk mesaj: {hello.get('type')}"
        ws.send({"type": "auth", "access_token": token})
        ack = ws.recv()
        if ack.get("type") != "auth_ok":
            return None, "token Home Assistant tarafından reddedildi"

        out = []
        for i, msg in enumerate(messages, start=1):
            ws.send(dict(msg, id=i))
            while True:
                res = ws.recv()
                if res.get("id") == i and res.get("type") == "result":
                    out.append(res)
                    break
        return out, None
    except Exception as e:
        return None, f"{type(e).__name__}: {e}"
    finally:
        if ws:
            ws.close()


def probe(host, port=80):
    """Connect far enough to prove the transport works, without a token."""
    ws = _WS(host, port)
    try:
        return ws.recv()
    finally:
        ws.close()


if __name__ == "__main__":
    import sys
    h = sys.argv[1] if len(sys.argv) > 1 else "192.168.1.10"
    p = int(sys.argv[2]) if len(sys.argv) > 2 else 80
    print(probe(h, p))
