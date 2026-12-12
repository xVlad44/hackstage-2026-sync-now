#!/usr/bin/env python3
"""Turn a Claude Code conversation file (.jsonl) into a readable Markdown file for a hand-in.

What goes in: the prompts as typed, the assistant's replies, and one line per step it took
(a command's description, a file it wrote, an agent it started, a search).
What stays out: tool output, file contents, agent prompts and agent transcripts, the model's
private reasoning, system text, context summaries. Addresses, e-mail addresses and anything
that looks like a key are replaced before writing.

Usage:
  python3 export_ai_history.py <conversation.jsonl> <out.md> [--from 2026-12-12T08:00:00Z] [--title "..."] [--who Vlad]

Read the result before you share it. The script cannot know every private thing you typed.
"""
import argparse
import collections
import datetime as dt
import json
import re
import sys

EET = dt.timezone(dt.timedelta(hours=2))

SYSTEM_REMINDER = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)
PASTED = re.compile(r"<pasted_content[^>]*>\s*(.*?)\s*</pasted_content[^>]*>", re.S)
SKIP_PREFIXES = (
    "<task-notification>",
    "[Request interrupted",
    "[Cross-session",
    "Unable to render rich display",
    "<local-command",
    "<command-name>",
    "<artifact-content-authored-by-others/>",
    "This session is being continued",
    "Base directory for this skill",
)

KEEP_IPS = {"127.0.0.1", "0.0.0.0"}

