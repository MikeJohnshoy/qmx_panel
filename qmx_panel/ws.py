"""A small WebSocket server (RFC 6455) for the TCI interface: text and binary
frames in and out, ping/pong and close handled. Standard library only."""
import base64
import hashlib
import socket
import struct
import threading

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_HEADER = 8192
MAX_PAYLOAD = 1 << 20


def accept_key(key):
    return base64.b64encode(hashlib.sha1((key + GUID).encode("ascii")).digest()).decode("ascii")


def frame(opcode, payload=b""):
    """One unmasked server frame."""
    n = len(payload)
    if n < 126:
        head = struct.pack("!BB", 0x80 | opcode, n)
    elif n < 65536:
        head = struct.pack("!BBH", 0x80 | opcode, 126, n)
    else:
        head = struct.pack("!BBQ", 0x80 | opcode, 127, n)
    return head + payload


class Closed(Exception):
    pass


def _read_exact(sock, n, idle_ok=False):
    """n bytes. A timeout before the first byte raises socket.timeout only when
    idle_ok; in the middle of a frame the read simply goes on."""
    buf = b""
    while len(buf) < n:
        try:
            chunk = sock.recv(n - len(buf))
        except socket.timeout:
            if idle_ok and not buf:
                raise
            continue
        if not chunk:
            raise Closed()
        buf += chunk
    return buf


class Connection:
    """One connected client, after the handshake."""

    def __init__(self, sock, peer):
        self.sock, self.peer = sock, peer
        self._send_lock = threading.Lock()
        self.alive = True

    def send_text(self, text):
        self._send(frame(0x1, text.encode("utf-8")))

    def send_binary(self, data):
        self._send(frame(0x2, bytes(data)))

    def _send(self, data):
        with self._send_lock:
            if not self.alive:
                raise Closed()
            try:
                self.sock.sendall(data)
            except OSError:
                self.alive = False
                raise Closed()

    def close(self):
        if self.alive:
            try:
                self._send(frame(0x8, struct.pack("!H", 1000)))
            except Closed:
                pass
        self.alive = False
        try:
            self.sock.close()
        except OSError:
            pass

    def read_message(self):
        """The next message: a str for text, bytes for binary, or None after a
        timeout with nothing to read. Raises Closed when the client goes away."""
        data = b""
        kind = None
        while True:
            try:
                b0, b1 = _read_exact(self.sock, 2, idle_ok=kind is None)
            except socket.timeout:
                return None
            fin, op = b0 & 0x80, b0 & 0x0F
            if not b1 & 0x80:
                raise Closed()                       # clients must mask
            n = b1 & 0x7F
            if n == 126:
                n = struct.unpack("!H", _read_exact(self.sock, 2))[0]
            elif n == 127:
                n = struct.unpack("!Q", _read_exact(self.sock, 8))[0]
            if n > MAX_PAYLOAD:
                raise Closed()
            mask = _read_exact(self.sock, 4)
            payload = bytearray(_read_exact(self.sock, n))
            for i in range(len(payload)):
                payload[i] ^= mask[i & 3]
            if op == 0x8:
                raise Closed()
            if op == 0x9:
                self._send(frame(0xA, bytes(payload)))
                continue
            if op == 0xA:
                continue
            if op in (0x1, 0x2):
                kind, data = op, bytes(payload)
            elif op == 0x0 and kind is not None:
                data += bytes(payload)
            else:
                continue
            if fin:
                return data.decode("utf-8", "replace") if kind == 0x1 else data


def handshake(sock):
    """Read the HTTP upgrade request and answer it. Returns True on success."""
    buf = b""
    while b"\r\n\r\n" not in buf:
        chunk = sock.recv(1024)
        if not chunk:
            return False
        buf += chunk
        if len(buf) > MAX_HEADER:
            return False
    lines = buf.split(b"\r\n\r\n", 1)[0].decode("latin-1").split("\r\n")
    headers = {}
    for line in lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    key = headers.get("sec-websocket-key")
    if not lines[0].startswith("GET ") or "websocket" not in headers.get("upgrade", "").lower() or not key:
        sock.sendall(b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
        return False
    sock.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                  "Connection: Upgrade\r\nSec-WebSocket-Accept: " + accept_key(key) + "\r\n\r\n").encode("ascii"))
    return True


class Server:
    """Accepts clients and gives each its own thread. on_open(conn) runs first,
    on_message(conn, text) for each text message, on_binary(conn, data) for each
    binary one, on_close(conn) at the end."""

    def __init__(self, bind, port, on_open, on_message, on_close, max_clients=4, on_binary=None):
        self.sock = socket.create_server((bind, port))
        self.sock.settimeout(0.5)
        self.address = self.sock.getsockname()
        self.on_open, self.on_message, self.on_close = on_open, on_message, on_close
        self.on_binary = on_binary
        self.max_clients = max_clients
        self.clients = []
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._accept, daemon=True)
        self._thread.start()

    def connections(self):
        with self._lock:
            return list(self.clients)

    def _accept(self):
        while not self._stop.is_set():
            try:
                sock, addr = self.sock.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            threading.Thread(target=self._serve, args=(sock, addr), daemon=True).start()

    def _serve(self, sock, addr):
        conn = None
        try:
            sock.settimeout(5)
            if not handshake(sock):
                sock.close()
                return
            with self._lock:
                if len(self.clients) >= self.max_clients:
                    sock.close()
                    return
                conn = Connection(sock, f"{addr[0]}:{addr[1]}")
                self.clients.append(conn)
            sock.settimeout(0.5)
            self.on_open(conn)
            while conn.alive and not self._stop.is_set():
                message = conn.read_message()
                if isinstance(message, bytes):
                    if self.on_binary:
                        self.on_binary(conn, message)
                elif message is not None:
                    self.on_message(conn, message)
        except (Closed, OSError):
            pass
        finally:
            if conn:
                with self._lock:
                    if conn in self.clients:
                        self.clients.remove(conn)
                conn.close()
                self.on_close(conn)
            else:
                try:
                    sock.close()
                except OSError:
                    pass

    def broadcast(self, text):
        for c in self.connections():
            try:
                c.send_text(text)
            except Closed:
                pass

    def stop(self):
        self._stop.set()
        try:
            self.sock.close()
        except OSError:
            pass
        for c in self.connections():
            c.close()
