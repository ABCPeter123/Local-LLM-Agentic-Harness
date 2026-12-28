"""Hands-free multi-agent delegation CLI for Qwen (local), Codex, and Gemini/Antigravity.

Runs each agent via its native non-interactive headless CLI (zero TUI, zero Orca
provider_unsupported prompt drops, zero interactive permission stalls) with:
- Local Qwen serialization lock (prevents colliding on the single GPU slot)
- Paid model/effort guardrails (defaults to low effort; blocks high/xhigh/max/ultra
  unless --allow-high-cost is explicitly passed)
- Structured JSON results and redacted audit logs under E:\\workspace\\jarvis-freefall\\jarvis-data\\state\\delegations
- Single-agent `run`, multi-agent `chain` (worker -> reviewer), and `doctor` checks.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any

DEFAULT_WORKSPACE = Path(r"E:\workspace\jarvis-freefall")
DEFAULT_LOG_DIR = Path(__file__).resolve().parent / "jarvis-data" / "state" / "delegations"
SANDBOX_LAUNCHER = Path(r"E:\workspace\orca-qwen-sandbox\start_shared_qwen.py")
DEFAULT_QWEN_BASE_URL = "http://127.0.0.1:8081/v1"
DEFAULT_QWEN_MODEL = "local-agent"
DEFAULT_CODEX_MODEL = "gpt-6.2-sol"
DEFAULT_GEMINI_MODEL = "gemini-4-hydrogen"

HIGH_COST_EFFORTS = {"high", "xhigh", "max", "ultra", "persistent"}
VALID_MODES = ("read-only", "edit", "full")
AGENT_ALIASES = {
    "qwen": "qwen",
    "qwen-code": "qwen",
    "codex": "codex",
    "gemini": "gemini",
    "antigravity": "gemini",
    "agy": "gemini",
}


def normalize_agent(name: str) -> str:
    key = name.strip().lower()
    if key not in AGENT_ALIASES:
        raise ValueError(f"Unsupported agent {name!r}. Choose from: qwen, codex, gemini.")
    return AGENT_ALIASES[key]


def resolve_executable(agent: str) -> list[str]:
    """Return the command prefix to invoke an agent CLI cleanly on Windows."""
    if agent == "qwen":
        cmd = shutil.which("qwen.cmd") or shutil.which("qwen")
        if not cmd:
            raise FileNotFoundError("qwen CLI not found on PATH.")
        if cmd.lower().endswith(".ps1"):
            return ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", cmd]
        return [cmd]
    if agent == "codex":
        cmd = shutil.which("codex.cmd") or shutil.which("codex")
        if not cmd:
            raise FileNotFoundError("codex CLI not found on PATH.")
        if cmd.lower().endswith(".ps1"):
            return ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", cmd]
        return [cmd]
    if agent == "gemini":
        cmd = shutil.which("agy.exe") or shutil.which("agy")
        if not cmd:
            fallback = Path(os.environ.get("LOCALAPPDATA", "")) / "agy" / "bin" / "agy.exe"
            if fallback.is_file():
                cmd = str(fallback)
        if not cmd:
            raise FileNotFoundError("agy CLI not found on PATH or %LOCALAPPDATA%\\agy\\bin\\agy.exe.")
        return [cmd]
    raise ValueError(f"Unsupported agent: {agent}")


def resolve_qwen_api_key() -> str:
    """Resolve the local Qwen API key from env or the sandbox launcher without printing it."""
    for var in ("QWEN_LOCAL_API_KEY", "OPENAI_API_KEY"):
        val = os.environ.get(var, "").strip()
        if val:
            return val
    if SANDBOX_LAUNCHER.is_file():
        text = SANDBOX_LAUNCHER.read_text(encoding="utf-8", errors="ignore")
        match = re.search(r'^\s*API_KEY\s*=\s*["\']([^"\']+)["\']', text, re.MULTILINE)
        if match:
            return match.group(1)
    return "local-agent"


def validate_cost_policy(agent: str, effort: str, allow_high_cost: bool) -> None:
    if agent in ("codex", "gemini") and effort.lower() in HIGH_COST_EFFORTS and not allow_high_cost:
        raise ValueError(
            f"Effort {effort!r} for paid agent {agent!r} is blocked by AGENTS.md cost policy. "
            "Use --effort low (or pass --allow-high-cost explicitly)."
        )


def build_agent_command(
    *,
    agent: str,
    prompt: str,
    cwd: Path,
    mode: str = "read-only",
    model: str | None = None,
    effort: str = "low",
    allow_high_cost: bool = False,
    qwen_base_url: str | None = None,
    qwen_api_key: str | None = None,
    codex_output_file: Path | None = None,
) -> tuple[list[str], dict[str, str], str]:
    """Build (argv, env_overrides, effective_model) for a headless agent run."""
    agent = normalize_agent(agent)
    if mode not in VALID_MODES:
        raise ValueError(f"Invalid mode {mode!r}. Expected one of {VALID_MODES}.")
    validate_cost_policy(agent, effort, allow_high_cost)

    prefix = resolve_executable(agent)
    env_overrides: dict[str, str] = {}

    if agent == "qwen":
        effective_model = model or os.environ.get("QWEN_LOCAL_MODEL") or DEFAULT_QWEN_MODEL
        base_url = qwen_base_url or os.environ.get("QWEN_LOCAL_BASE_URL") or DEFAULT_QWEN_BASE_URL
        api_key = qwen_api_key if qwen_api_key is not None else resolve_qwen_api_key()
        approval_map = {"read-only": "plan", "edit": "auto-edit", "full": "yolo"}
        argv = [
            *prefix,
            "-m",
            effective_model,
            "--auth-type",
            "openai",
            "--openai-base-url",
            base_url,
            "--openai-api-key",
            api_key,
            "--approval-mode",
            approval_map[mode],
            "-o",
            "json",
            prompt,
        ]
        env_overrides["OPENAI_BASE_URL"] = base_url
        env_overrides["OPENAI_API_KEY"] = api_key
        return argv, env_overrides, effective_model

    if agent == "codex":
        effective_model = model or DEFAULT_CODEX_MODEL
        sandbox_map = {"read-only": "read-only", "edit": "workspace-write", "full": "workspace-write"}
        argv = [
            *prefix,
            "exec",
            "-C",
            str(cwd),
            "-m",
            effective_model,
            "--effort",
            effort,
            "-s",
            sandbox_map[mode],
            "--skip-git-repo-check",
        ]
        if codex_output_file is not None:
            argv.extend(["-o", str(codex_output_file)])
        argv.append(prompt)
        return argv, env_overrides, effective_model

    if agent == "gemini":
        effective_model = model or DEFAULT_GEMINI_MODEL
        mode_map = {"read-only": "plan", "edit": "accept-edits", "full": "auto"}
        argv = [
            *prefix,
            "--model",
            effective_model,
            "--effort",
            effort,
            "--mode",
            mode_map[mode],
            "--output-format",
            "json",
            "--disable-slash-commands",
            "--print",
            prompt,
        ]
        return argv, env_overrides, effective_model

    raise ValueError(f"Unsupported agent: {agent}")


def redact_secrets(text: str, secrets_to_hide: list[str]) -> str:
    redacted = text
    for secret in secrets_to_hide:
        if secret and len(secret) >= 6:
            redacted = redacted.replace(secret, "[REDACTED]")
    return redacted


def parse_agent_stdout(agent: str, stdout: str, codex_output_file: Path | None = None) -> str:
    """Extract the clean final assistant text from headless CLI output."""
    if agent == "codex" and codex_output_file and codex_output_file.is_file():
        content = codex_output_file.read_text(encoding="utf-8", errors="replace").strip()
        if content:
            return content

    raw = stdout.strip()
    if not raw:
        return ""

    # Try full JSON first (qwen -o json or agy --output-format json)
    for candidate in (raw, raw[raw.find("{"):] if "{" in raw else "", raw[raw.find("["):] if "[" in raw else ""):
        if not candidate:
            continue
        try:
            data = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        extracted = _extract_text_from_json(data)
        if extracted:
            return extracted

    # Try JSONL (last assistant/result line)
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    for ln in reversed(lines):
        if ln.startswith("{") and ln.endswith("}"):
            try:
                obj = json.loads(ln)
            except json.JSONDecodeError:
                continue
            extracted = _extract_text_from_json(obj)
            if extracted:
                return extracted

    return raw


def _extract_text_from_json(data: Any) -> str:
    if isinstance(data, dict):
        for key in ("result", "response", "text", "output", "message", "final_response", "content"):
            val = data.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
            if isinstance(val, dict):
                nested = _extract_text_from_json(val)
                if nested:
                    return nested
    if isinstance(data, list):
        # qwen -o json emits an array of event dicts; find the final result/assistant message.
        for item in reversed(data):
            if isinstance(item, dict):
                if item.get("type") == "result" and isinstance(item.get("result"), str) and item["result"].strip():
                    return item["result"].strip()
                if item.get("type") == "assistant":
                    msg = item.get("message")
                    if isinstance(msg, dict):
                        content = msg.get("content")
                        if isinstance(content, list):
                            parts = [p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text"]
                            joined = "\n".join(p.strip() for p in parts if p.strip()).strip()
                            if joined:
                                return joined
                        elif isinstance(content, str) and content.strip():
                            return content.strip()
    return ""


@contextlib.contextmanager
def qwen_slot_lock(timeout_s: float = 180.0):
    """Serialize local Qwen calls so two workers never contend on the single GPU slot."""
    lock_path = Path(tempfile.gettempdir()) / "jarvis-agent-delegate-qwen.lock"
    deadline = time.monotonic() + timeout_s
    fd: int | None = None
    while True:
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, f"{os.getpid()}\n{time.time()}\n".encode("ascii"))
            os.close(fd)
            fd = None
            break
        except FileExistsError:
            # Break stale locks older than 20 minutes
            try:
                age = time.time() - lock_path.stat().st_mtime
                if age > 1200:
                    lock_path.unlink(missing_ok=True)
                    continue
            except OSError:
                pass
            if time.monotonic() >= deadline:
                raise TimeoutError(f"Timed out waiting for local Qwen lock: {lock_path}")
            time.sleep(0.5)
    try:
        yield
    finally:
        try:
            lock_path.unlink(missing_ok=True)
        except OSError:
            pass


def check_qwen_server(base_url: str = DEFAULT_QWEN_BASE_URL, api_key: str | None = None) -> dict[str, Any]:
    url = base_url.rstrip("/") + "/models"
    key = api_key if api_key is not None else resolve_qwen_api_key()
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {key}"})
    try:
        with urllib.request.urlopen(req, timeout=3) as resp:
            body = json.loads(resp.read().decode("utf-8", errors="replace"))
            models = [m.get("id") for m in body.get("data", []) if isinstance(m, dict)]
            return {"reachable": True, "status": resp.status, "models": models}
    except urllib.error.HTTPError as exc:
        return {"reachable": True, "status": exc.code, "error": str(exc)}
    except Exception as exc:
        return {"reachable": False, "error": str(exc)}


def run_delegation(
    *,
    agent: str,
    task: str,
    cwd: Path = DEFAULT_WORKSPACE,
    mode: str = "read-only",
    model: str | None = None,
    effort: str = "low",
    timeout_s: int = 180,
    allow_high_cost: bool = False,
    log_dir: Path = DEFAULT_LOG_DIR,
) -> dict[str, Any]:
    """Execute one hands-free headless delegation and return structured results."""
    norm_agent = normalize_agent(agent)
    run_id = uuid.uuid4().hex[:10]
    started_at = dt.datetime.now(dt.timezone.utc).isoformat()
    t0 = time.monotonic()

    secrets_to_hide: list[str] = []
    qwen_key: str | None = None
    if norm_agent == "qwen":
        qwen_key = resolve_qwen_api_key()
        if qwen_key:
            secrets_to_hide.append(qwen_key)

    codex_out: Path | None = None
    tmp_dir = tempfile.TemporaryDirectory(prefix="agent-delegate-")
    try:
        if norm_agent == "codex":
            codex_out = Path(tmp_dir.name) / "last_message.txt"

        argv, env_overrides, effective_model = build_agent_command(
            agent=norm_agent,
            prompt=task,
            cwd=cwd,
            mode=mode,
            model=model,
            effort=effort,
            allow_high_cost=allow_high_cost,
            qwen_api_key=qwen_key,
            codex_output_file=codex_out,
        )

        env = os.environ.copy()
        env.update(env_overrides)

        lock_ctx = qwen_slot_lock(timeout_s=float(timeout_s)) if norm_agent == "qwen" else contextlib.nullcontext()
        timed_out = False
        with lock_ctx:
            try:
                proc = subprocess.run(
                    argv,
                    cwd=str(cwd),
                    env=env,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=timeout_s,
                    stdin=subprocess.DEVNULL,
                )
                exit_code = proc.returncode
                stdout = proc.stdout or ""
                stderr = proc.stderr or ""
            except subprocess.TimeoutExpired as exc:
                timed_out = True
                exit_code = 124
                stdout = (exc.stdout or "") if isinstance(exc.stdout, str) else ""
                stderr = ((exc.stderr or "") if isinstance(exc.stderr, str) else "") + f"\nTimed out after {timeout_s}s."

        parsed = parse_agent_stdout(norm_agent, stdout, codex_output_file=codex_out)
        parsed = redact_secrets(parsed, secrets_to_hide)
        stderr_clean = redact_secrets(stderr, secrets_to_hide)
        stderr_tail = "\n".join(stderr_clean.strip().splitlines()[-12:])
        duration_s = round(time.monotonic() - t0, 2)

        record = {
            "ok": (exit_code == 0 and not timed_out and bool(parsed)),
            "run_id": run_id,
            "started_at": started_at,
            "duration_s": duration_s,
            "agent": norm_agent,
            "model": effective_model,
            "effort": effort if norm_agent != "qwen" else "local",
            "mode": mode,
            "cwd": str(cwd),
            "exit_code": exit_code,
            "timed_out": timed_out,
            "result": parsed,
            "stderr_tail": stderr_tail,
        }

        log_dir.mkdir(parents=True, exist_ok=True)
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        log_path = log_dir / f"{stamp}-{norm_agent}-{run_id}.json"
        log_path.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
        record["log_path"] = str(log_path)
        return record
    finally:
        tmp_dir.cleanup()


def get_git_diff_summary(cwd: Path) -> str:
    try:
        proc = subprocess.run(
            ["git", "-C", str(cwd), "status", "--short"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
        return (proc.stdout or "").strip() or "(no git changes)"
    except Exception:
        return "(git status unavailable)"


def run_chain(
    *,
    worker_agent: str,
    reviewer_agent: str,
    task: str,
    review_prompt: str | None = None,
    cwd: Path = DEFAULT_WORKSPACE,
    worker_mode: str = "read-only",
    worker_model: str | None = None,
    reviewer_model: str | None = None,
    effort: str = "low",
    timeout_s: int = 180,
    allow_high_cost: bool = False,
    log_dir: Path = DEFAULT_LOG_DIR,
) -> dict[str, Any]:
    """Run a 100% hands-free worker -> reviewer delegation pipeline."""
    worker = run_delegation(
        agent=worker_agent,
        task=task,
        cwd=cwd,
        mode=worker_mode,
        model=worker_model,
        effort=effort,
        timeout_s=timeout_s,
        allow_high_cost=allow_high_cost,
        log_dir=log_dir,
    )
    if not worker["ok"]:
        return {
            "ok": False,
            "stage_failed": "worker",
            "worker": worker,
            "reviewer": None,
        }

    diff_summary = get_git_diff_summary(cwd)
    packet = (
        f"{review_prompt or 'Perform a concise read-only verification review of the worker result below. Flag any inaccuracy, missing evidence, or risk, or confirm VERIFIED.'}\n\n"
        f"=== ORIGINAL TASK ===\n{task}\n\n"
        f"=== WORKER ({worker['agent']} / {worker['model']}) OUTPUT ===\n{worker['result']}\n\n"
        f"=== WORKSPACE GIT STATUS ===\n{diff_summary}\n"
    )
    reviewer = run_delegation(
        agent=reviewer_agent,
        task=packet,
        cwd=cwd,
        mode="read-only",
        model=reviewer_model,
        effort=effort,
        timeout_s=timeout_s,
        allow_high_cost=allow_high_cost,
        log_dir=log_dir,
    )
    return {
        "ok": bool(worker["ok"] and reviewer["ok"]),
        "stage_failed": None if reviewer["ok"] else "reviewer",
        "worker": worker,
        "reviewer": reviewer,
    }


def run_doctor() -> dict[str, Any]:
    clis: dict[str, Any] = {}
    for agent in ("qwen", "codex", "gemini"):
        try:
            clis[agent] = {"available": True, "command": resolve_executable(agent)}
        except FileNotFoundError as exc:
            clis[agent] = {"available": False, "error": str(exc)}
    qwen_server = check_qwen_server()
    return {
        "ok": all(v["available"] for v in clis.values()) and bool(qwen_server.get("reachable")),
        "clis": clis,
        "qwen_server": qwen_server,
        "defaults": {
            "qwen": DEFAULT_QWEN_MODEL,
            "codex": DEFAULT_CODEX_MODEL,
            "gemini": DEFAULT_GEMINI_MODEL,
            "effort": "low",
        },
    }


def _read_task_text(task: str | None, task_file: str | None) -> str:
    if task_file:
        return Path(task_file).read_text(encoding="utf-8").strip()
    if task:
        return task.strip()
    raise ValueError("Provide --task or --task-file.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="100% hands-free multi-agent delegation CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("doctor", help="Verify local CLIs and shared Qwen server readiness")

    p_run = sub.add_parser("run", help="Run a single hands-free agent delegation")
    p_run.add_argument("--agent", required=True, help="qwen, codex, or gemini (antigravity/agy)")
    p_run.add_argument("--task", help="Task prompt text")
    p_run.add_argument("--task-file", help="Path to a UTF-8 file containing the task prompt")
    p_run.add_argument("--cwd", default=str(DEFAULT_WORKSPACE), help="Working directory")
    p_run.add_argument("--mode", default="read-only", choices=VALID_MODES, help="Permission mode")
    p_run.add_argument("--model", default=None, help="Optional model override")
    p_run.add_argument("--effort", default="low", help="Reasoning effort for codex/gemini (default: low)")
    p_run.add_argument("--timeout", type=int, default=180, help="Timeout in seconds")
    p_run.add_argument("--allow-high-cost", action="store_true", help="Explicitly allow high/xhigh/max effort")

    p_chain = sub.add_parser("chain", help="Run a hands-free worker -> reviewer pipeline")
    p_chain.add_argument("--worker", default="qwen", help="Worker agent (default: qwen)")
    p_chain.add_argument("--reviewer", default="gemini", help="Reviewer agent (default: gemini)")
    p_chain.add_argument("--task", help="Task prompt text")
    p_chain.add_argument("--task-file", help="Path to a UTF-8 file containing the task prompt")
    p_chain.add_argument("--review-prompt", default=None, help="Optional custom reviewer instruction")
    p_chain.add_argument("--cwd", default=str(DEFAULT_WORKSPACE), help="Working directory")
    p_chain.add_argument("--worker-mode", default="read-only", choices=VALID_MODES, help="Worker permission mode")
    p_chain.add_argument("--worker-model", default=None, help="Optional worker model override")
    p_chain.add_argument("--reviewer-model", default=None, help="Optional reviewer model override")
    p_chain.add_argument("--effort", default="low", help="Reasoning effort for paid agents (default: low)")
    p_chain.add_argument("--timeout", type=int, default=180, help="Per-stage timeout in seconds")
    p_chain.add_argument("--allow-high-cost", action="store_true", help="Explicitly allow high/xhigh/max effort")

    args = parser.parse_args(argv)
    try:
        if args.command == "doctor":
            out = run_doctor()
        elif args.command == "run":
            out = run_delegation(
                agent=args.agent,
                task=_read_task_text(args.task, args.task_file),
                cwd=Path(args.cwd),
                mode=args.mode,
                model=args.model,
                effort=args.effort,
                timeout_s=args.timeout,
                allow_high_cost=args.allow_high_cost,
            )
        elif args.command == "chain":
            out = run_chain(
                worker_agent=args.worker,
                reviewer_agent=args.reviewer,
                task=_read_task_text(args.task, args.task_file),
                review_prompt=args.review_prompt,
                cwd=Path(args.cwd),
                worker_mode=args.worker_mode,
                worker_model=args.worker_model,
                reviewer_model=args.reviewer_model,
                effort=args.effort,
                timeout_s=args.timeout,
                allow_high_cost=args.allow_high_cost,
            )
        else:
            parser.error(f"Unknown command: {args.command}")
            return 2
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
        return 1

    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
