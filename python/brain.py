"""Multimodal LLM client returning a validated Decision.

Provides a single method: decide(goal, observation) -> Decision.
Uses KeyPool for rotation and Telemetry for logging.
"""
from __future__ import annotations
import json, os, time, urllib.request, urllib.error
from typing import Optional

from .schema import Decision, parse_decision, SchemaError
from .key_pool import KeyPool
from .telemetry import Telemetry

SYSTEM_PROMPT = """You are Jervis, an autonomous Android UI agent.
Return ONLY a single JSON object with this exact schema:
{
  "thought":   string,            // short reasoning
  "action":    string,            // one of: tap,long_press,swipe,type,scroll,open_app,open_url,back,home,wait,speak,ask_human,screenshot,done,abort
  "target":    string | null,     // e.g. "Login button", "Search field"
  "coordinates":[int,int] | null, // screen pixel coords if action= tap/swipe/scroll
  "text":      string | null,     // text to type/speak
  "confidence":number,            // 0..1
  "risk_level":"safe|caution|dangerous|irreversible",
  "done":      boolean,
  "verify_hint": string | null
}
Rules:
- Never invent UI. Base everything on the observation node list.
- Mark "irreversible" for any payment, OTP submission, account deletion, or external transfer.
- If uncertain, use ask_human.
"""
class Brain:
    def __init__(self, pool: KeyPool, telemetry: Telemetry,
                 provider: str = "openai", model: str = "gpt-4o-mini",
                 timeout_s: float = 30.0, max_retries: int = 2,
                 session_id: Optional[str] = None):
        self.pool = pool
        self.telemetry = telemetry
        self.provider = provider
        self.model = model
        self.timeout_s = timeout_s
        self.max_retries = max_retries
        self.session_id = session_id

    def decide(self, goal: str, observation: dict) -> Decision:
        user_msg = (
            f"GOAL: {goal}\n"
            f"OBSERVATION_JSON:\n{json.dumps(observation)[:8000]}\n"
            "Respond with a single JSON object only."
        )
        last_err: Optional[str] = None
        for _ in range(self.max_retries + 1):
            key = self.pool.next_key()
            if key is None:
                raise RuntimeError("No API key available (all cooling down)")
            t0 = time.time()
            try:
                raw = self._call_provider(key.provider, key.value, user_msg)
                latency = (time.time() - t0) * 1000
                self.pool.report_success(key)
                self.telemetry.log_api(self.session_id, key.provider, key.key_id, latency, True)
                try:
                    return parse_decision(raw)
                except SchemaError as se:
                    last_err = f"schema: {se}"
                    continue
            except Exception as e:
                latency = (time.time() - t0) * 1000
                self.pool.report_failure(key, str(e))
                self.telemetry.log_api(self.session_id, key.provider, key.key_id, latency, False, str(e))
                last_err = str(e)
        # Fallback: safe abort
        return Decision(thought=f"brain failed: {last_err}",
                        action="abort", confidence=0.0, risk_level="safe", done=True)

    def _call_provider(self, provider: str, api_key: str, user_msg: str) -> str:
        provider = provider.lower()
        if provider == "openai":
            return self._openai(api_key, user_msg)
        if provider == "anthropic":
            return self._anthropic(api_key, user_msg)
        if provider == "gemini":
            return self._gemini(api_key, user_msg)
        raise ValueError(f"Unknown provider: {provider}")

    def _post(self, url: str, headers: dict, body: dict) -> dict:
        req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                     headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=self.timeout_s) as r:
            return json.loads(r.read().decode())

    def _openai(self, key: str, user_msg: str) -> str:
        data = self._post(
            "https://api.openai.com/v1/chat/completions",
            {"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            {"model": self.model, "temperature": 0.1,
             "messages": [{"role": "system", "content": SYSTEM_PROMPT},
                          {"role": "user", "content": user_msg}],
             "response_format": {"type": "json_object"}},
        )
        return data["choices"][0]["message"]["content"]

    def _anthropic(self, key: str, user_msg: str) -> str:
        data = self._post(
            "https://api.anthropic.com/v1/messages",
            {"x-api-key": key, "anthropic-version": "2023-06-01",
             "Content-Type": "application/json"},
            {"model": self.model if "claude" in self.model else "claude-3-5-sonnet-latest",
             "max_tokens": 1024, "system": SYSTEM_PROMPT,
             "messages": [{"role": "user", "content": user_msg}]},
        )
        return data["content"][0]["text"]

    def _gemini(self, key: str, user_msg: str) -> str:
        url = (f"https://generativelanguage.googleapis.com/v1beta/models/"
               f"{self.model or 'gemini-1.5-flash'}:generateContent?key={key}")
        data = self._post(
            url, {"Content-Type": "application/json"},
            {"systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
             "contents": [{"parts": [{"text": user_msg}]}],
             "generationConfig": {"responseMimeType": "application/json",
                                  "temperature": 0.1}},
        )
        return data["candidates"][0]["content"]["parts"][0]["text"]
