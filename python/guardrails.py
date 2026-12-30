"""Policy engine + Emergency Stop / Interrupt controller.

Two responsibilities:
  1. decide if a Decision may be executed autonomously, needs human gate, or
     must be aborted;
  2. watch for out-of-band STOP signals (file flag, signal, IPC).
"""
from __future__ import annotations
import os, signal, threading, time, json
from pathlib import Path
from typing import Optional

from .schema import Decision

# ---- Emergency Stop / Interrupt ------------------------------------------------
class InterruptController:
    """Watches multiple stop channels. Caller polls .should_stop()."""

    def __init__(self, flag_path: str = "~/.jervis_interrupt",
                 local_file: str = "./.jervis_interrupt"):
        self.flag_path = Path(os.path.expanduser(flag_path))
        self.local_file = Path(local_file)
        self._stop = threading.Event()
        self._reason = ""

    def trigger(self, reason: str = "manual") -> None:
        self._reason = reason
        self._stop.set()
        try:
            self.local_file.write_text(json.dumps({"reason": reason, "ts": time.time()}))
        except OSError:
            pass

    def reset(self) -> None:
        self._stop.clear()
        self._reason = ""
        for p in (self.flag_path, self.local_file):
            try:
                p.unlink()
            except FileNotFoundError:
                pass

    def should_stop(self) -> bool:
        if self._stop.is_set():
            return True
        # File-flag channel — any creator can set it out-of-band
        for p in (self.flag_path, self.local_file):
            if p.exists():
                try:
                    data = json.loads(p.read_text() or "{}")
                    self._reason = data.get("reason", "file-flag")
                except Exception:
                    self._reason = "file-flag"
                self._stop.set()
                return True
        return False

    @property
    def reason(self) -> str:
        return self._reason

    def install_signal_handlers(self) -> None:
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, lambda *_: self.trigger(f"signal:{sig}"))

# ---- Policy engine -------------------------------------------------------------
class PolicyEngine:
    """Decides autonomy vs human-gate vs abort for each Decision.

    Rules (extensible):
      - risk_level=irreversible → ALWAYS requires human confirmation
      - risk_level=dangerous    → requires human if confidence < 0.75
      - confidence < 0.35       → abort, force RECOVER
      - action=abort            → honored unconditionally
      - action=ask_human        → surfaced to caller as human_gate
    """

    IRREVERSIBLE_HINTS = (
        "pay", "purchase", "delete", "transfer", "submit", "otp",
        "verify code", "confirm order", "unsubscribe", "wipe", "format",
    )

    def __init__(self, dry_run: bool = True, allow_irreversible: bool = False):
        self.dry_run = dry_run
        self.allow_irreversible = allow_irreversible

    def classify(self, d: Decision) -> str:
        """Return one of: 'allow', 'gate', 'abort'."""
        if d.action == "abort":
            return "allow"  # abort is always allowed

        # Escalate risk if free text contains irreversible hint and we're not told
        haystack = " ".join(filter(None, [d.thought, d.text, d.target or ""])).lower()
        hinted = any(h in haystack for h in self.IRREVERSIBLE_HINTS)
        if hinted and d.risk_level == "safe":
            d.risk_level = "irreversible"

        if d.risk_level == "irreversible" and not self.allow_irreversible:
            return "gate"
        if d.risk_level == "dangerous" and d.confidence < 0.75:
            return "gate"
        if d.confidence < 0.35:
            return "abort"
        if d.action == "ask_human":
            return "gate"
        return "allow"
