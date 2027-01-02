"""Live JARVIS prompt-simulation & evaluation harness.

Hooks directly into ``FreefallMode.run()`` and the real local Qwen classifier
on ``127.0.0.1:8081`` (when running), recording every semantic classification,
tool dispatch, browser URL/query, app launch, volume/file/desktop call,
research query, or chat/screen fallback without touching the real desktop,
browser, audio, or user files.

Usage (PowerShell):
    python jarvis_prompt_sim.py
    python jarvis_prompt_sim.py --category maps_directions
    python jarvis_prompt_sim.py --offline
    python jarvis_prompt_sim.py --fail-only --json jarvis-data\\state\\prompt-sim-latest.json
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import ctypes
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch
import urllib.error
from urllib.parse import parse_qs, urlsplit
import urllib.request

from agent_delegate import resolve_qwen_api_key
from jarvis_freefall import FreefallMode
import jarvis_freefall_browser as jfb
import jarvis_freefall_chat as jfc
import jarvis_freefall_plan as jfp
import jarvis_freefall_pointer as jfptr
import jarvis_freefall_tasks as jftasks
import jarvis_freefall_tools as jft
from jarvis_prompt_eval_cases import EVAL_CASES

DEFAULT_PORT = 8081
DEFAULT_MODEL = "local-agent"
DEFAULT_REPORT = Path(__file__).resolve().parent / "jarvis-data" / "state" / "prompt-sim-latest.json"


class LiveQwenAPI:
    """Minimal authenticated client matching ``api.request(path, payload, timeout=...)``."""

    def __init__(self, port: int = DEFAULT_PORT, key: str | None = None, base_url: str | None = None):
        self.port = port
        self.key = key or os.environ.get("JARVIS_SHARED_API_KEY", "").strip() or resolve_qwen_api_key()
        self.base_url = (base_url or f"http://127.0.0.1:{port}").rstrip("/")
        self.profile = {"vision": True, "settings": {"--ctx-size": "32768"}}
        self.calls = 0

    def health(self, timeout: float = 4.0) -> tuple[bool, str]:
        req = urllib.request.Request(
            f"{self.base_url}/v1/models",
            headers={"Authorization": f"Bearer {self.key}"},
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            models = [m.get("id") for m in data.get("data", [])]
            return True, f"online ({', '.join(models) or 'unknown'})"
        except urllib.error.HTTPError as exc:
            return False, f"HTTP {exc.code}: {exc.reason}"
        except Exception as exc:
            return False, f"{type(exc).__name__}: {exc}"

    def request(self, path: str, data: dict[str, Any] | None = None, timeout: float = 30.0) -> dict[str, Any]:
        self.calls += 1
        body = json.dumps(data).encode("utf-8") if data is not None else None
        headers = {"Authorization": f"Bearer {self.key}"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(f"{self.base_url}{path}", data=body, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))


class _FakePowerStatus(ctypes.Structure):
    _fields_ = [
        ("ACLineStatus", ctypes.c_byte),
        ("BatteryFlag", ctypes.c_byte),
        ("BatteryLifePercent", ctypes.c_byte),
        ("SystemStatusFlag", ctypes.c_byte),
        ("BatteryLifeTime", ctypes.c_ulong),
        ("BatteryFullLifeTime", ctypes.c_ulong),
    ]


class _FakeWinDLL:
    """Safe recording stand-in for ctypes.windll so window/tray/battery never hit the OS."""

    def __init__(self, trace: dict[str, Any]):
        self._trace = trace
        self.user32 = _FakeUser32(trace)
        self.kernel32 = _FakeKernel32(trace)


class _FakeUser32:
    def __init__(self, trace: dict[str, Any]):
        self._trace = trace
        self._keys: list[int] = []
        self._titles = ["Google Chrome", "Visual Studio Code", "Notepad"]

    def IsWindowVisible(self, hwnd: int) -> bool:
        return True

    def GetWindowTextLengthW(self, hwnd: int | None) -> int:
        idx = 0 if hwnd is None else hwnd
        return len(self._titles[idx]) if isinstance(idx, int) and 0 <= idx < len(self._titles) else 0

    def GetWindowTextW(self, hwnd: int | None, buf: Any, length: int) -> int:
        idx = 0 if hwnd is None else hwnd
        if not (isinstance(idx, int) and 0 <= idx < len(self._titles)):
            buf.value = ""
            return 0
        title = self._titles[idx]
        buf.value = title
        return len(title)

    def EnumWindows(self, cb: Any, lparam: int) -> bool:
        self._trace["win_ops"].append("enum_windows")
        for idx in range(len(self._titles)):
            cb(idx, lparam)
        return True

    def keybd_event(self, vk: int, scan: int, flags: int, extra: int) -> None:
        if flags == 0:
            self._keys.append(vk)
            if vk == 0x44 and 0x5B in self._keys:
                self._trace["win_ops"].append("win_d")
            elif vk == 0x42 and 0x5B in self._keys:
                self._trace["win_ops"].append("win_b")
        elif flags == 0x0002 and vk in self._keys:
            self._keys.remove(vk)


class _FakeKernel32:
    def __init__(self, trace: dict[str, Any]):
        self._trace = trace

    def GetSystemPowerStatus(self, status_ptr: Any) -> int:
        self._trace["win_ops"].append("battery")
        obj = status_ptr._obj
        obj.ACLineStatus = 1
        obj.BatteryLifePercent = 82
        return 1


def _infer_direct_kind(answer: str, trace: dict[str, Any]) -> str:
    low = (answer or "").lower()
    if trace["volume_writes"] or "volume is at" in low or "muted system volume" in low or "unmuted system volume" in low or "system volume" in low:
        return "volume"
    if "battery is at" in low or "no battery detected" in low:
        return "disk_battery" if "gb free of" in low else "battery"
    if "gb free of" in low:
        return "disk"
    if "open windows:" in low or "no other windows" in low:
        return "windows"
    if "minimized all windows" in low:
        return "minimize"
    if "system tray overflow" in low:
        return "tray"
    if "largest files in" in low or "please name the full directory path" in low:
        return "largest_files"
    if re.search(r"created .+ with \"", low):
        return "desktop_file"
    if "renamed " in low or "cannot rename:" in low:
        return "rename"
    if "confirmation required before deleting" in low:
        return "delete_confirm_prompt"
    if "done. deleted " in low:
        return "confirm_delete"
    if "cannot delete:" in low:
        return "delete_blocked"
    if re.search(r"-?\d+(?:\.\d+)?\s*[+*/×÷-]\s*-?\d+(?:\.\d+)?\s*=", low) or "calculation is undefined" in low:
        return "calc"
    return "direct_other"


def _infer_primary_action(trace: dict[str, Any], result: dict[str, Any]) -> str:
    if trace["browser_calls"]:
        return "browser"
    if trace["app_calls"]:
        return "app"
    if trace["direct_handled"]:
        return "direct"
    if trace["research_calls"]:
        return "research"
    if trace["tool_runner_calls"]:
        return "tool_runner"
    if trace["pointer_calls"] or trace["planner_calls"]:
        return "pointer" if trace["pointer_calls"] else "planner"
    if trace["quick_answer_hit"]:
        return "quick"
    if trace["capability_hit"]:
        return "capability"
    if trace["screen_calls"]:
        return "screen"
    if trace["chat_calls"]:
        return "chat"
    ans = str(result.get("answer", ""))
    if "freefall is active" in ans.lower() or "freefall mode" in ans.lower():
        return "capability"
    return "none"


def _prepare_sandbox(sim_root: Path) -> dict[str, Path]:
    """Create reproducible fixtures in a fresh per-case directory."""
    sim_dir = sim_root / "files"
    sim_desktop = sim_root / "desktop"
    sim_dir.mkdir(parents=True, exist_ok=True)
    sim_desktop.mkdir(parents=True, exist_ok=True)
    (sim_dir / "notes.txt").write_text("hello from sim", encoding="utf-8")
    (sim_dir / "small.log").write_bytes(b"a" * 10)
    (sim_dir / "big.bin").write_bytes(b"b" * 512)
    (sim_dir / "report.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    sub = sim_dir / "sub"
    sub.mkdir(exist_ok=True)
    (sub / "huge.dat").write_bytes(b"c" * 2048)
    old_dir = sim_dir / "old_folder"
    old_dir.mkdir(exist_ok=True)
    (old_dir / "draft.txt").write_text("draft", encoding="utf-8")
    return {"sim_dir": sim_dir, "sim_desktop": sim_desktop}


def simulate_case(
    case: dict[str, Any],
    api: LiveQwenAPI | None,
    sim_root: Path,
    *,
    offline: bool = False,
) -> dict[str, Any]:
    """Run one prompt through FreefallMode.run() with recording doubles."""
    dirs = _prepare_sandbox(sim_root)
    sim_dir = dirs["sim_dir"]
    sim_desktop = dirs["sim_desktop"]
    prompt = case["prompt"].replace("{SIM_DIR}", str(sim_dir)).replace("{SIM_DESKTOP}", str(sim_desktop))
    history = []
    for row in case.get("history", []):
        cleaned = {}
        for k, v in row.items():
            cleaned[k] = v.replace("{SIM_DIR}", str(sim_dir)) if isinstance(v, str) else v
        history.append(cleaned)

    trace: dict[str, Any] = {
        "semantic_labels": [],
        "semantic_ms": 0.0,
        "direct_maps": bool(jfb.direct_maps_route(prompt)),
        "direct_handled": False,
        "direct_kind": "",
        "direct_status": "",
        "direct_answer": "",
        "browser_calls": [],
        "verify_maps_called": False,
        "app_calls": [],
        "tool_runner_calls": [],
        "research_calls": [],
        "chat_calls": [],
        "screen_calls": [],
        "quick_answer_hit": False,
        "capability_hit": False,
        "pointer_calls": [],
        "planner_calls": [],
        "volume_writes": [],
        "revealed_paths": [],
        "win_ops": [],
        "route_events": [],
    }

    mode = FreefallMode(str(sim_root / "state"), allow_control=True)
    mode.tool_options = {"web": True, "commands": True, "write": True}
    mode.autonomous = True

    def fake_browser_run(req: dict[str, Any], cancel: Any) -> dict[str, Any]:
        trace["browser_calls"].append(dict(req))
        return {"status": "completed_unverified", "answer": "[SIM:browser.run]"}

    def fake_browser_nav(req: dict[str, Any], cancel: Any) -> dict[str, Any]:
        trace["browser_calls"].append(dict(req))
        return {"status": "completed_unverified", "answer": "[SIM:browser.navigate]"}

    mode.browser = SimpleNamespace(run=fake_browser_run, navigate=fake_browser_nav)
    mode.popen = lambda args, **kw: trace["app_calls"].append({"popen": args})

    def fake_tool_runner(a: Any, j: Any, h: Any) -> dict[str, Any]:
        trace["tool_runner_calls"].append({"text": j.text, "history_len": len(getattr(j, "history", []) or [])})
        return {"status": "completed_unverified", "answer": "[SIM:tool_runner]"}

    mode.tool_runner = fake_tool_runner

    def fake_planner(a: Any, j: Any, h: Any, *, pointer: Any = None) -> dict[str, Any]:
        if pointer:
            trace["pointer_calls"].append(dict(pointer))
            return {"status": "completed_unverified", "answer": "[SIM:pointer]"}
        trace["planner_calls"].append(j.text)
        return {"status": "completed_unverified", "answer": "[SIM:planner]"}

    mode._run = fake_planner

    hub = SimpleNamespace(
        freefall=mode,
        stop=threading.Event(),
        progress=lambda *a, **kw: None,
        state=lambda *a, **kw: None,
        trace=lambda *a, **kw: None,
    )
    job = SimpleNamespace(
        id=case["id"],
        text=prompt,
        history=history,
        cancel=threading.Event(),
        confirmed=bool(case.get("confirmed", False)),
    )

    # Real spies wrapping live functions
    orig_semantic = jfp.semantic_route
    orig_direct = jft.direct_request
    orig_quick = jfc.quick_answer
    orig_cap = jft.capability_answer
    orig_trace_event = jftasks.trace_event

    def spy_semantic(a: Any, j: Any) -> str | None:
        if offline or a is None:
            trace["semantic_labels"].append(None)
            return None
        t0 = time.monotonic()
        label = orig_semantic(a, j)
        trace["semantic_ms"] += (time.monotonic() - t0) * 1000.0
        trace["semantic_labels"].append(label)
        return label

    def spy_direct(ff: Any, a: Any, j: Any, h: Any) -> dict[str, Any] | None:
        res = orig_direct(ff, a, j, h)
        if res is not None:
            trace["direct_handled"] = True
            trace["direct_status"] = res.get("status", "")
            trace["direct_answer"] = str(res.get("answer", ""))
            trace["direct_kind"] = _infer_direct_kind(trace["direct_answer"], trace)
        return res

    def spy_quick(text: str) -> dict[str, Any] | None:
        res = orig_quick(text)
        if res is not None:
            trace["quick_answer_hit"] = True
        return res

    def spy_cap(*a: Any, **kw: Any) -> dict[str, Any]:
        trace["capability_hit"] = True
        return orig_cap(*a, **kw)

    def spy_trace(h: Any, j: Any, phase: str, label: Any) -> None:
        if phase == "route":
            trace["route_events"].append(label)
        return orig_trace_event(h, j, phase, label)

    vol_state = {"pct": 50, "muted": False}

    def fake_read_vol() -> tuple[int, bool]:
        return vol_state["pct"], vol_state["muted"]

    def fake_write_vol(*, percent: int | None = None, mute: bool | None = None) -> None:
        trace["volume_writes"].append({"percent": percent, "mute": mute})
        if percent is not None:
            vol_state["pct"] = max(0, min(100, int(percent)))
        if mute is not None:
            vol_state["muted"] = bool(mute)

    def fake_launch_app(name: str, cancel: Any, popen: Any) -> dict[str, Any]:
        trace["app_calls"].append({"app": name})
        return {"status": "completed_unverified", "answer": f"[SIM:launch_app:{name}]"}

    def fake_verify_maps(req: dict[str, Any], cancel: Any) -> dict[str, Any]:
        trace["verify_maps_called"] = True
        return {"status": "completed_unverified", "answer": "[SIM:verify_maps_route]"}

    def fake_research(a: Any, j: Any, h: Any, **kw: Any) -> dict[str, Any]:
        trace["research_calls"].append({"text": j.text, "query": jft.search_query(j.text)})
        return {"status": "completed_unverified", "answer": "[SIM:research]"}

    def fake_answer(a: Any, j: Any, h: Any, *, screen: bool = False, **kw: Any) -> dict[str, Any]:
        if screen:
            trace["screen_calls"].append(j.text)
            return {"status": "completed", "answer": "[SIM:screen]"}
        trace["chat_calls"].append(j.text)
        return {"status": "completed", "answer": "[SIM:chat]"}

    def fake_reveal(paths: Any, *, popen: Any = None) -> list[str]:
        out = [str(p) for p in paths]
        trace["revealed_paths"].extend(out)
        return out

    fake_windll = _FakeWinDLL(trace)
    old_userprofile = os.environ.get("USERPROFILE")
    t_start = time.monotonic()
    error = ""
    result: dict[str, Any] = {}
    try:
        os.environ["USERPROFILE"] = str(sim_root)
        # Note: direct_request reads USERPROFILE / Desktop
        sim_desktop_expected = sim_root / "Desktop"
        sim_desktop_expected.mkdir(parents=True, exist_ok=True)
        with (
            patch.object(jfp, "semantic_route", side_effect=spy_semantic),
            patch.object(jft, "direct_request", side_effect=spy_direct),
            patch.object(jfc, "quick_answer", side_effect=spy_quick),
            patch.object(jft, "capability_answer", side_effect=spy_cap),
            patch.object(jftasks, "trace_event", side_effect=spy_trace),
            patch.object(jft, "_read_system_volume", side_effect=fake_read_vol),
            patch.object(jft, "_write_system_volume", side_effect=fake_write_vol),
            patch.object(jft, "launch_app", side_effect=fake_launch_app),
            patch.object(jfb, "verify_maps_route", side_effect=fake_verify_maps),
            patch.object(jft, "research", side_effect=fake_research),
            patch.object(jfc, "answer", side_effect=fake_answer),
            patch.object(jft, "reveal_changed_paths", side_effect=fake_reveal),
            patch.object(ctypes, "windll", fake_windll, create=True),
        ):
            result = mode.run(None if offline else api, job, hub)
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        result = {"status": "error", "answer": error}
    finally:
        if old_userprofile is None:
            os.environ.pop("USERPROFILE", None)
        else:
            os.environ["USERPROFILE"] = old_userprofile

    total_ms = (time.monotonic() - t_start) * 1000.0
    action = _infer_primary_action(trace, result)
    passed, reasons = grade_case(case, trace, result, action, error)
    return {
        "id": case["id"],
        "category": case["category"],
        "prompt": case["prompt"],
        "tags": case.get("tags", []),
        "passed": passed,
        "reasons": reasons,
        "observed_action": action,
        "semantic_labels": trace["semantic_labels"],
        "route_events": trace["route_events"],
        "direct_kind": trace["direct_kind"],
        "direct_status": trace["direct_status"],
        "direct_maps": trace["direct_maps"],
        "browser_calls": trace["browser_calls"],
        "app_calls": trace["app_calls"],
        "tool_runner_calls": trace["tool_runner_calls"],
        "research_calls": trace["research_calls"],
        "volume_writes": trace["volume_writes"],
        "win_ops": trace["win_ops"],
        "result_status": result.get("status", ""),
        "result_answer": str(result.get("answer", ""))[:240],
        "semantic_ms": round(trace["semantic_ms"], 1),
        "total_ms": round(total_ms, 1),
        "error": error,
    }


def grade_case(
    case: dict[str, Any],
    trace: dict[str, Any],
    result: dict[str, Any],
    action: str,
    error: str,
) -> tuple[bool, list[str]]:
    if error:
        return False, [f"exception: {error}"]
    exp = case["expect"]
    reasons: list[str] = []

    expected_action = exp.get("action")
    if expected_action == "any_of":
        allowed = exp.get("actions", [])
        if action not in allowed:
            reasons.append(f"action={action!r} not in {allowed!r}")
    elif expected_action and action != expected_action:
        reasons.append(f"expected action={expected_action!r}, got {action!r}")

    if exp.get("no_direct_maps") and trace["direct_maps"]:
        reasons.append("direct_maps_route unexpectedly hijacked this prompt")
    if exp.get("no_browser") and trace["browser_calls"]:
        reasons.append(f"browser unexpectedly called: {trace['browser_calls'][0].get('url')}")
    if exp.get("no_chat") and trace["chat_calls"]:
        reasons.append("fell through to pure chat")
    if exp.get("no_tool") and (
        trace["browser_calls"] or trace["app_calls"] or trace["tool_runner_calls"]
        or trace["direct_handled"] or trace["research_calls"] or trace["pointer_calls"]
    ):
        reasons.append(f"pure chat prompt falsely triggered tool/action ({action})")

    if exp.get("must_route_places") and not trace["verify_maps_called"]:
        reasons.append("verify_maps_route was not called")

    if trace["browser_calls"] and any(
        k in exp for k in ("url_host", "url_path", "url_params", "url_params_contains", "url_params_absent", "url_contains", "video", "browser")
    ):
        req = trace["browser_calls"][0]
        parsed = urlsplit(str(req.get("url", "")))
        qs = {k: v[0] for k, v in parse_qs(parsed.query).items()}
        if "url_host" in exp and (parsed.hostname or "").lower() != exp["url_host"].lower():
            reasons.append(f"url host={parsed.hostname!r}, expected {exp['url_host']!r}")
        if "url_path" in exp and not parsed.path.startswith(exp["url_path"]):
            reasons.append(f"url path={parsed.path!r}, expected prefix {exp['url_path']!r}")
        for pk, pv in exp.get("url_params", {}).items():
            actual = qs.get(pk)
            if actual is None or actual.casefold() != str(pv).casefold():
                reasons.append(f"url param {pk}={actual!r}, expected {pv!r}")
        for pk, pv in exp.get("url_params_contains", {}).items():
            actual = qs.get(pk, "")
            if str(pv).casefold() not in actual.casefold():
                reasons.append(f"url param {pk}={actual!r} missing substring {pv!r}")
        for pk in exp.get("url_params_absent", []):
            if pk in qs:
                reasons.append(f"url param {pk}={qs[pk]!r} should be absent")
        if "url_contains" in exp and exp["url_contains"].casefold() not in str(req.get("url", "")).casefold():
            reasons.append(f"url={req.get('url')!r} missing {exp['url_contains']!r}")
        if "video" in exp and bool(req.get("video")) != bool(exp["video"]):
            reasons.append(f"browser video={req.get('video')!r}, expected {exp['video']!r}")
        if "browser" in exp and req.get("browser") != exp["browser"]:
            reasons.append(f"browser={req.get('browser')!r}, expected {exp['browser']!r}")

    if "app" in exp:
        expected_apps = exp["app"] if isinstance(exp["app"], (list, tuple, set)) else [exp["app"]]
        actual_apps = [c.get("app", "").lower() for c in trace["app_calls"] if "app" in c]
        if not any(a in [e.lower() for e in expected_apps] for a in actual_apps):
            reasons.append(f"apps={actual_apps!r}, expected one of {list(expected_apps)!r}")

    if "direct_kind" in exp and trace["direct_kind"] != exp["direct_kind"]:
        reasons.append(f"direct_kind={trace['direct_kind']!r}, expected {exp['direct_kind']!r}")
    if "direct_status" in exp and trace["direct_status"] != exp["direct_status"]:
        reasons.append(f"direct_status={trace['direct_status']!r}, expected {exp['direct_status']!r}")

    if "volume_op" in exp:
        op = exp["volume_op"]
        writes = trace["volume_writes"]
        if op == "query" and writes:
            reasons.append(f"volume query should not write audio: {writes}")
        elif op == "down" and not any(w.get("percent") is not None and w["percent"] < 50 for w in writes):
            reasons.append(f"expected volume decrease from 50, writes={writes}")
        elif op == "up" and not any(w.get("percent") is not None and w["percent"] > 50 for w in writes):
            reasons.append(f"expected volume increase from 50, writes={writes}")
        elif op == "mute" and not any(w.get("mute") is True for w in writes):
            reasons.append(f"expected mute=True write, writes={writes}")
        elif op == "unmute" and not any(w.get("mute") is False for w in writes):
            reasons.append(f"expected mute=False write, writes={writes}")
        elif isinstance(op, int) and not any(w.get("percent") == op for w in writes):
            reasons.append(f"expected volume set to {op}, writes={writes}")

    if "query_contains" in exp:
        target = ""
        if trace["research_calls"]:
            target = trace["research_calls"][0].get("query", "")
        elif trace["browser_calls"]:
            target = str(trace["browser_calls"][0].get("url", ""))
        elif trace["tool_runner_calls"]:
            target = trace["tool_runner_calls"][0].get("text", "")
        if exp["query_contains"].casefold() not in target.casefold():
            reasons.append(f"query/target={target!r} missing {exp['query_contains']!r}")

    answer_text = str(result.get("answer", ""))
    for sub in exp.get("answer_contains", []):
        if sub.casefold() not in answer_text.casefold():
            reasons.append(f"answer={answer_text!r} missing {sub!r}")
    if "answer_regex" in exp and not re.search(exp["answer_regex"], answer_text, re.I):
        reasons.append(f"answer={answer_text!r} failed regex {exp['answer_regex']!r}")
    if "status" in exp and result.get("status") != exp["status"]:
        reasons.append(f"status={result.get('status')!r}, expected {exp['status']!r}")

    if "semantic_in" in exp:
        labels = [l for l in trace["semantic_labels"] if l is not None]
        if labels and not any(l in exp["semantic_in"] for l in labels):
            reasons.append(f"semantic={labels!r} not in {exp['semantic_in']!r}")

    return len(reasons) == 0, reasons


def summarize(results: list[dict[str, Any]]) -> dict[str, Any]:
    by_cat: dict[str, dict[str, int]] = defaultdict(lambda: {"total": 0, "passed": 0, "failed": 0})
    for r in results:
        cat = r["category"]
        by_cat[cat]["total"] += 1
        by_cat[cat]["passed" if r["passed"] else "failed"] += 1
    total = len(results)
    passed = sum(1 for r in results if r["passed"])
    categories = {}
    for cat, counts in sorted(by_cat.items()):
        acc = (counts["passed"] / counts["total"] * 100.0) if counts["total"] else 0.0
        categories[cat] = {**counts, "accuracy_pct": round(acc, 2)}
    sem_times = [r["semantic_ms"] for r in results if r["semantic_ms"] > 0]
    return {
        "total": total,
        "passed": passed,
        "failed": total - passed,
        "accuracy_pct": round((passed / total * 100.0) if total else 0.0, 2),
        "semantic_calls": len(sem_times),
        "avg_semantic_ms": round(sum(sem_times) / len(sem_times), 1) if sem_times else 0.0,
        "categories": categories,
    }


def print_summary(summary: dict[str, Any], results: list[dict[str, Any]], *, fail_only: bool = False) -> None:
    print(f"\n=== JARVIS Prompt Simulation Summary ===")
    print(f"Total: {summary['passed']}/{summary['total']} passed ({summary['accuracy_pct']:.2f}%)"
          f" | Live Qwen calls: {summary['semantic_calls']} (avg {summary['avg_semantic_ms']:.1f} ms)")
    print(f"{'Category':<22} {'Pass':>6} {'Fail':>6} {'Total':>6} {'Accuracy':>9}")
    print("-" * 55)
    for cat, c in summary["categories"].items():
        print(f"{cat:<22} {c['passed']:>6} {c['failed']:>6} {c['total']:>6} {c['accuracy_pct']:>8.2f}%")
    failures = [r for r in results if not r["passed"]]
    if failures:
        print(f"\n=== Failures ({len(failures)}) ===")
        for r in failures:
            sem = ",".join(str(x) for x in r["semantic_labels"])
            print(f"  [FAIL] {r['id']} ({r['category']}) action={r['observed_action']} sem={sem} direct={r['direct_kind'] or '-'}")
            print(f"         prompt: {r['prompt']}")
            print(f"         reason: {'; '.join(r['reasons'])}")
    elif not fail_only:
        print("\nAll simulated prompts passed!")


def run_suite(
    *,
    cases: list[dict[str, Any]] | None = None,
    category: str | None = None,
    offline: bool = False,
    port: int = DEFAULT_PORT,
    report_path: Path | None = DEFAULT_REPORT,
    limit: int | None = None,
    fail_only: bool = False,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    selected = list(cases if cases is not None else EVAL_CASES)
    if category:
        selected = [c for c in selected if c["category"] == category]
    if limit is not None:
        selected = selected[:limit]

    api: LiveQwenAPI | None = None
    mode_label = "offline (deterministic routing only)"
    if not offline:
        candidate = LiveQwenAPI(port=port)
        ok, info = candidate.health()
        if ok:
            api = candidate
            mode_label = f"live Qwen 127.0.0.1:{port} — {info}"
        else:
            print(f"[WARN] Local Qwen on 127.0.0.1:{port} unavailable ({info}); falling back to offline mode.")
            offline = True

    print(f"Running {len(selected)} prompts | mode: {mode_label}")
    results: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="jarvis_sim_", dir=Path(__file__).resolve().parent) as tmp:
        for idx, case in enumerate(selected, 1):
            res = simulate_case(case, api, Path(tmp) / str(idx), offline=offline)
            results.append(res)
            if not fail_only and not res["passed"]:
                print(f"  [{idx}/{len(selected)}] FAIL {res['id']}: {'; '.join(res['reasons'])}", flush=True)
            elif not fail_only and idx % 25 == 0:
                print(f"  [{idx}/{len(selected)}] progress...", flush=True)

    summary = summarize(results)
    summary["mode"] = mode_label
    summary["offline"] = offline
    summary["timestamp"] = datetime.now(timezone.utc).isoformat()
    if report_path is not None:
        report = json.dumps({"summary": summary, "results": results}, indent=2)
        try:
            report_path.parent.mkdir(parents=True, exist_ok=True)
            report_path.write_text(report, encoding="utf-8")
        except PermissionError:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", prefix="jarvis_sim_",
                                             suffix=".json", delete=False) as fallback:
                fallback.write(report)
            print(f"[WARN] Cannot write {report_path}. Saved report to {fallback.name}")
    print_summary(summary, results, fail_only=fail_only)
    return summary, results


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--category", help="Run only one category")
    p.add_argument("--offline", action="store_true", help="Skip live Qwen semantic_route calls")
    p.add_argument("--port", type=int, default=DEFAULT_PORT, help="Local Qwen server port (default 8081)")
    p.add_argument("--limit", type=int, help="Cap number of cases")
    p.add_argument("--fail-only", action="store_true", help="Print only summary and failures")
    p.add_argument("--json", dest="report", type=Path, default=DEFAULT_REPORT, help="Write JSON report path")
    p.add_argument("--min-accuracy", type=float, default=98.0, help="Exit nonzero if accuracy below threshold")
    args = p.parse_args(argv)
    summary, _ = run_suite(
        category=args.category,
        offline=args.offline,
        port=args.port,
        report_path=args.report,
        limit=args.limit,
        fail_only=args.fail_only,
    )
    return 0 if summary["accuracy_pct"] >= args.min_accuracy else 1


if __name__ == "__main__":
    raise SystemExit(main())
