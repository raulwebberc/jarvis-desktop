"""The 'brain': streams replies from the local model and runs its tool calls.

Phase 4 swaps this for Agno agents; the event shape stays the same.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import datetime
from typing import Any

import httpx

from .config import SYSTEM_PROMPT, settings

Event = dict[str, Any]
ToolRunner = Callable[[str, dict[str, Any]], Awaitable[str]]
MAX_STEPS = 8

# Phrases that claim something was done. If the model says these without calling a
# tool, its text is withdrawn and it is asked to actually act (or rephrase).
CLAIM = re.compile(
    r"\b(added|opened|closed|moved|arranged|started|created|saved|loaded|undone|undid|removed|deleted|"
    r"marked|completed|launched|ran|set (?:a|the|up)|restored|changed|updated|switched|turned (?:on|off)|muted|unmuted|"
    r"enabled|disabled|reset|scheduled|cancel+ed|sent|adjusted|renamed|activated)\b", re.I)
# Phrases that promise more work the model then never does.
FUTURE = re.compile(r"\b(now (?:adding|opening|creating|setting|moving)|I(?:'ll| will) now|let me (?:add|open|create|set))\b", re.I)
# Promises to do a task ("I'll research that", "let me look it up", "searching now"). Only a problem
# when no tool ran this turn: then nothing will actually happen.
_VERBS = (r"(?:research|search|look|check|find|dig|investigate|start|kick|launch|run|open|add|create|set|"
          r"schedule|remind|ask|send|get|fetch|pull|put|save|write|note|make|play|switch|turn|show|do)")
PROMISE = re.compile(
    r"\b(?:I(?:'ll| will|'m going to| am going to)|let me|I'm (?:now )?(?:going to )?)\s+(?:now\s+|go ahead and\s+|quickly\s+|just\s+)?" + _VERBS
    + r"|\b(?:I'm|I am) (?:now )?(?:researching|searching|looking (?:into|up)|starting|kicking off|checking|running|opening|setting up)"
    + r"|\b(?:researching|searching|looking (?:it|that|this) up|on it|working on it)(?: now)?[.!…]",
    re.I)
_SENTENCE_END = re.compile(r"[.!?…\n]")
_OFFER = re.compile(r"\b(?:want me to|would you like|should I|shall I|do you want|if you(?:'d)? like|if you want|I can|I could)\b", re.I)


def asserts(rx: re.Pattern, text: str) -> bool:
    """True if `rx` matches inside a statement. Questions and offers ("Want me to look it up?",
    "I can set up a reminder if you like") aren't claims or promises."""
    for m in rx.finditer(text):
        start = max((x.end() for x in _SENTENCE_END.finditer(text, 0, m.start())), default=0)
        end_m = _SENTENCE_END.search(text, m.end())
        sentence = text[start:end_m.end() if end_m else len(text)]
        if sentence.rstrip().endswith("?") or _OFFER.search(sentence):
            continue
        return True
    return False


NUDGE = ("[system check] Your last reply described actions, but you did not call any tools, so nothing "
         "happened. If the user asked for actions, call the needed tools now (all of them). "
         "If not, answer again without claiming to have done anything. Don't mention this check or apologise.")


