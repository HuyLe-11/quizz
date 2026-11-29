"""Bounded process-local cache for immutable, owner-scoped source PDFs."""

from collections import OrderedDict
import hashlib
import re
from threading import RLock
import time


class SourcePDFCache:

    def __init__(
        self,
        *,
        max_bytes=48 * 1024 * 1024,
        max_entry=8 * 1024 * 1024,
        ttl=600,
        clock=time.monotonic,
    ):
        self.max_bytes = max_bytes
        self.max_entry = max_entry
        self.ttl = ttl
        self.clock = clock

        self.entries = OrderedDict()
        self.size = 0
        self.lock = RLock()

    @staticmethod
    def key(project, owner, path, digest):

        if not all(
            isinstance(x, str) and x
            for x in (project, owner, path, digest)
        ):
            return None

        if not path.startswith(f"{owner}/pdfs/"):
            return None

        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            return None

        return project, owner, path, digest

    def _remove(self, key):

        entry = self.entries.pop(key, None)

        if entry is not None:
            self.size -= len(entry[1])

    def _expire(self, now):

        for key, (expires, _) in list(
            self.entries.items()
        ):
            if expires <= now:
                self._remove(key)

    def get(self, key):

        if key is None:
            return None

        with self.lock:
            self._expire(self.clock())

            entry = self.entries.get(key)

            if entry is None:
                return None

            self.entries.move_to_end(key)

            return entry[1]

    def put(self, key, data):

        if (
            key is None
            or not isinstance(data, bytes)
            or not data.startswith(b"%PDF-")
            or len(data) > min(
                self.max_bytes,
                self.max_entry,
            )
            or hashlib.sha256(data).hexdigest() != key[3]
        ):
            return False

        with self.lock:
            now = self.clock()

            self._expire(now)
            self._remove(key)

            while (
                self.entries
                and self.size + len(data) > self.max_bytes
            ):
                self._remove(next(iter(self.entries)))

            self.entries[key] = (
                now + self.ttl,
                data,
            )

            self.size += len(data)

        return True


SOURCE_PDF_CACHE = SourcePDFCache()
