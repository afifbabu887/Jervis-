"""Multi-provider API key pool with round-robin + health + cooldown.

Keys are NEVER hardcoded: sourced from env or a JSON secrets file.
On 429 / timeout / auth-error a key is placed in cooldown and skipped.
"""
from __future__ import annotations
import json, os, threading, time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

@dataclass
class ProviderKey:
    provider: str
    key_id: str
    value: str
    failures: int = 0
    cooldown_until: float = 0.0
    last_used: float = 0.0

class KeyPool:
    def __init__(self, sources: Optional[list[dict]] = None):
        self._lock = threading.Lock()
        self._keys: list[ProviderKey] = []
        self._cursor = 0
        if sources:
            for src in sources:
                self._keys.append(ProviderKey(
                    provider=src["provider"], key_id=src["key_id"], value=src["value"],
                ))

    # ---- loading ----
    @classmethod
    def from_env(cls, providers: tuple[str, ...] = ("OPENAI", "ANTHROPIC", "GEMINI")) -> "KeyPool":
        sources = []
        for p in providers:
            # e.g. OPENAI_API_KEY_1, OPENAI_API_KEY_2, ...
            for i in range(1, 32):
                v = os.environ.get(f"{p}_API_KEY_{i}")
                if v:
                    sources.append({"provider": p, "key_id": f"{p}-{i}", "value": v})
            single = os.environ.get(f"{p}_API_KEY")
            if single:
                sources.append({"provider": p, "key_id": f"{p}-0", "value": single})
        return cls(sources)

    @classmethod
    def from_file(cls, path: str) -> "KeyPool":
        p = Path(os.path.expanduser(path))
        if not p.exists():
            return cls([])
        data = json.loads(p.read_text())
        return cls(data if isinstance(data, list) else data.get("keys", []))

    # ---- acquisition ----
    def next_key(self) -> Optional[ProviderKey]:
        with self._lock:
            if not self._keys:
                return None
            now = time.time()
            n = len(self._keys)
            for _ in range(n):
                k = self._keys[self._cursor]
                self._cursor = (self._cursor + 1) % n
                if k.cooldown_until <= now:
                    k.last_used = now
                    return k
            return None  # everything in cooldown

    # ---- feedback ----
    def report_success(self, k: ProviderKey) -> None:
        with self._lock:
            k.failures = 0
            k.cooldown_until = 0.0

    def report_failure(self, k: ProviderKey, error: str = "") -> None:
        with self._lock:
            k.failures += 1
            # Exponential backoff: 30s, 120s, 300s, 600s …
            backoff = min(600, 30 * (4 ** (k.failures - 1)))
            k.cooldown_until = time.time() + backoff

    def snapshot(self) -> list[dict]:
        with self._lock:
            now = time.time()
            return [{
                "provider": k.provider, "key_id": k.key_id,
                "failures": k.failures,
                "cooling": k.cooldown_until > now,
                "cooldown_in": max(0.0, round(k.cooldown_until - now, 1)),
            } for k in self._keys]
