"""Jervis orchestration state machine.

States: OBSERVE -> PLAN -> GUARD -> ACT -> VERIFY -> RECOVER
Dry-run simulator exercises the full loop with a fake screen and canned brain
so Codemagic CI / offline tests can prove the state machine.
"""
from __future__ import annotations
import argparse, json, os, sys, time, uuid
from dataclasses import dataclass
from typing import Optional

from . import guardrails
from .guardrails import InterruptController, PolicyEngine
from .ipc_client import IpcClient
from .key_pool import KeyPool
from .telemetry import Telemetry
from .schema import Decision

@dataclass
class Config:
    dry_run: bool = True
    allow_irreversible: bool = False
    max_steps: int = 40
    max_recover: int = 3
    backoff_s: float = 1.5

# ---------- Observation & Action backends ----------
class DryRunBackend:
    """Simulates a growing screen so the loop terminates with success."""
    def __init__(self):
        self.n = 0
    def observe(self) -> dict:
        self.n += 1
        return {"screen": "dry-run", "step": self.n,
                "nodes": [{"text": "Fake Button", "bounds": [100, 200, 300, 260]}],
                "package": "com.jervis.dryrun"}
    def act(self, d: Decision) -> dict:
        return {"ok": True, "simulated": d.action, "target": d.target}

class LiveBackend:
    def __init__(self, ipc: IpcClient): self.ipc = ipc
    def observe(self) -> dict:
        tree = self.ipc.dump_tree()
        return {"screen": "live", "nodes": tree.get("nodes", [])}
    def act(self, d: Decision) -> dict:
        if d.action in ("tap", "long_press") and d.coordinates:
            return self.ipc.tap(*d.coordinates)
        if d.action == "swipe" and d.coordinates:
            x, y = d.coordinates
            return self.ipc.swipe(x, y, x, y - 400)
        if d.action == "back":  return self.ipc.back()
        if d.action == "home":  return self.ipc.home()
        if d.action in ("wait", "speak", "ask_human", "done", "abort"):
            return {"ok": True, "no-op": d.action}
        return {"ok": False, "error": f"unhandled action: {d.action}"}

# ---------- Dry-run brain (canned decisions) ----------
class DryRunBrain:
    def decide(self, goal: str, observation: dict) -> Decision:
        step = observation.get("step", 0)
        if step >= 3:
            return Decision(thought="Goal complete in simulation.", action="done",
                            confidence=0.95, risk_level="safe", done=True)
        return Decision(thought=f"Simulated step {step}: tapping fake button.",
                        action="tap", target="Fake Button",
                        coordinates=(200, 230), confidence=0.9, risk_level="safe")

