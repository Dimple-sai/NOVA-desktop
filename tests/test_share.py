import queue
import socket
import threading
import time
import unittest
from nova_share import encode_invite, decode_invite, FrameReader, serve_or_join


class ShareTests(unittest.TestCase):
    def test_invitation_and_frames(self):
        invite = encode_invite("127.0.0.1", 1234, "ab" * 32, "cd" * 32)
        self.assertEqual(decode_invite(invite)[1], 1234)
        with self.assertRaises(ValueError):
            decode_invite("invalid")
        reader = FrameReader()
        self.assertEqual(reader.feed(b'{"type":'), [])
        self.assertEqual(reader.feed(b'"message"}\n'), [{"type": "message"}])
        with self.assertRaises(ValueError):
            reader.feed(b"x" * 65536)

    def test_authenticated_loopback_exchange(self):
        events = queue.Queue()
        host_stop, join_stop = threading.Event(), threading.Event()
        host_out, join_out = queue.Queue(), queue.Queue()
        def notify(kind, value):
            events.put((kind, value))
        host = threading.Thread(target=serve_or_join, args=("host", "127.0.0.1", host_out, host_stop, notify))
        host.start()
        join = None
        try:
            kind, invite = events.get(timeout=8)
            self.assertEqual(kind, "invite")
            join = threading.Thread(target=serve_or_join, args=("join", invite, join_out, join_stop, notify))
            join.start()
            deadline = time.monotonic() + 8
            connected = 0
            while connected < 2 and time.monotonic() < deadline:
                kind, value = events.get(timeout=8)
                if kind == "status" and value == "Connected":
                    connected += 1
            self.assertEqual(connected, 2)
            host_out.put("hello")
            while True:
                kind, value = events.get(timeout=5)
                if kind == "message":
                    self.assertEqual(value, "hello")
                    break
        finally:
            host_stop.set()
            join_stop.set()
            host.join(8)
            if join:
                join.join(8)
