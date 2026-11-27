"""Relay proxy nội bộ có xác thực (dùng cho Chrome).

Chrome không nhận `user:pass` trong `--proxy-server`, và từ Chrome 137 trở đi
cờ `--load-extension` cũng bị chặn trên bản stable nên extension cấp credential
không còn dùng được. Cách bền nhất: mở một relay HTTP nội bộ lắng nghe
127.0.0.1, chuyển tiếp sang proxy thật và tự thêm header `Proxy-Authorization`.

Chrome chỉ cần trỏ vào `http://127.0.0.1:<port>` (không cần mật khẩu).
"""
from __future__ import annotations

import base64
import socket
import socketserver
import threading
from typing import Any

CHUNK = 65536
CONNECT_TIMEOUT = 20


def _basic(user: str, pwd: str) -> str:
    raw = f"{user}:{pwd}".encode("utf-8")
    return "Basic " + base64.b64encode(raw).decode("ascii")


class _Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, addr, handler, upstream: dict[str, Any]) -> None:
        self.upstream = upstream
        super().__init__(addr, handler)


class _Handler(socketserver.BaseRequestHandler):
    def handle(self) -> None:  # noqa: C901 - luồng socket tuyến tính
        up = self.server.upstream  # type: ignore[attr-defined]
        client: socket.socket = self.request
        client.settimeout(90)
        try:
            raw = self._read_head(client)
        except OSError:
            return
        if not raw:
            return

        head, _, rest = raw.partition(b"\r\n\r\n")
        lines = head.split(b"\r\n")
        try:
            method, target, _version = lines[0].decode("latin1").split(" ", 2)
        except ValueError:
            self._fail(client, 400)
            return

        auth = _basic(str(up.get("username") or ""), str(up.get("password") or ""))
        try:
            upstream = socket.create_connection((up["host"], int(up["port"])), timeout=CONNECT_TIMEOUT)
        except OSError:
            self._fail(client, 502)
            return
        upstream.settimeout(90)

        if method.upper() == "CONNECT":
            req = (
                f"CONNECT {target} HTTP/1.1\r\n"
                f"Host: {target}\r\n"
                f"Proxy-Authorization: {auth}\r\n"
                "\r\n"
            )
            upstream.sendall(req.encode("latin1"))
            reply = self._read_head(upstream)
            status = reply.split(b"\r\n", 1)[0] if reply else b""
            if b" 200" not in status:
                self._fail(client, 502)
                upstream.close()
                return
            client.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            leftover = reply.partition(b"\r\n\r\n")[2]
            if leftover:
                client.sendall(leftover)
            self._pipe(client, upstream)
            return

        # HTTP thường: Chrome gửi absolute-URI, chỉ cần thêm header xác thực
        headers = [lines[0].decode("latin1")]
        for line in lines[1:]:
            text = line.decode("latin1")
            if text.lower().startswith("proxy-authorization:"):
                continue
            if text.lower().startswith("proxy-connection:"):
                continue
            headers.append(text)
        headers.append(f"Proxy-Authorization: {auth}")
        headers.append("Proxy-Connection: keep-alive")
        payload = "\r\n".join(headers).encode("latin1") + b"\r\n\r\n" + rest
        try:
            upstream.sendall(payload)
        except OSError:
            self._fail(client, 502)
            upstream.close()
            return
        self._pipe(client, upstream)

    @staticmethod
    def _read_head(sock: socket.socket, limit: int = 65536) -> bytes:
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = sock.recv(CHUNK)
            if not chunk:
                break
            buf += chunk
            if len(buf) > limit:
                break
        return buf

    @staticmethod
    def _fail(client: socket.socket, code: int) -> None:
        try:
            client.sendall(f"HTTP/1.1 {code} Bad Gateway\r\nContent-Length: 0\r\n\r\n".encode("latin1"))
        except OSError:
            pass

    def _pipe(self, a: socket.socket, b: socket.socket) -> None:
        """Bơm dữ liệu hai chiều tới khi một bên đóng."""
        done = threading.Event()

        def pump(src: socket.socket, dst: socket.socket) -> None:
            try:
                while not done.is_set():
                    data = src.recv(CHUNK)
                    if not data:
                        break
                    dst.sendall(data)
            except OSError:
                pass
            finally:
                done.set()
                for s in (src, dst):
                    try:
                        s.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass

        t1 = threading.Thread(target=pump, args=(a, b), daemon=True)
        t2 = threading.Thread(target=pump, args=(b, a), daemon=True)
        t1.start()
        t2.start()
        t1.join()
        t2.join()
        try:
            b.close()
        except OSError:
            pass


class ProxyRelay:
    """Relay 127.0.0.1 → proxy thật, tự thêm `Proxy-Authorization`."""

    def __init__(self, proxy: dict[str, Any]) -> None:
        self.proxy = proxy
        self._server: _Server | None = None
        self._thread: threading.Thread | None = None
        self.port = 0

    def start(self) -> int:
        if self._server:
            return self.port
        self._server = _Server(("127.0.0.1", 0), _Handler, self.proxy)
        self.port = int(self._server.server_address[1])
        self._thread = threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True)
        self._thread.start()
        return self.port

    def url(self) -> str:
        return f"http://127.0.0.1:{self.port or 0}"

    def stop(self) -> None:
        server, thread = self._server, self._thread
        self._server, self._thread = None, None
        if server:
            try:
                server.shutdown()
                server.server_close()
            except Exception:  # noqa: BLE001
                pass
        if thread:
            thread.join(timeout=3)
