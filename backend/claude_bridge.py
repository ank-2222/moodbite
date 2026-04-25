import os
import json
import uuid
import logging
import threading
import subprocess
from dataclasses import dataclass, field
from typing import Literal

log = logging.getLogger("moodbite.bridge")

_ADDRESS = os.getenv("DELIVERY_ADDRESS", "DLF Gardencity, Semmancheri")

# ── In-memory session store ───────────────────────────────────────────────────

@dataclass
class OrderSession:
    id: str                                                  # also used as Claude --session-id
    proc: subprocess.Popen
    status: Literal["running", "done", "error"] = "running"
    lines: list[str] = field(default_factory=list)

_sessions: dict[str, OrderSession] = {}


def get_session(session_id: str) -> OrderSession | None:
    return _sessions.get(session_id)


def reply_to_session(session_id: str, text: str) -> None:
    """Continue the Claude session with a user reply via --resume."""
    session = _sessions.get(session_id)
    if not session:
        raise RuntimeError("Session not found")

    session.lines.append(f"**You:** {text}")

    # Terminate any still-running process before resuming
    if session.status == "running":
        try:
            session.proc.terminate()
        except Exception:
            pass

    proc = _spawn(text, resume_id=session_id)
    session.proc = proc
    session.status = "running"
    threading.Thread(target=_stream_session, args=(session, proc), daemon=True).start()


# ── Stream reader ─────────────────────────────────────────────────────────────

def _parse_event(raw: str) -> str | None:
    try:
        ev = json.loads(raw)
    except json.JSONDecodeError:
        return None

    t = ev.get("type", "")

    if t == "assistant":
        for block in ev.get("message", {}).get("content", []):
            if block.get("type") == "text":
                text = block["text"].strip()
                if text:
                    return f"**Claude:** {text}"
            elif block.get("type") == "tool_use":
                name = block.get("name", "tool")
                inp = block.get("input", {})
                desc = json.dumps(inp, ensure_ascii=False)[:120]
                return f"*Using `{name}`:* {desc}"

    elif t == "tool_result":
        content = ev.get("content", "")
        if isinstance(content, list):
            content = " ".join(c.get("text", "") for c in content if isinstance(c, dict))
        snippet = str(content).strip()[:200]
        if snippet:
            return f"*Result:* {snippet}"

    elif t == "result":
        result_text = ev.get("result", "").strip()
        if result_text:
            return f"**Claude:** {result_text}"

    return None


def _stream_session(session: OrderSession, proc: subprocess.Popen) -> None:
    raw_lines: list[str] = []
    try:
        for raw in proc.stdout:
            line = raw.strip()
            if not line:
                continue
            raw_lines.append(line)
            log.debug("stream-json raw: %s", line)
            parsed = _parse_event(line)
            if parsed:
                session.lines.append(parsed)

        proc.wait()
        stderr_output = proc.stderr.read().strip() if proc.stderr else ""
        session.status = "done" if proc.returncode == 0 else "error"

        log.info("Session %s finished rc=%d", session.id, proc.returncode)
        if stderr_output:
            log.error("Session %s stderr:\n%s", session.id, stderr_output)

        if session.status == "error":
            err_detail = stderr_output or f"exit code {proc.returncode}"
            session.lines.append(f"**Error (rc={proc.returncode}):** {err_detail}")
            unparsed = [l for l in raw_lines if _parse_event(l) is None]
            if unparsed:
                session.lines.append(
                    "**Raw output (unparsed):**\n```\n"
                    + "\n".join(unparsed[-10:])
                    + "\n```"
                )

    except Exception as e:
        log.exception("Session %s stream thread crashed", session.id)
        session.status = "error"
        session.lines.append(f"**Error:** {e}")


# ── Subprocess helpers ────────────────────────────────────────────────────────

def _spawn(prompt: str, resume_id: str | None = None, session_id: str | None = None) -> subprocess.Popen:
    """
    resume_id  → --resume <id>   (continue an existing session)
    session_id → --session-id <id> (start a new session with a known ID)
    """
    cmd = ["claude", "--remote", "--dangerously-skip-permissions",
           "--verbose", "--output-format", "stream-json"]

    if resume_id:
        cmd += ["--resume", resume_id]
    elif session_id:
        cmd += ["--session-id", session_id]

    cmd += ["-p", prompt]

    try:
        return subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError:
        raise RuntimeError("claude CLI not found — ensure it is installed and on PATH")


# ── Public API ────────────────────────────────────────────────────────────────

def trigger_claude_order(prompt: str) -> str:
    """Start a new Claude order session. Returns the session ID."""
    dry_run = os.getenv("DRY_RUN", "false").strip().lower() == "true"
    address = os.getenv("DELIVERY_ADDRESS", _ADDRESS)

    if dry_run:
        full_prompt = (
            f"{prompt}. "
            f"Delivery address: {address}. "
            "Open Zomato, search for the dish, and add it to the cart. "
            "STOP there — do NOT proceed to checkout or make any payment."
        )
    else:
        full_prompt = (
            f"{prompt}. "
            f"Delivery address: {address}. "
            "Open Zomato, search for the dish, add it to the cart, "
            "proceed to checkout, and place the order."
        )

    session_id = str(uuid.uuid4())
    proc = _spawn(full_prompt, session_id=session_id)
    session = OrderSession(id=session_id, proc=proc)
    _sessions[session_id] = session

    threading.Thread(target=_stream_session, args=(session, proc), daemon=True).start()
    return session_id
