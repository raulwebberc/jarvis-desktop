"""Jarvis's voice: ElevenLabs (if chosen in Settings) or Kokoro on this Mac, interruptible.

Runs on its own thread. ElevenLabs falls back to Kokoro if it fails (no internet, no credits);
Kokoro falls back to macOS `say` if it can't load.
"""

from __future__ import annotations

import contextlib
import difflib
import logging
import queue
import re
import subprocess
import threading
import time
from collections import deque
from collections.abc import Callable

import httpx
import numpy as np

log = logging.getLogger("jarvis.speech")

# Whisper language -> (Kokoro language code, voice)
VOICES: dict[str, tuple[str, str]] = {
    "en": ("b", "bm_george"),  # British English, male
    "es": ("e", "em_alex"),
    "fr": ("f", "ff_siwis"),
    "it": ("i", "im_nicola"),
    "pt": ("p", "pm_alex"),
}
SAY_VOICES = {"en": "Daniel", "es": "Jorge", "fr": "Thomas", "it": "Luca", "pt": "Luciana"}
RATE = 24000

Emit = Callable[[dict], None]


def clean_for_speech(text: str) -> str:
    """Strip markdown and symbols that sound silly read aloud."""
    t = re.sub(r"```.*?```", " ", text, flags=re.S)
    t = re.sub(r"`([^`]*)`", r"\1", t)
    t = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", t)
    t = re.sub(r"https?://\S+", "link", t)
    t = re.sub(r"[*_#>|~]+", "", t)
    t = re.sub(r"^\s*[-•]\s+", "", t, flags=re.M)
    t = re.sub(r"[\U0001F000-\U0001FAFF☀-➿]", "", t)
    return re.sub(r"\s+", " ", t).strip()


def sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?…])\s+|\n+", text)
    out, buf = [], ""
    for p in (x.strip() for x in parts):
        if not p:
            continue
        buf = f"{buf} {p}".strip()
        if len(buf) > 24:  # avoid tiny fragments with awkward pauses
            out.append(buf)
            buf = ""
    if buf:
        out.append(buf)
    return out


SPEED = 1.08  # a touch brisker than Kokoro's default pace
ECHO_TAIL_S = 0.6  # after the last sound leaves the speakers, the room still echoes briefly
ELEVEN_URL = "https://api.elevenlabs.io/v1/text-to-speech/{voice}/stream"
ELEVEN_MODEL = "eleven_flash_v2_5"  # fastest model; speaks English and Spanish
RECENT_S = 30  # remember what was said this long, to recognise it if the mic hears it back


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text.lower())


