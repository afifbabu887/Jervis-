"""Strict JSON schema for LLM brain output + validator.

Every LLM response MUST validate against Decision. On failure we surface an
error the orchestrator can route to RECOVER (never blindly execute).
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any, Optional
import json

ALLOWED_ACTIONS = {
    "tap", "long_press", "swipe", "type", "scroll",
    "open_app", "open_url", "back", "home", "wait",
    "speak", "ask_human", "screenshot", "done", "abort",
}
RISK_LEVELS = {"safe", "caution", "dangerous", "irreversible"}

@dataclass
class Decision:
    thought: str
    action: str
    target: Optional[str] = None
    coordinates: Optional[tuple[int, int]] = None
    text: Optional[str] = None
    confidence: float = 0.0
    risk_level: str = "safe"
    done: bool = False
    verify_hint: Optional[str] = None
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "thought": self.thought, "action": self.action, "target": self.target,
            "coordinates": list(self.coordinates) if self.coordinates else None,
            "text": self.text, "confidence": self.confidence,
            "risk_level": self.risk_level, "done": self.done,
            "verify_hint": self.verify_hint, "meta": self.meta,
        }

class SchemaError(ValueError):
    pass

def _require(cond: bool, msg: str) -> None:
    if not cond:
        raise SchemaError(msg)

def parse_decision(raw: str | dict) -> Decision:
    """Parse LLM output (string or dict) into a validated Decision."""
    if isinstance(raw, str):
        # Strip code fences if the model ignored instructions
        s = raw.strip()
        if s.startswith("```"):
            s = s.strip("`")
            s = s.split("\n", 1)[1] if "\n" in s else s
            if s.endswith("```"):
                s = s[:-3]
        try:
            data = json.loads(s)
        except json.JSONDecodeError as e:
            raise SchemaError(f"Invalid JSON from brain: {e}") from e
    else:
        data = raw

    _require(isinstance(data, dict), "Decision must be a JSON object")
    for k in ("thought", "action", "confidence"):
        _require(k in data, f"Missing required field: {k}")

    action = str(data["action"]).lower()
    _require(action in ALLOWED_ACTIONS, f"Unknown action: {action}")

    conf = float(data["confidence"])
    _require(0.0 <= conf <= 1.0, f"confidence out of range: {conf}")

    risk = str(data.get("risk_level", "safe")).lower()
    _require(risk in RISK_LEVELS, f"Unknown risk_level: {risk}")

    coords = data.get("coordinates")
    if coords is not None:
        _require(isinstance(coords, (list, tuple)) and len(coords) == 2,
                 "coordinates must be [x, y]")
        coords = (int(coords[0]), int(coords[1]))

    return Decision(
        thought=str(data["thought"]),
        action=action,
        target=data.get("target"),
        coordinates=coords,
        text=data.get("text"),
        confidence=conf,
        risk_level=risk,
        done=bool(data.get("done", False)),
        verify_hint=data.get("verify_hint"),
        meta=data.get("meta", {}) or {},
    )