# ---------- Runner ----------
class Runner:
    def __init__(self, cfg: Config, brain, backend, interrupt: InterruptController,
                 policy: PolicyEngine, telemetry: Telemetry, session_id: str):
        self.cfg, self.brain, self.backend = cfg, brain, backend
        self.interrupt, self.policy, self.telemetry = interrupt, policy, telemetry
        self.session_id = session_id

    def run(self, goal: str) -> dict:
        state = "OBSERVE"
        step = 0
        recover_count = 0
        obs: dict = {}
        decision: Optional[Decision] = None
        last_result: dict = {}
        final = {"status": "unknown", "steps": 0}

        self.telemetry.start_session(self.session_id, goal, dry_run=self.cfg.dry_run)

        while step < self.cfg.max_steps:
            if self.interrupt.should_stop():
                final = {"status": "interrupted", "reason": self.interrupt.reason, "steps": step}
                break

            self.telemetry.log_step(self.session_id, step, state,
                                    action=decision.action if decision else None,
                                    thought=decision.thought if decision else None,
                                    confidence=decision.confidence if decision else None,
                                    risk_level=decision.risk_level if decision else None)

            if state == "OBSERVE":
                obs = self.backend.observe()
                state = "PLAN"

            elif state == "PLAN":
                decision = self.brain.decide(goal, obs)
                state = "GUARD"

            elif state == "GUARD":
                verdict = self.policy.classify(decision)
                if verdict == "abort":
                    final = {"status": "aborted_by_policy", "decision": decision.to_dict(), "steps": step}
                    break
                if verdict == "gate":
                    # In this autonomous build, gating pauses and requires
                    # allow_irreversible OR external confirmation. Here we
                    # abort for safety — production wires a socket confirm.
                    final = {"status": "gated_for_human", "decision": decision.to_dict(), "steps": step}
                    break
                state = "ACT"

            elif state == "ACT":
                last_result = self.backend.act(decision)
                state = "VERIFY"

            elif state == "VERIFY":
                if last_result.get("ok") and decision.done:
                    final = {"status": "done", "steps": step + 1, "final": decision.to_dict()}
                    break
                if last_result.get("ok"):
                    recover_count = 0
                    state = "OBSERVE"
                else:
                    state = "RECOVER"

            elif state == "RECOVER":
                recover_count += 1
                if recover_count > self.cfg.max_recover:
                    final = {"status": "recover_exhausted", "steps": step, "last": last_result}
                    break
                time.sleep(min(5.0, self.cfg.backoff_s * recover_count))
                state = "OBSERVE"

            step += 1

        self.telemetry.end_session(self.session_id, final.get("status", "unknown"))
        if "steps" not in final:
            final["steps"] = step
        return final

def main(argv=None) -> int:
    ap = argparse.ArgumentParser("jervis-runner")
    ap.add_argument("--goal", required=True)
    ap.add_argument("--dry-run", action="store_true", default=True)
    ap.add_argument("--live", action="store_true", help="Uses IPC on 127.0.0.1:8765")
    ap.add_argument("--allow-irreversible", action="store_true")
    ap.add_argument("--config", default="config.json")
    ap.add_argument("--db", default="jervis.db")
    args = ap.parse_args(argv)

    cfg_path = args.config if os.path.exists(args.config) else None
    raw_cfg = json.loads(open(cfg_path).read()) if cfg_path else {}
    cfg = Config(
        dry_run=not args.live,
        allow_irreversible=args.allow_irreversible,
        max_steps=raw_cfg.get("loop", {}).get("max_steps", 40),
        max_recover=raw_cfg.get("loop", {}).get("max_recover_attempts", 3),
        backoff_s=raw_cfg.get("loop", {}).get("backoff_base_s", 1.5),
    )

    session_id = uuid.uuid4().hex[:8]
    telemetry = Telemetry(args.db)
    interrupt = InterruptController()
    interrupt.install_signal_handlers()
    policy = PolicyEngine(dry_run=cfg.dry_run, allow_irreversible=cfg.allow_irreversible)

    if cfg.dry_run:
        brain = DryRunBrain()
        backend = DryRunBackend()
    else:
        pool = KeyPool.from_file("~/.jervis_secrets.json")
        if not pool.snapshot():
            pool = KeyPool.from_env()
        brain = __import__("python.brain", fromlist=["Brain"]).Brain(
            pool=pool, telemetry=telemetry,
            provider=raw_cfg.get("brain", {}).get("provider", "openai"),
            model=raw_cfg.get("brain", {}).get("model", "gpt-4o-mini"),
            session_id=session_id,
        )
        ipc = IpcClient(raw_cfg.get("ipc", {}).get("host", "127.0.0.1"),
                        raw_cfg.get("ipc", {}).get("port", 8765))
        backend = LiveBackend(ipc)

    runner = Runner(cfg, brain, backend, interrupt, policy, telemetry, session_id)
    result = runner.run(args.goal)
    print(json.dumps({"session": session_id, **result}, indent=2))
    return 0 if result["status"] in ("done", "interrupted") else 2

if __name__ == "__main__":
    sys.exit(main())
