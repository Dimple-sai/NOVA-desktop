"""Encrypted, streaming session audio archives (16 kHz mono PCM)."""
import struct
from pathlib import Path
from nova_privacy import encrypt_bytes, decrypt_bytes

MAGIC = b"NOVA-AUDIO-1\n"
RATE = 16000
CHUNK_BYTES = RATE * 2 * 5


class AudioArchiveWriter:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.file = path.open("xb")
        self.file.write(MAGIC)
        self.pending = bytearray()

    def write(self, samples):
        import numpy as np
        self.pending.extend((np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes())
        while len(self.pending) >= CHUNK_BYTES:
            self._write_chunk(bytes(self.pending[:CHUNK_BYTES]))
            del self.pending[:CHUNK_BYTES]

    def _write_chunk(self, pcm):
        protected = encrypt_bytes(pcm)
        self.file.write(struct.pack("<I", len(protected)))
        self.file.write(protected)
        self.file.flush()

    def close(self):
        if self.file.closed:
            return
        try:
            if self.pending:
                self._write_chunk(bytes(self.pending))
                self.pending.clear()
        finally:
            self.file.close()


def read_audio_chunks(path: Path):
    with path.open("rb") as source:
        if source.read(len(MAGIC)) != MAGIC:
            raise ValueError("Not a NOVA audio archive")
        while True:
            length = source.read(4)
            if not length:
                break
            if len(length) != 4:
                raise ValueError("Truncated audio archive")
            size = struct.unpack("<I", length)[0]
            if not 0 < size <= 1024 * 1024:
                raise ValueError("Invalid audio chunk size")
            data = source.read(size)
            if len(data) != size:
                raise ValueError("Truncated audio chunk")
            yield decrypt_bytes(data)
