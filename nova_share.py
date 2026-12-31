"""Authenticated, certificate-pinned LAN collaboration transport."""
import base64
import datetime
import hashlib
import hmac
import ipaddress
import json
import os
import queue
import secrets
import socket
import ssl
import tempfile
import threading
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

MAX_FRAME = 65536


def encode_invite(host, port, fingerprint, token):
    data = json.dumps([host, port, fingerprint, token], separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def decode_invite(value):
    try:
        raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
        host, port, fingerprint, token = json.loads(raw)
        ip = ipaddress.ip_address(host)
        if not (ip.is_private or ip.is_loopback) or ip.version != 4:
            raise ValueError()
        if not isinstance(port, int) or not 1 <= port <= 65535:
            raise ValueError()
        if len(fingerprint) != 64 or len(token) != 64:
            raise ValueError()
        bytes.fromhex(fingerprint)
        bytes.fromhex(token)
        return host, port, fingerprint, token
    except (ValueError, TypeError, UnicodeError) as exc:
        raise ValueError("Invalid LAN invitation") from exc


def send_frame(sock, item):
    data = json.dumps(item, ensure_ascii=False).encode("utf-8") + b"\n"
    if len(data) > MAX_FRAME:
        raise ValueError("Message is too long")
    sock.sendall(data)


def receive_handshake(sock):
    data = bytearray()
    while len(data) < MAX_FRAME:
        part = sock.recv(1)
        if not part:
            raise ValueError("Connection closed during handshake")
        if part == b"\n":
            item = json.loads(data)
            if not isinstance(item, dict):
                raise ValueError("Invalid handshake")
            return item
        data.extend(part)
    raise ValueError("Handshake is too long")


class FrameReader:
    def __init__(self):
        self.buffer = bytearray()

    def feed(self, data):
        self.buffer.extend(data)
        frames = []
        while b"\n" in self.buffer:
            line, _, rest = self.buffer.partition(b"\n")
            self.buffer = bytearray(rest)
            if len(line) + 1 > MAX_FRAME:
                raise ValueError("Message is too long")
            item = json.loads(line)
            if not isinstance(item, dict):
                raise ValueError("Invalid message")
            frames.append(item)
        if len(self.buffer) >= MAX_FRAME:
            raise ValueError("Message is too long")
        return frames


def make_certificate(directory):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "NOVA LAN session")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(minutes=5))
            .not_valid_after(now + datetime.timedelta(days=1)).sign(key, hashes.SHA256()))
    cert_path = Path(directory) / "cert.pem"
    key_path = Path(directory) / "key.pem"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM,
                                           serialization.PrivateFormat.PKCS8,
                                           serialization.NoEncryption()))
    return cert_path, key_path, cert.fingerprint(hashes.SHA256()).hex()


def serve_or_join(mode, address, outgoing, stop, notify):
    """Run in a worker thread. Notify contains status, invite and message events."""
    try:
        if mode == "host":
            ip = ipaddress.ip_address(address)
            if ip.version != 4 or not (ip.is_private or ip.is_loopback):
                raise ValueError("Choose a private IPv4 address")
            with tempfile.TemporaryDirectory(prefix="nova-share-") as directory:
                cert, key, fingerprint = make_certificate(directory)
                context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                context.minimum_version = ssl.TLSVersion.TLSv1_2
                context.load_cert_chain(cert, key)
                token = secrets.token_hex(32)
                with socket.socket() as listener:
                    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    listener.bind((address, 0))
                    listener.listen(1)
                    listener.settimeout(0.3)
                    notify("invite", encode_invite(address, listener.getsockname()[1], fingerprint, token))
                    notify("status", "Waiting for a friend on the local network")
                    conn = None
                    while not stop.is_set():
                        try:
                            raw, _ = listener.accept()
                        except socket.timeout:
                            continue
                        try:
                            raw.settimeout(3)
                            conn = context.wrap_socket(raw, server_side=True)
                            auth = receive_handshake(conn)
                            if not hmac.compare_digest(str(auth.get("token", "")), token):
                                conn.close()
                                conn = None
                                continue
                            send_frame(conn, {"type": "ready"})
                            break
                        except (OSError, ValueError):
                            raw.close()
                            if conn:
                                conn.close()
                            conn = None
                    if conn is None:
                        return
                    with conn:
                        exchange(conn, outgoing, stop, notify)
        else:
            host, port, fingerprint, token = decode_invite(address)
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            with socket.create_connection((host, port), timeout=5) as raw:
                with context.wrap_socket(raw, server_hostname=None) as conn:
                    actual = hashlib.sha256(conn.getpeercert(binary_form=True)).hexdigest()
                    if not hmac.compare_digest(actual, fingerprint):
                        raise ValueError("Invitation certificate does not match")
                    send_frame(conn, {"token": token})
                    if receive_handshake(conn).get("type") != "ready":
                        raise ValueError("Invitation was rejected")
                    exchange(conn, outgoing, stop, notify)
    except (OSError, ValueError, ssl.SSLError) as exc:
        notify("error", str(exc))
    finally:
        notify("closed", "")


def exchange(conn, outgoing, stop, notify):
    conn.settimeout(0.2)
    reader = FrameReader()
    notify("status", "Connected")
    while not stop.is_set():
        while True:
            try:
                message = outgoing.get_nowait()
            except queue.Empty:
                break
            if isinstance(message, dict):
                if message.get("type") not in {"screen", "input", "audio"}:
                    continue
                send_frame(conn, message)
            else:
                send_frame(conn, {"type": "message", "text": message})
        try:
            data = conn.recv(4096)
        except socket.timeout:
            continue
        if not data:
            return
        for item in reader.feed(data):
            if item.get("type") == "message" and isinstance(item.get("text"), str):
                notify("message", item["text"][:16000])
            elif item.get("type") in {"screen", "input", "audio"}:
                notify(item["type"], json.dumps(item))
