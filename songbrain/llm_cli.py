"""Path B to the model: the Claude Code command line in print mode, on the laptop owner's own login.

Used only when SYNC_NOW_LLM=cli (see `songbrain.explain.select_backend`). One child process per request:

    claude -p --input-format stream-json --output-format stream-json --verbose --model <alias> --tools ""
           --strict-mcp-config --setting-sources "" --disable-slash-commands --no-session-persistence
           --system-prompt <system>   < input.jsonl

Rules kept here: ANTHROPIC_BASE_URL, ANTHROPIC_API_KEY and ANTHROPIC_AUTH_TOKEN are removed from the child's
environment every time (on this machine they select a company key this build must never use); the child runs in a
fresh empty temporary directory, which also holds the one-line input and is deleted afterwards; a hard timeout
(SYNC_NOW_CLI_TIMEOUT, default 20 s) kills it; at most two children run at once. Prompts, frames and the model's
text are never logged.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

log = logging.getLogger("songbrain.llm_cli")

STRIPPED_ENV = ("ANTHROPIC_BASE_URL", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
DEFAULT_TIMEOUT_S = 20.0
DEFAULT_MODEL = "sonnet"
MAX_CHILDREN = 2
CHILD_NICENESS = 10  # the renders come first: the first video must not wait for the model

_slots = threading.BoundedSemaphore(MAX_CHILDREN)


class CliError(RuntimeError):
    """The command line gave no usable answer."""


class CliTimeout(CliError):
    """The child did not answer within the timeout and was killed."""


def executable() -> str | None:
    return shutil.which("claude")


def available() -> bool:
    return executable() is not None


def model_alias() -> str:
    return os.environ.get("SYNC_NOW_CLI_MODEL", "").strip() or DEFAULT_MODEL


def timeout_s() -> float:
    raw = os.environ.get("SYNC_NOW_CLI_TIMEOUT", "").strip()
    try:
        value = float(raw) if raw else DEFAULT_TIMEOUT_S
    except ValueError:
        return DEFAULT_TIMEOUT_S
    return value if value > 0 else DEFAULT_TIMEOUT_S


def child_env() -> dict[str, str]:
    """A copy of this process's environment without the three variables that select a company key."""
    env = dict(os.environ)
    for name in STRIPPED_ENV:
        env.pop(name, None)
    return env


def command(exe: str, model: str, system: str) -> list[str]:
    # --effort (the CLI's own flag): low keeps hidden reasoning short, which is where most of the wait went.
    effort = (os.environ.get("SYNC_NOW_CLI_EFFORT") or "low").strip()
    return [
        exe, "-p",
        "--input-format", "stream-json",
        "--output-format", "stream-json",
        "--verbose",
        "--model", model,
        "--effort", effort,
        "--tools", "",
        "--strict-mcp-config",
        "--setting-sources", "",
        "--disable-slash-commands",
        "--no-session-persistence",
        "--system-prompt", system,
    ]


def input_line(content: list[dict]) -> str:
    """The single stream-json line: one user message with the image and text blocks."""
    return json.dumps({"type": "user", "message": {"role": "user", "content": content}}, ensure_ascii=False)


def parse_stream(stdout: str) -> dict:
    """The "result" event of a stream-json run: {"text", "model", "duration_api_ms", "usage"}."""
    model = None
    result = None
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        if event.get("type") == "system" and isinstance(event.get("model"), str):
            model = event["model"]
        elif event.get("type") == "result":
            result = event
    if result is None:
        raise CliError("no result event in the output")
    if result.get("is_error"):
        raise CliError(f"the command line reported an error ({result.get('subtype') or 'unknown'})")
    text = result.get("result")
    if not isinstance(text, str) or not text.strip():
        raise CliError("the result event holds no text")
    return {"text": text, "model": model, "duration_api_ms": result.get("duration_api_ms"),
            "usage": result.get("usage")}


def _lower_priority(pid: int) -> None:
    try:
        os.setpriority(os.PRIO_PROCESS, pid, CHILD_NICENESS)
    except (OSError, AttributeError):
        pass


def _kill(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)  # the child leads its own session: this takes any helpers with it
    except (OSError, AttributeError):
        proc.kill()


def ask(system: str, content: list[dict], *, timeout: float | None = None, model: str | None = None) -> dict:
    """Run one print-mode call. Returns parse_stream's dict plus "wall_s"; raises CliError (CliTimeout) on failure."""
    exe = executable()
    if exe is None:
        raise CliError("claude is not on PATH")
    limit = timeout_s() if timeout is None else float(timeout)
    t0 = time.monotonic()
    deadline = t0 + limit
    if not _slots.acquire(timeout=limit):
        raise CliTimeout(f"two calls already running; no slot within {limit:.0f} s")
    try:
        workdir = tempfile.mkdtemp(prefix="sn_cli_")
        try:
            jsonl = Path(workdir) / "input.jsonl"
            jsonl.write_text(input_line(content) + "\n", encoding="utf-8")
            with open(jsonl, "rb") as stdin:
                proc = subprocess.Popen(
                    command(exe, model or model_alias(), system),
                    stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    cwd=workdir, env=child_env(), start_new_session=True,
                )
                _lower_priority(proc.pid)
                try:
                    out, _err = proc.communicate(timeout=max(0.5, deadline - time.monotonic()))
                except subprocess.TimeoutExpired:
                    _kill(proc)
                    try:
                        proc.communicate(timeout=5)
                    except subprocess.TimeoutExpired:
                        pass
                    raise CliTimeout(f"no answer within {limit:.0f} s; the child was killed") from None
        finally:
            shutil.rmtree(workdir, ignore_errors=True)
    finally:
        _slots.release()
    text = out.decode("utf-8", errors="replace")
    try:
        answer = parse_stream(text)
    except CliError:
        if proc.returncode:
            raise CliError(f"the command line exited with code {proc.returncode}") from None
        raise
    answer["wall_s"] = round(time.monotonic() - t0, 2)
    log.info("cli answer in %.2f s (api %s ms)", answer["wall_s"], answer.get("duration_api_ms"))
    return answer
