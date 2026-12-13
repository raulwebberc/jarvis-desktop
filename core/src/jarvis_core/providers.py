"""Which AI runs Jarvis's brain: the local model (Ollama), Claude (Anthropic API) or OpenAI.

Jarvis keeps one conversation format (Ollama-style dicts); each provider converts it to its own API
shape and streams back text deltas and tool calls. Tools, the honesty check, approvals and voice work
the same whichever brain is active.

API keys live in ~/JARVIS/.env (ANTHROPIC_API_KEY, OPENAI_API_KEY) and are never sent anywhere else.
"""

from __future__ import annotations

import json
import os
import re
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx

from .config import ROOT, _load_dotenv, settings

Event = tuple[str, Any]  # ("delta", text) | ("end", {"text", "calls", "tokens", "native"})

CLAUDE_MODELS = [  # (id, label)
    ("claude-opus-5-5", "Claude Opus 5.5"),
    ("claude-sonnet-5-5", "Claude Sonnet 5.5"),
    ("claude-haiku-5-5", "Claude Haiku 5.5"),
]
CLAUDE_DEFAULT = "claude-opus-5-5"
# Server-side refusal fallbacks exist for these (not Haiku).
CLAUDE_FALLBACKS = {"claude-opus-5-5", "claude-sonnet-5-5"}
MAX_TOKENS = 16000


def keys() -> dict[str, bool]:
    """Which cloud providers have an API key (re-reads .env, so a key added later is picked up)."""
    _load_dotenv(ROOT / ".env")
    return {"anthropic": bool(os.environ.get("ANTHROPIC_API_KEY")), "openai": bool(os.environ.get("OPENAI_API_KEY")),
            "elevenlabs": bool(os.environ.get("ELEVENLABS_API_KEY"))}


def _args(a: Any) -> dict:
    if isinstance(a, dict):
        return a
    try:
        return json.loads(a or "{}")
    except ValueError:
        return {}


class _Ids:
    """Older history (from the local model) has no tool-call ids; make up matching ones."""

    def __init__(self) -> None:
        self.pending: list[str] = []
        self.n = 0

    def call(self, c: dict) -> str:
        cid = c.get("id") or f"call_{self.n}"
        self.n += 1
        self.pending.append(cid)
        return cid

    def result(self, m: dict) -> str:
        if m.get("tool_call_id"):
            if m["tool_call_id"] in self.pending:
                self.pending.remove(m["tool_call_id"])
            return m["tool_call_id"]
        return self.pending.pop(0) if self.pending else f"call_orphan_{self.n}"


# ── local model (Ollama) ─────────────────────────────────────────────────────
class Ollama:
    name = "local"

    def __init__(self, client: httpx.AsyncClient, model: str) -> None:
        self.client, self.model = client, model

    async def turn(self, system: str, messages: list[dict], tools: list[dict] | None, native: dict) -> AsyncIterator[Event]:
        msgs = [{"role": "system", "content": system}] + [
            {k: v for k, v in m.items() if k in ("role", "content", "tool_calls", "tool_name")} for m in messages]
        payload: dict[str, Any] = {"model": self.model, "stream": True, "think": settings.think, "keep_alive": "30m", "messages": msgs}
        if tools:
            payload["tools"] = tools
        text, calls, tokens, eval_ns = [], [], 0, 0
        async with self.client.stream("POST", "/api/chat", json=payload) as resp:
            if resp.status_code != 200:
                body = (await resp.aread()).decode(errors="replace")[:300]
                raise RuntimeError(f"Ollama returned {resp.status_code}: {body}")
            async for line in resp.aiter_lines():
                if not line:
                    continue
                chunk = json.loads(line)
                if "error" in chunk:
                    raise RuntimeError(chunk["error"])
                msg = chunk.get("message") or {}
                if msg.get("content"):
                    text.append(msg["content"])
                    yield ("delta", msg["content"])
                for c in msg.get("tool_calls") or []:
                    fn = c.get("function", {})
                    calls.append({"id": f"call_{len(calls)}_{int(time.time() * 1000) % 100000}", "name": fn.get("name", ""),
                                  "args": _args(fn.get("arguments"))})
                if chunk.get("done"):
                    tokens += chunk.get("eval_count") or 0
                    eval_ns += chunk.get("eval_duration") or 0
        yield ("end", {"text": "".join(text), "calls": calls, "tokens": tokens,
                       "tps": round(tokens / (eval_ns / 1e9), 1) if eval_ns else None})


