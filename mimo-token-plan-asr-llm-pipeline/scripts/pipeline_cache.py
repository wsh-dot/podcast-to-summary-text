"""Local, content-addressed checkpoints for completed pipeline work."""

import hashlib
import json
import os
import tempfile
import threading
import time
from collections import Counter
from pathlib import Path


def digest(value):
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def atomic_text(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         suffix=".tmp", delete=False)
    staged = Path(stream.name)
    try:
        with stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        # A Windows file indexer or a different reader can briefly hold the destination.
        for attempt in range(5):
            try:
                os.replace(staged, path)
                break
            except PermissionError:
                if os.name != "nt" or attempt == 4:
                    raise
                time.sleep(0.025 * 2**attempt)
    finally:
        staged.unlink(missing_ok=True)


def model_identity(provider):
    """Only the digest is stored. Rotating credentials does not invalidate work."""
    keys = ("name", "provider_name", "model", "base_url")
    settings = [getattr(provider, k, None) for k in keys]
    return digest([type(provider).__name__, [v if isinstance(v, str) else None for v in settings]])


class PipelineCache:
    def __init__(self, root=None):
        self.root = Path(root) if root else None
        self.hits = Counter()
        self.writes = Counter()
        self._lock = threading.Lock()

    def slot(self, stage, inputs, provider=None):
        # Bump the schema when the acceptance contract or algorithm changes.
        key = digest([1, stage, model_identity(provider), inputs]) if self.root else None
        return _Slot(self, stage, key)

    def stats(self):
        with self._lock:
            return {"reused": dict(self.hits), "saved": dict(self.writes)}


class _Slot:
    def __init__(self, cache, stage, key):
        self.cache, self.stage, self.key = cache, stage, key
        self.path = cache.root / stage / (key + ".json") if key else None

    def load(self, valid):
        if not self.path:
            return None
        with self.cache._lock:
            return self._load_locked(valid)

    def _load_locked(self, valid):
        try:
            record = json.loads(self.path.read_text(encoding="utf-8"))
            value = record["value"]
            if (record["key"] != self.key or record["checksum"] != digest([self.key, value])
                    or not valid(value)):
                raise ValueError("checkpoint validation failed")
        except FileNotFoundError:
            return None
        except (UnicodeError, ValueError, TypeError, KeyError, IndexError, AttributeError):
            backup = self.path.with_suffix(f".{time.time_ns()}.bak")
            self.path.rename(backup)
            print(f"断点校验失败，已保留 {backup.name}，重算 {self.stage}。")
            return None
        self.cache.hits[self.stage] += 1
        return value

    def save(self, value):
        if self.path:
            data = {"key": self.key, "checksum": digest([self.key, value]), "value": value}
            with self.cache._lock:
                atomic_text(self.path, json.dumps(data, ensure_ascii=False))
                self.cache.writes[self.stage] += 1
        return value


DISABLED = PipelineCache()