class Speaker:
    """Two threads: one turns sentences into audio, the other plays it.

    While one sentence plays the next is already being generated, and the audio
    device stays open between sentences, so there are no gaps.
    """

    def __init__(self, emit: Emit) -> None:
        self.emit = emit
        self.q: queue.Queue[tuple[int, str, str]] = queue.Queue()  # sentences to synthesize ("" = end)
        self.audio: queue.Queue[tuple[int, np.ndarray | None, str]] = queue.Queue(maxsize=8)  # None = end
        self.gen = 0  # bumped on stop(): anything queued from older generations is dropped
        self.inflight = 0  # sentences queued but not finished playing
        self.lock = threading.Lock()
        self.pipelines: dict[str, object] = {}
        self.kokoro_ok: bool | None = None
        self.say_proc: subprocess.Popen | None = None
        self.speaking = False
        self.last_audio = 0.0  # when the last sound will have left the speakers
        self.current = ""  # sentence being played right now
        self.name_until = 0.0  # until when Jarvis's own "Jarvis" may still be in the air
        self.recent: deque[tuple[float, str]] = deque(maxlen=60)  # (time, sentence) recently spoken
        self.http = httpx.Client(timeout=httpx.Timeout(10.0, read=30.0))
        self.eleven_pause_until = 0.0  # after a failure, use the local voice for a while
        self.eleven_error = ""
        self.prev_text = ""  # the sentence before, so ElevenLabs keeps the intonation flowing
        threading.Thread(target=self._synth_loop, name="speaker-synth", daemon=True).start()
        threading.Thread(target=self._play_loop, name="speaker-play", daemon=True).start()

    # ── public API (any thread) ─────────────────────────────────────────
    def preload(self) -> None:
        threading.Thread(target=self._pipeline, args=("en",), daemon=True).start()

    def say(self, text: str, lang: str = "en", end: bool = True) -> None:
        """Queue text to speak. Pass end=False when more text for the same reply will follow."""
        parts = sentences(clean_for_speech(text))
        if parts:
            with self.lock:
                self.inflight += len(parts)
            self._set_speaking(True)
        for part in parts:
            self.recent.append((time.time(), part))
            self.q.put((self.gen, part, lang))
        if end:
            self.end(lang)

    def end(self, lang: str = "en") -> None:
        """No more text for this reply."""
        self.q.put((self.gen, "", lang))

    def stop(self) -> None:
        self.gen += 1
        with self.lock:
            self.inflight = 0
        if self.say_proc and self.say_proc.poll() is None:
            self.say_proc.terminate()
        self._set_speaking(False)

    # ── echo awareness (used by the listener) ───────────────────────────
    def echo_until(self) -> float:
        """Until when the mic may still be hearing Jarvis's own voice."""
        if self.speaking:
            return time.time() + ECHO_TAIL_S
        return self.last_audio + ECHO_TAIL_S

    def saying_wake_word(self) -> bool:
        """True while a sentence with "Jarvis" in it is playing, and until its sound (and echo) is gone."""
        return time.time() < self.name_until

    def is_echo(self, heard: str) -> bool:
        """True if what the mic heard is mostly something Jarvis itself just said."""
        words = _words(heard)
        if not words:
            return False
        cutoff = time.time() - RECENT_S
        said = _words(" ".join(t for at, t in self.recent if at >= cutoff))
        if not said:
            return False
        m = difflib.SequenceMatcher(None, said, words, autojunk=False)
        matched = sum(b.size for b in m.get_matching_blocks())
        return matched / len(words) >= (0.6 if len(words) >= 4 else 1.0)

    # ── internals ───────────────────────────────────────────────────────
    def _pipeline(self, lang: str):
        code, _ = VOICES.get(lang, VOICES["en"])
        if code in self.pipelines:
            return self.pipelines[code]
        try:
            from kokoro import KPipeline

            self.pipelines[code] = KPipeline(lang_code=code, repo_id="hexgrad/Kokoro-82M")
            self.kokoro_ok = True
            return self.pipelines[code]
        except Exception as exc:  # noqa: BLE001
            log.warning("Kokoro unavailable (%s); using macOS say", exc)
            self.kokoro_ok = False
            return None

    def _set_speaking(self, on: bool) -> None:
        if on != self.speaking:
            self.speaking = on
            self.emit({"type": "speaking", "on": on})

    def _done_one(self, gen: int) -> None:
        if gen != self.gen:
            return
        with self.lock:
            self.inflight = max(0, self.inflight - 1)

    def _synth_loop(self) -> None:
        while True:
            gen, text, lang = self.q.get()
            if gen != self.gen:
                continue
            if not text:
                self.prev_text = ""
                self.audio.put((gen, None, ""))
                continue
            try:
                if self._eleven_voice() and self._eleven(text, gen):
                    pass
                elif (pipe := self._pipeline(lang)) is None:
                    self._say_fallback(text, lang, gen)
                else:
                    _, voice = VOICES.get(lang, VOICES["en"])
                    for _, _, audio in pipe(text, voice=voice, speed=SPEED):  # type: ignore[operator]
                        if gen != self.gen:
                            break
                        wav = audio.numpy() if hasattr(audio, "numpy") else np.asarray(audio)
                        self.audio.put((gen, wav.astype(np.float32), text))
            except Exception:  # noqa: BLE001
                log.exception("speech failed")
            # Marks the end of one sentence so the player can count it as done.
            self.audio.put((gen, np.zeros(0, dtype=np.float32), text))

    def _play_loop(self) -> None:
        import sounddevice as sd

        block = RATE // 20  # 50 ms
        out = None
        while True:
            try:
                gen, wav, said = self.audio.get(timeout=0.5)
            except queue.Empty:
                if out is not None and not self.speaking:
                    out.close()  # release the audio device when idle
                    out = None
                continue
            if gen != self.gen:
                continue
            if wav is None:  # end of a reply
                if self.inflight == 0:
                    self.current = ""
                    self._set_speaking(False)
                continue
            if wav.size == 0:  # end of a sentence
                self._done_one(gen)
                continue
            if out is None:
                out = self._open_output(sd, block)
                if out is None:
                    continue
            self.current = said
            for i in range(0, len(wav), block):
                if gen != self.gen:
                    break
                chunk = wav[i : i + block]
                try:
                    out.write(chunk.reshape(-1, 1))
                except Exception as exc:  # noqa: BLE001 - the device vanished mid-sentence: reopen next time
                    log.warning("audio output failed (%s); reopening the speaker", exc)
                    with contextlib.suppress(Exception):
                        out.close()
                    out = None
                    break
                self.last_audio = time.time() + float(out.latency or 0.1)  # sound still in the device buffer
                if "jarvis" in said.lower():
                    self.name_until = self.last_audio + ECHO_TAIL_S
                self.emit({"type": "level", "source": "tts", "value": float(min(1.0, np.sqrt(np.mean(chunk**2)) * 6))})

    def _open_output(self, sd, block: int):
        """Open the speaker, or None (logged) if macOS won't give it to us right now."""
        try:
            out = sd.OutputStream(samplerate=RATE, channels=1, dtype="float32", blocksize=block)
            out.start()
            return out
        except Exception as exc:  # noqa: BLE001 - never let the player thread die
            log.warning("couldn't open the speaker (%s)", exc)
            return None

    def _eleven_voice(self) -> str:
        """The ElevenLabs voice id to use, or "" for the local voice."""
        from .prefs import prefs

        t = prefs.get("tts") or {}
        if t.get("voice") != getattr(self, "_eleven_last", None):  # a new voice: try again right away
            self._eleven_last, self.eleven_pause_until = t.get("voice"), 0.0
        if t.get("engine") != "elevenlabs" or time.time() < self.eleven_pause_until:
            return ""
        from . import providers

        return t.get("voice", "") if providers.keys()["elevenlabs"] else ""

    def _eleven(self, text: str, gen: int) -> bool:
        """Stream one sentence from ElevenLabs into the player. False = it failed before any sound."""
        import os

        sent = False
        try:
            with self.http.stream("POST", ELEVEN_URL.format(voice=self._eleven_voice()), params={"output_format": f"pcm_{RATE}"},
                                  headers={"xi-api-key": os.environ.get("ELEVENLABS_API_KEY", "")},
                                  json={"text": text, "model_id": ELEVEN_MODEL, "previous_text": self.prev_text or None}) as r:
                if r.status_code != 200:
                    body = r.read().decode(errors="replace")[:300]
                    raise RuntimeError(f"ElevenLabs returned {r.status_code}: {body}")
                buf = b""
                for chunk in r.iter_bytes():
                    if gen != self.gen:
                        return True  # stopped: nothing more to play
                    buf += chunk
                    if len(buf) >= RATE // 5 * 2:  # ~0.2 s of 16-bit audio
                        n = len(buf) - len(buf) % 2
                        self.audio.put((gen, np.frombuffer(buf[:n], "<i2").astype(np.float32) / 32768, text))
                        buf, sent = buf[n:], True
                if len(buf) >= 2:
                    n = len(buf) - len(buf) % 2
                    self.audio.put((gen, np.frombuffer(buf[:n], "<i2").astype(np.float32) / 32768, text))
                    sent = True
            self.prev_text, self.eleven_error = text, ""
            return sent
        except Exception as exc:  # noqa: BLE001 - no internet, no credits, bad voice id…
            quota = "quota" in str(exc).lower() or " 401" in str(exc) or " 402" in str(exc)
            self.eleven_pause_until = time.time() + (600 if quota else 60)
            self.eleven_error = str(exc)[:200]
            log.warning("ElevenLabs failed, using the local voice for now: %s", exc)
            return sent

    def _say_fallback(self, text: str, lang: str, gen: int) -> None:
        self.say_proc = subprocess.Popen(["say", "-v", SAY_VOICES.get(lang, "Daniel"), text])
        while self.say_proc.poll() is None:
            if gen != self.gen:
                self.say_proc.terminate()
                break
            self.emit({"type": "level", "source": "tts", "value": 0.4})
            self.last_audio = time.time() + 0.2
            if "jarvis" in text.lower():
                self.name_until = self.last_audio + ECHO_TAIL_S
            threading.Event().wait(0.08)