# ── Claude (Anthropic API) ───────────────────────────────────────────────────
class Claude:
    name = "claude"

    def __init__(self, model: str, effort: str = "low") -> None:
        import anthropic

        self.model, self.effort = model, effort
        self.client = anthropic.AsyncAnthropic()  # reads ANTHROPIC_API_KEY

    @staticmethod
    def tools(tools: list[dict] | None) -> list[dict]:
        out = [{"name": t["function"]["name"], "description": t["function"].get("description", ""),
                 "input_schema": t["function"].get("parameters") or {"type": "object", "properties": {}}} for t in tools or []]
        if out:  # tools come first in the request and never change: cache them
            out[-1] = {**out[-1], "cache_control": {"type": "ephemeral"}}
        return out

    def convert(self, messages: list[dict], native: dict) -> list[dict]:
        ids, out = _Ids(), []
        for i, m in enumerate(messages):
            role = m["role"]
            if role == "user":
                out.append({"role": "user", "content": m.get("content") or "…"})
            elif role == "assistant":
                if i in native:  # this turn's own reply: send it back exactly (keeps its thinking blocks valid)
                    for c in m.get("tool_calls") or []:
                        ids.call(c)
                    out.append({"role": "assistant", "content": native[i]})
                    continue
                blocks: list[dict] = []
                if (m.get("content") or "").strip():
                    blocks.append({"type": "text", "text": m["content"]})
                for c in m.get("tool_calls") or []:
                    fn = c.get("function", c)
                    blocks.append({"type": "tool_use", "id": ids.call(c), "name": fn.get("name", ""), "input": _args(fn.get("arguments", c.get("args")))})
                out.append({"role": "assistant", "content": blocks or [{"type": "text", "text": "…"}]})
            elif role == "tool":
                block = {"type": "tool_result", "tool_use_id": ids.result(m), "content": str(m.get("content", ""))}
                if out and out[-1]["role"] == "user" and isinstance(out[-1]["content"], list) and \
                        all(b.get("type") == "tool_result" for b in out[-1]["content"]):
                    out[-1]["content"].append(block)  # all results of one step go in one message
                else:
                    out.append({"role": "user", "content": [block]})
        return out

    async def turn(self, system: str, messages: list[dict], tools: list[dict] | None, native: dict) -> AsyncIterator[Event]:
        kwargs: dict[str, Any] = dict(model=self.model, max_tokens=MAX_TOKENS, system=system,
                                      messages=self.convert(messages, native), output_config={"effort": self.effort})
        if tools:
            kwargs["tools"] = self.tools(tools)
        api = self.client.messages
        if self.model in CLAUDE_FALLBACKS:  # a refused request is retried on a suitable model, server-side
            api = self.client.beta.messages
            kwargs.update(betas=["server-side-fallback-2026-07-01"], fallbacks="default")
        text = []
        async with api.stream(**kwargs) as stream:
            async for event in stream:
                if event.type == "text":
                    text.append(event.text)
                    yield ("delta", event.text)
            msg = await stream.get_final_message()
        if msg.stop_reason == "refusal":
            note = "I can't help with that one."
            text.append(note)
            yield ("delta", note)
        calls = [{"id": b.id, "name": b.name, "args": b.input if isinstance(b.input, dict) else {}}
                 for b in msg.content if b.type == "tool_use"]
        if msg.stop_reason == "max_tokens":
            calls = []  # a cut-off tool call may be incomplete: don't run it
        yield ("end", {"text": "".join(text), "calls": calls, "tokens": msg.usage.output_tokens,
                       "native": [b.model_dump(exclude_none=True) for b in msg.content]})


# ── OpenAI ───────────────────────────────────────────────────────────────────
class OpenAI:
    name = "openai"

    def __init__(self, model: str) -> None:
        import openai

        self.model = model
        self.client = openai.AsyncOpenAI()  # reads OPENAI_API_KEY

    def convert(self, system: str, messages: list[dict]) -> list[dict]:
        ids, out = _Ids(), [{"role": "system", "content": system}]
        for m in messages:
            if m["role"] == "user":
                out.append({"role": "user", "content": m.get("content") or ""})
            elif m["role"] == "assistant":
                msg: dict[str, Any] = {"role": "assistant", "content": m.get("content") or None}
                calls = m.get("tool_calls") or []
                if calls:
                    msg["tool_calls"] = [{"id": ids.call(c), "type": "function", "function": {
                        "name": c.get("function", c).get("name", ""),
                        "arguments": json.dumps(_args(c.get("function", {}).get("arguments", c.get("args"))))}} for c in calls]
                if msg["content"] is None and not calls:
                    msg["content"] = "…"
                out.append(msg)
            elif m["role"] == "tool":
                out.append({"role": "tool", "tool_call_id": ids.result(m), "content": str(m.get("content", ""))})
        return out

    async def turn(self, system: str, messages: list[dict], tools: list[dict] | None, native: dict) -> AsyncIterator[Event]:
        kwargs: dict[str, Any] = dict(model=self.model, messages=self.convert(system, messages), stream=True,
                                      stream_options={"include_usage": True})
        if tools:
            kwargs["tools"] = tools
        text, parts, tokens = [], {}, 0
        stream = await self.client.chat.completions.create(**kwargs)
        async for chunk in stream:
            if chunk.usage:
                tokens = chunk.usage.completion_tokens or 0
            if not chunk.choices:
                continue
            d = chunk.choices[0].delta
            if d.content:
                text.append(d.content)
                yield ("delta", d.content)
            for tc in d.tool_calls or []:
                p = parts.setdefault(tc.index, {"id": "", "name": "", "args": ""})
                p["id"] = tc.id or p["id"]
                if tc.function:
                    p["name"] += tc.function.name or ""
                    p["args"] += tc.function.arguments or ""
        calls = [{"id": p["id"] or f"call_{i}", "name": p["name"], "args": _args(p["args"])} for i, p in sorted(parts.items())]
        yield ("end", {"text": "".join(text), "calls": calls, "tokens": tokens})


_OPENAI_SKIP = re.compile(r"audio|realtime|tts|transcribe|image|embedding|search|instruct|moderation|whisper|dall|codex|computer", re.I)


async def openai_models() -> list[str]:
    """Chat models your OpenAI key can use, newest-looking first."""
    if not keys()["openai"]:
        return []
    import openai

    page = await openai.AsyncOpenAI().models.list()
    ids = [m.id for m in page.data if re.match(r"^(gpt-|o\d|chatgpt-)", m.id) and not _OPENAI_SKIP.search(m.id)
           and not re.search(r"-\d{4}-\d{2}-\d{2}$", m.id)]  # skip dated snapshots

    def rank(mid: str) -> tuple:
        nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", mid)[:1]] or [0.0]
        small = bool(re.search(r"mini|nano", mid))
        return (not mid.startswith("gpt-"), -nums[0], small, len(mid))

    return sorted(set(ids), key=rank)