class Brain:
    def __init__(self) -> None:
        self.client = httpx.AsyncClient(base_url=settings.ollama_url, timeout=httpx.Timeout(10.0, read=300.0))
        self.last_tps: float = 0.0

    async def close(self) -> None:
        await self.client.aclose()

    async def ollama_up(self) -> bool:
        try:
            r = await self.client.get("/api/version", timeout=2.0)
            return r.status_code == 200
        except httpx.HTTPError:
            return False

    async def warm_up(self) -> None:
        """Load the model into memory so the first reply is fast."""
        try:
            await self.client.post("/api/generate", json={"model": settings.model, "keep_alive": "30m"}, timeout=120.0)
        except httpx.HTTPError:
            pass

    async def unload(self) -> None:
        """Drop the local model from memory (frees about 8 GB)."""
        try:
            await self.client.post("/api/generate", json={"model": settings.model, "keep_alive": 0}, timeout=10.0)
        except httpx.HTTPError:
            pass

    def is_local(self) -> bool:
        return self.provider().name == "local"

    async def match_brain(self) -> None:
        """Keep the local model loaded only while it is the brain; a cloud brain doesn't need it."""
        await (self.warm_up() if self.is_local() else self.unload())

    async def loaded_models(self) -> list[dict[str, Any]]:
        try:
            r = await self.client.get("/api/ps", timeout=2.0)
            return r.json().get("models", [])
        except (httpx.HTTPError, ValueError):
            return []

    def provider(self):
        """The brain chosen in settings: local (Ollama), Claude or OpenAI."""
        from . import providers
        from .prefs import prefs

        b = prefs.get("brain") or {}
        kind, model = b.get("provider", "local"), b.get("model") or ""
        have = providers.keys()
        if kind == "claude" and have["anthropic"]:
            return providers.Claude(model or providers.CLAUDE_DEFAULT, b.get("effort") or "low")
        if kind == "openai" and have["openai"] and model:
            return providers.OpenAI(model)
        return providers.Ollama(self.client, settings.model)

    def model_label(self) -> str:
        p = self.provider()
        return getattr(p, "model", settings.model)

    async def chat(self, history: list[dict], context: str = "", tools: list[dict] | None = None,
                   run_tool: ToolRunner | None = None) -> AsyncIterator[Event]:
        """Yield delta / tool / done events. Runs tool calls until the model answers."""
        now = datetime.now().strftime("%A %d %B %Y, %H:%M")
        from .prefs import behavior

        mine = behavior()
        mine = ("\n\nThe user's own preferences (follow them closely; they never override approvals, safety or "
                f"honesty about what you did):\n{mine}") if mine else ""
        system = f"{SYSTEM_PROMPT}{mine}\n\nCurrent time: {now} (ISO {datetime.now().isoformat(timespec='minutes')}).\n\n{context}".strip()
        messages = list(history)
        native: dict[int, Any] = {}  # this turn's raw replies (Claude), sent back unchanged
        brain = self.provider()
        started = time.perf_counter()
        first_token_ms: float | None = None
        tokens, tps = 0, None

        any_tool = False
        nudged = False
        for _step in range(MAX_STEPS):
            end: dict[str, Any] = {}
            async for kind, data in brain.turn(system, messages, tools, native):
                if kind == "delta":
                    if first_token_ms is None:
                        first_token_ms = (time.perf_counter() - started) * 1000
                    yield {"type": "delta", "text": data}
                else:
                    end = data
            reply, calls = end.get("text", ""), end.get("calls", [])
            tokens += end.get("tokens") or 0
            tps = end.get("tps") or tps
            if not calls or not run_tool:
                # Honesty guard: the reply claims an action but no tool ran this turn.
                if run_tool and not nudged and ((not any_tool and (asserts(CLAIM, reply) or asserts(PROMISE, reply))) or asserts(FUTURE, reply)):
                    nudged = True
                    yield {"type": "retract"}
                    messages.append({"role": "assistant", "content": reply})
                    messages.append({"role": "user", "content": NUDGE})
                    continue
                trail = {"role": "assistant", "content": reply}
                messages.append(trail)
                yield {"type": "trail", "message": trail}
                break
            any_tool = True
            trail = {"role": "assistant", "content": reply,
                     "tool_calls": [{"id": c["id"], "function": {"name": c["name"], "arguments": c["args"]}} for c in calls]}
            if end.get("native") is not None:
                native[len(messages)] = end["native"]
            messages.append(trail)
            yield {"type": "trail", "message": trail}
            for call in calls:
                name, args = call["name"], call["args"]
                yield {"type": "tool", "name": name, "args": args, "status": "running"}
                try:
                    result, ok = await run_tool(name, args), True
                except Exception as exc:  # noqa: BLE001 - errors go back to the model
                    result, ok = f"Error: {exc}", False
                yield {"type": "tool", "name": name, "args": args, "status": "done" if ok else "error", "result": result}
                tool_msg = {"role": "tool", "tool_name": name, "tool_call_id": call["id"], "content": result}
                messages.append(tool_msg)
                yield {"type": "trail", "message": tool_msg}
            if reply.strip():
                yield {"type": "delta", "text": "\n\n"}

        total_s = time.perf_counter() - started
        self.last_tps = tps if tps else (round(tokens / total_s, 1) if tokens and total_s else 0.0)
        yield {"type": "done", "stats": {
            "tokens": tokens, "tps": self.last_tps, "first_token_ms": round(first_token_ms or 0),
            "total_ms": round(total_s * 1000), "model": getattr(brain, "model", settings.model), "provider": brain.name}}