REDACTIONS = [
    (re.compile(r"sk-ant-[A-Za-z0-9_\-]{8,}"), "[key]"),
    (re.compile(r"\bsk[-_][A-Za-z0-9]{20,}"), "[key]"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"), "[key]"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"), "[key]"),
    (re.compile(r"\bxox[abp]-[A-Za-z0-9\-]{10,}"), "[key]"),
    (re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}(?:\.[A-Za-z0-9_\-]+)?"), "[key]"),
    (re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._\-]{16,}"), r"\1 [key]"),
    (re.compile(r"([?&]k=)[A-Za-z0-9_\-]{4,}"), r"\1[removed]"),
    (re.compile(r"\b[0-9a-f]{32,}\b"), "[hex]"),
    (re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}"), "[email]"),
    (re.compile(r"/private/tmp/claude-\d+/[^\s`\"')]*"), "[tmp]"),
    (re.compile(r"/Users/[A-Za-z0-9_\-]+/"), "~/"),
]
IPV4 = re.compile(r"(?<![\d.=])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
LONG_TOKEN = re.compile(r"\b[A-Za-z0-9_\-]{40,}\b")


def redact(text, extra):
    for rx, rep in REDACTIONS:
        text = rx.sub(rep, text)
    text = IPV4.sub(lambda m: m.group(0) if m.group(0) in KEEP_IPS else "[ip]", text)

    def long_token(m):
        s = m.group(0)
        digits = sum(ch.isdigit() for ch in s)
        if digits >= 5 and any(ch.islower() for ch in s) and any(ch.isupper() for ch in s):
            return "[key]"
        return s

    text = LONG_TOKEN.sub(long_token, text)
    for rx, rep in extra:
        text = rx.sub(rep, text)
    return text


def when(ts):
    try:
        return dt.datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(EET)
    except Exception:
        return None


def rel(path):
    return re.sub(r"^/Users/[^/]+/", "~/", path or "")


def step_line(name, inp):
    inp = inp or {}
    if name == "Bash":
        d = (inp.get("description") or "").strip()
        return f"ran: {d}" if d else "ran a command"
    if name == "Agent":
        kind = inp.get("subagent_type") or "general"
        return f"started an agent ({kind}): {(inp.get('description') or '').strip()}"
    if name in ("Write", "Edit", "NotebookEdit"):
        verb = "wrote" if name == "Write" else "edited"
        return f"{verb} `{rel(inp.get('file_path'))}`"
    if name == "Skill":
        return f"loaded the skill `{inp.get('skill')}`"
    if name == "WebSearch":
        return f"searched the web: {inp.get('query')}"
    if name == "WebFetch":
        return f"read a web page: {inp.get('url')}"
    if name == "AskUserQuestion":
        qs = [q.get("question", "") for q in inp.get("questions") or []]
        return "asked: " + " / ".join(qs)
    if name == "Artifact":
        return f"artifact page ({inp.get('action') or 'publish'}): `{rel(inp.get('file_path') or inp.get('url') or '')}`"
    if name == "SendMessage":
        return f"sent a message to the agent or session `{inp.get('to')}`"
    if name == "TaskStop":
        return "stopped a background task"
    if name == "Monitor":
        return f"watched: {(inp.get('description') or '').strip()}"
    return None  # Read, ToolSearch, ListAgents and the rest are counted, not listed


def demote_headings(text):
    out, fenced = [], False
    for line in text.split("\n"):
        if line.lstrip().startswith("```"):
            fenced = not fenced
        m = None if fenced else re.match(r"^(#{1,6})\s+(.*)$", line)
        out.append(f"**{m.group(2).strip()}**" if m else line)
    return "\n".join(out)


def clean_prompt(text):
    text = SYSTEM_REMINDER.sub("", text or "").strip()
    if not text or text.startswith(SKIP_PREFIXES):
        return None
    text = PASTED.sub(lambda m: "(pasted text)\n" + m.group(1), text)
    return text.strip() or None


def origin_kind(o):
    org = o.get("origin")
    if isinstance(org, dict):
        return org.get("kind")
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("out")
    ap.add_argument("--from", dest="start", default=None, help="UTC time, e.g. 2026-12-12T08:00:00Z")
    ap.add_argument("--title", default="AI conversation history")
    ap.add_argument("--who", default="User")
    ap.add_argument("--intro", default="")
    ap.add_argument("--redact", action="append", default=[], help="extra word or phrase to replace with [removed]")
    ap.add_argument("--drop-prompt", action="append", default=[], help="a prompt that contains this text is left out whole")
    args = ap.parse_args()

    start = when(args.start) if args.start else None
    extra = [(re.compile(re.escape(w), re.I), "[removed]") for w in args.redact if w]

    def keep(text):
        if text and any(d.lower() in text.lower() for d in args.drop_prompt):
            return "(pasted text, left out of this export)"
        return text

    events = []  # (time, kind, payload)
    models = collections.Counter()
    ask_ids = {}
    seen_prompts = set()

    with open(args.src, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                o = json.loads(line)
            except Exception:
                continue
            if o.get("isSidechain"):
                continue
            t = o.get("type")
            ts = when(o.get("timestamp") or "")

            if t == "system" and o.get("subtype") == "compact_boundary":
                events.append((ts, "compact", None))
                continue

            if t == "attachment":
                a = o.get("attachment") or {}
                if a.get("type") != "queued_command" or a.get("commandMode") != "prompt":
                    continue
                org = a.get("origin")
                if isinstance(org, dict) and org.get("kind") not in (None, "human"):
                    continue
                p = a.get("prompt")
                if isinstance(p, list):
                    p = " ".join(b.get("text", "") for b in p if isinstance(b, dict))
                text = keep(clean_prompt(p if isinstance(p, str) else ""))
                key = a.get("source_uuid") or text
                if text and key not in seen_prompts:
                    seen_prompts.add(key)
                    events.append((when(a.get("timestamp") or "") or ts, "user", text + "\n\n(sent while the assistant was working)"))
                continue

            if t == "user":
                if o.get("isMeta") or o.get("isCompactSummary") or o.get("isVisibleInTranscriptOnly"):
                    continue
                c = (o.get("message") or {}).get("content")
                if isinstance(c, list) and any(b.get("type") == "tool_result" for b in c):
                    tr = o.get("toolUseResult")
                    if isinstance(tr, dict) and isinstance(tr.get("answers"), dict) and tr["answers"]:
                        lines = [f"{q} -> {a}" for q, a in tr["answers"].items()]
                        events.append((ts, "user", "(answer to the assistant's question)\n" + "\n".join(lines)))
                    continue
                if origin_kind(o) not in (None, "human"):
                    continue
                if isinstance(c, list):
                    parts = []
                    for b in c:
                        if b.get("type") == "text":
                            parts.append(b.get("text", ""))
                        elif b.get("type") == "image":
                            parts.append("[image]")
                    c = "\n".join(parts)
                text = keep(clean_prompt(c or ""))
                if text and o.get("uuid") not in seen_prompts:
                    seen_prompts.add(o.get("uuid"))
                    events.append((ts, "user", text))
                continue

            if t == "assistant":
                m = o.get("message") or {}
                if m.get("model"):
                    models[m["model"]] += 1
                for b in m.get("content") or []:
                    if b.get("type") == "text" and (b.get("text") or "").strip():
                        events.append((ts, "text", b["text"].strip()))
                    elif b.get("type") == "tool_use":
                        events.append((ts, "step", (b.get("name"), step_line(b.get("name"), b.get("input")))))

    if start:
        events = [e for e in events if e[0] is None or e[0] >= start]

    # a prompt typed, interrupted and sent again in full: keep the full one
    cleaned = []
    for i, e in enumerate(events):
        if e[1] == "user":
            nxt = next((x for x in events[i + 1:i + 6] if x[1] == "user"), None)
            if nxt and nxt[2].startswith(e[2].split("\n\n(sent while")[0]) and e[0] and nxt[0] and (nxt[0] - e[0]).total_seconds() < 180:
                continue
        cleaned.append(e)
    events = cleaned

    out = [f"# {args.title}", ""]
    if args.intro:
        out += [args.intro, ""]
    n_user = sum(1 for e in events if e[1] == "user")
    n_text = sum(1 for e in events if e[1] == "text")
    n_step = sum(1 for e in events if e[1] == "step")
    first = next((e[0] for e in events if e[0]), None)
    last = next((e[0] for e in reversed(events) if e[0]), None)
    span = f"{first:%d %b %H:%M} to {last:%d %b %H:%M}" if first and last else ""
    out += [f"{span} (Bucharest time). {n_user} prompts, {n_text} replies, {n_step} steps.", ""]
    if models:
        out += ["Models that answered in this window: " + ", ".join(m for m, _ in models.most_common() if not m.startswith("<")) + ".", ""]

    day = None
    pending = []  # step lines waiting to be printed
    quiet = collections.Counter()
    speaker = None

    def flush():
        nonlocal pending, quiet
        if pending or quiet:
            if pending:
                out.extend(f"- {s}" for s in pending)
            if quiet:
                names = {"Read": "files read", "ToolSearch": "tool look-ups", "ListAgents": "agent list checks"}
                bits = [f"{n} {names.get(k, k)}" for k, n in quiet.items()]
                out.append(f"- (also: {', '.join(bits)})")
            out.append("")
        pending, quiet = [], collections.Counter()

    for ts, kind, payload in events:
        if ts and ts.date() != day:
            flush()
            day = ts.date()
            out += [f"## {ts:%A %d %B %Y}", ""]
            speaker = None
        stamp = f"{ts:%H:%M}" if ts else ""
        if kind == "compact":
            flush()
            out += ["*(The context filled up here. The session carried on from a summary of the earlier part.)*", ""]
            speaker = None
        elif kind == "user":
            flush()
            out += [f"### {args.who} · {stamp}", ""]
            out += ["> " + l if l else ">" for l in redact(payload, extra).split("\n")]
            out.append("")
            speaker = "user"
        elif kind == "step":
            if speaker != "assistant":
                out += [f"### Claude · {stamp}", ""]
                speaker = "assistant"
            name, line = payload
            if line:
                pending.append(redact(line, extra))
            else:
                quiet[name] += 1
        elif kind == "text":
            if speaker != "assistant":
                out += [f"### Claude · {stamp}", ""]
                speaker = "assistant"
            flush()
            out += [redact(demote_headings(payload), extra), ""]
    flush()

    with open(args.out, "w", encoding="utf-8") as f:
        f.write("\n".join(out).rstrip() + "\n")
    print(f"{args.out}: {n_user} prompts, {n_text} replies, {n_step} steps, {sum(len(l) + 1 for l in out)} bytes")


if __name__ == "__main__":
    sys.exit(main())
