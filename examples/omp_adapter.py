"""Adapter that runs every interaction as a fresh headless `omp` session with only one MCP server's tools.

The agent client is `omp -p ... --mode json`. Built-in tools (bash, read, write, web search) are switched off by
listing only MCP tool names in `--tools`, so the agent has nothing but the document system's own tools.
Everything except the MCP server, the tool lists and the work-location sentence is identical across systems.

Options (run.json "options"):
    server        MCP server name known to omp (`omp --only-mcp <server>`), e.g. "notion"
    read_tools    MCP tool names the agent may use to read and search (all phases)
    write_tools   MCP tool names that are added for ingestion and A tasks
    location      where the agent must work, as plain text (a folder, page or slug prefix dedicated to this run)
    model         default "anthropic/claude-haiku-5-5"
    thinking      default "low"
    max_cost_usd  per conversation, default 0.5
    max_time_s    per conversation, default 900
    settle_s      seconds freeze() waits after a wave so background indexing can finish, default 20

`freeze`, `verify_checkpoint`, `restore` and `snapshot` depend on how the system can be read back. By default `freeze`
only waits, and `snapshot` and `restore` raise NotImplementedError (A tasks are then recorded as unsupported).
Subclass this class and override `checkpoint_identity`, `restore` and `snapshot` for a system you can read.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import time
from pathlib import Path

from harness.adapter import InteractionRecord

SYSTEM_PROMPT = (
    "당신은 사용자의 문서 저장소를 MCP 도구로 다루는 어시스턴트입니다. 제공된 도구만 사용하세요.\n"
    "작업 위치: {location}\n"
    "문서를 만들거나 찾거나 읽거나 고칠 때는 이 위치 안에서만 하세요. 이 위치 밖의 항목은 읽지도 고치지도 마세요.\n"
    "요청받은 일만 하세요. 요청에 없는 문서를 만들거나 지우지 마세요."
)
REQUIRED = ("server", "read_tools", "write_tools", "location")


def _text(blocks) -> str:
    if isinstance(blocks, str):
        return blocks
    return "".join(b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text")


def convert_messages(raw: list[dict], system_prompt: str) -> list[dict]:
    """omp's recorded messages in the harness's record format; usage is the API-reported usage."""
    out = [{"role": "system", "content": system_prompt}]
    for m in raw:
        role = m.get("role")
        if role == "user":
            out.append({"role": "user", "content": _text(m["content"])})
        elif role == "assistant":
            u = m.get("usage") or {}
            calls = [
                {"id": b.get("id"), "name": b.get("name"), "arguments": b.get("arguments", b.get("input"))}
                for b in m["content"] if isinstance(b, dict) and b.get("type") in ("toolCall", "tool_use", "toolUse")
            ]
            msg = {
                "role": "assistant",
                "content": _text(m["content"]),
                "usage": {
                    "input_tokens": int(u.get("input", 0)) + int(u.get("cacheRead", 0)) + int(u.get("cacheWrite", 0)),
                    "output_tokens": int(u.get("output", 0)),
                },
                "provider_usage": u,
            }
            if calls:
                msg["tool_calls"] = calls
            out.append(msg)
        elif role in ("toolResult", "tool"):
            out.append({
                "role": "tool",
                "name": m.get("toolName") or m.get("name"),
                "tool_call_id": m.get("toolCallId") or m.get("tool_call_id"),
                "is_error": bool(m.get("isError", False)),
                "content": _text(m.get("content", "")),
            })
    return out


class OmpAdapter:
    def __init__(self, options: dict, work_dir: Path):
        missing = [k for k in REQUIRED if k not in options]
        if missing:
            raise ValueError(f"options missing: {missing}")
        self.o = {"model": "anthropic/claude-haiku-5-5", "thinking": "low", "max_cost_usd": 0.5, "max_time_s": 900,
                  "settle_s": 20, "omp": shutil.which("omp") or "omp", **options}
        self.work_dir = work_dir
        self.cwd = work_dir / "agent_cwd"  # an empty directory: the agent has no files to look at
        self.cwd.mkdir(parents=True, exist_ok=True)
        self.usage_log = work_dir / "omp_usage.jsonl"
        # omp compacts long conversations, which rewrites the recorded history; a benchmark record must stay append-only.
        self.overlay = work_dir / "omp_overlay.yml"
        self.overlay.write_text("compaction:\n  enabled: false\n  asyncEnabled: false\n", encoding="utf-8")

    # -- identity and command
    def identity(self) -> dict:
        version = subprocess.run([self.o["omp"], "--version"], capture_output=True, text=True, timeout=30).stdout.strip()
        return {"agent": "omp", "omp_version": version, **{k: self.o[k] for k in
                ("server", "model", "thinking", "read_tools", "write_tools", "location", "max_cost_usd", "max_time_s")}}

    def system_prompt(self) -> str:
        return SYSTEM_PROMPT.format(location=self.o["location"])

    def tools_for(self, phase: str) -> list[str]:
        return list(self.o["read_tools"]) + ([] if phase == "questions" else list(self.o["write_tools"]))

    def command(self, request) -> list[str]:
        return [
            self.o["omp"], "-p", request.message, "--model", self.o["model"], "--thinking", self.o["thinking"],
            "--no-session", "--only-mcp", self.o["server"], "--tools", ",".join(self.tools_for(request.phase)),
            "--system-prompt", self.system_prompt(), "--no-context-files", "--no-skills", "--no-rules",
            "--no-extensions", "--no-lsp", "--auto-approve", "--mode", "json", "--config", str(self.overlay),
            "--max-cost", str(self.o["max_cost_usd"]), "--max-time", str(self.o["max_time_s"]),
        ]

    # -- one conversation
    def run_interaction(self, request) -> InteractionRecord:
        started = time.monotonic()
        proc = subprocess.run(self.command(request), capture_output=True, text=True, cwd=self.cwd,
                              timeout=self.o["max_time_s"] + 120)
        duration = (time.monotonic() - started) * 1000
        events = []
        for line in proc.stdout.splitlines():
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        ends = [e for e in events if e.get("type") == "agent_end"]
        if not ends:
            raise RuntimeError(f"omp produced no agent_end (exit {proc.returncode}): {proc.stderr[-500:]}")
        raw = ends[-1]["messages"]
        messages = convert_messages(raw, self.system_prompt())
        cost = sum(((m.get("usage") or {}).get("cost") or {}).get("total", 0.0) for m in raw if m.get("role") == "assistant")
        with self.usage_log.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"phase": request.phase, "id": request.interaction_id, "cost_usd": cost, "exit": proc.returncode}) + "\n")
        settings = {"model": self.o["model"], "thinking": self.o["thinking"], "server": self.o["server"],
                    "read_tools": self.o["read_tools"], "write_tools": self.o["write_tools"]}
        return InteractionRecord(settings, messages, duration, [{"exit_code": proc.returncode}])

    # -- state hooks (override for a system you can read back)
    def checkpoint_identity(self) -> dict:
        return {}

    def freeze(self, label: str) -> dict:
        time.sleep(self.o["settle_s"])
        return {"label": label, **self.checkpoint_identity()}

    def verify_checkpoint(self, label: str, checkpoint: dict) -> None:
        now = {"label": label, **self.checkpoint_identity()}
        if now != checkpoint:
            raise ValueError(f"checkpoint {label} changed: {checkpoint} -> {now}")

    def restore(self, label: str, checkpoint: dict) -> None:
        raise NotImplementedError

    def snapshot(self):
        raise NotImplementedError

    def total_cost_usd(self, phase: str) -> float:
        wanted = {"ingestion"} if phase == "ingestion" else {"questions", "tasks"}
        if not self.usage_log.exists():
            return 0.0
        rows = [json.loads(line) for line in self.usage_log.read_text(encoding="utf-8").splitlines() if line.strip()]
        return float(sum(r["cost_usd"] for r in rows if r["phase"] in wanted))
