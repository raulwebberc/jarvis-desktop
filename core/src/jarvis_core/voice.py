"""Listening: microphone -> "Hey Jarvis" wake word -> record until you stop talking -> Whisper.

Everything runs on this Mac. Audio is never saved or sent anywhere.
"""

from __future__ import annotations

import logging
import queue
import re
import threading
import time
from collections import deque
from collections.abc import Callable

import numpy as np

log = logging.getLogger("jarvis.voice")

RATE = 16000
FRAME = 1280  # 80 ms, what the wake-word model expects
WAKE_THRESHOLD = 0.5
WAKE_THRESHOLD_SPEAKING = 0.85  # much stricter while Jarvis talks, so it doesn't wake itself
WAKE_HITS_SPEAKING = 2  # ...and it must be heard in 2 frames in a row
MAX_SETTLE_S = 1.2  # longest we wait for Jarvis's voice to fade before recording you
END_SILENCE_S = 1.8  # default pause before Jarvis stops listening (settable: Listener.end_silence)
NO_SPEECH_TIMEOUT_S = 5.0
MAX_RECORD_S = 45.0
LANGUAGES = ("en", "es")  # what you speak; anything else Whisper guesses is re-checked as one of these
WHISPER_MODEL = "small"

Emit = Callable[[dict], None]
OnText = Callable[[str, str], None]  # (text, language)

# Common Whisper outputs on near-silence.
HALLUCINATIONS = {"", "you", "thank you.", "thanks for watching!", "thank you for watching.", "bye.", ".", "okay."}


class Listener:
    def __init__(self, emit: Emit, on_text: OnText, is_speaking: Callable[[], bool], on_barge_in: Callable[[], None],
                 echo_until: Callable[[], float] = lambda: 0.0, is_echo: Callable[[str], bool] = lambda t: False,
                 saying_wake_word: Callable[[], bool] = lambda: False) -> None:
        self.emit, self.on_text, self.is_speaking, self.on_barge_in = emit, on_text, is_speaking, on_barge_in
        # Echo guard: the mic hears the speakers, so Jarvis must not mistake its own voice for yours.
        self.echo_until, self.is_echo, self.saying_wake_word = echo_until, is_echo, saying_wake_word
        self.state = "loading"  # loading | ready | listening | transcribing | off | error
        self.wake_enabled = True
        self.error: str | None = None
        self.frames: queue.Queue[np.ndarray] = queue.Queue(maxsize=400)
        self.stream = None
        self.whisper = None
        self.oww = None
        self._manual: str | None = None  # "listen" | "stop" | "cancel" requests from the app
        self._noise = deque(maxlen=60)  # recent idle loudness, ~5 s
        self.end_silence = END_SILENCE_S

    # ── public API ──────────────────────────────────────────────────────
    def start(self) -> None:
        threading.Thread(target=self._boot, name="listener", daemon=True).start()

    def listen(self) -> None:
        self._manual = "listen"

    def stop(self) -> None:
        self._manual = "stop"

    def cancel(self) -> None:
        self._manual = "cancel"

    def set_wake(self, on: bool) -> None:
        self.wake_enabled = on
        self._publish()

    # ── internals ───────────────────────────────────────────────────────
    def _publish(self) -> None:
        self.emit({"type": "voice", "state": self.state, "wake": self.wake_enabled, "error": self.error})

    def _set(self, state: str) -> None:
        if state != self.state:
            self.state = state
            self._publish()

    def _boot(self) -> None:
        self._publish()
        try:
            import openwakeword
            from faster_whisper import WhisperModel
            from openwakeword.model import Model

            self.oww = Model(wakeword_model_paths=[openwakeword.models["hey_jarvis"]["model_path"]])
            self.whisper = WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8")
        except Exception as exc:  # noqa: BLE001
            log.exception("voice models failed to load")
            self.error = f"Voice models failed to load: {exc}"
            self._set("error")
            return
        try:
            import sounddevice as sd

            self.stream = sd.InputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=FRAME,
                                         callback=self._on_audio)
            self.stream.start()
        except Exception as exc:  # noqa: BLE001
            log.exception("microphone unavailable")
            self.error = ("Microphone unavailable. Allow microphone access for the app that launched "
                          f"Jarvis Core (System Settings > Privacy & Security > Microphone). ({exc})")
            self._set("error")
            return
        self.error = None
        self._set("ready")
        self._loop()

    def _on_audio(self, indata, frames, t, status) -> None:  # audio thread: keep it tiny
        try:
            self.frames.put_nowait(indata[:, 0].copy())
        except queue.Full:
            pass

    def _level(self, frame: np.ndarray) -> float:
        return float(np.sqrt(np.mean((frame.astype(np.float32) / 32768) ** 2)))

    def _settle(self) -> None:
        """Before recording you: wait for Jarvis's own voice (and the room's echo of it) to fade,
        throwing that audio away, so it isn't transcribed as if you said it."""
        deadline = time.time() + MAX_SETTLE_S
        while time.time() < min(self.echo_until(), deadline):
            time.sleep(0.03)
        while not self.frames.empty():
            self.frames.get_nowait()
        if self.oww is not None:
            self.oww.reset()

    def _loop(self) -> None:
        last_level_emit = 0.0
        cooldown_until = 0.0
        hits = 0
        was_echo = False
        while True:
            frame = self.frames.get()
            manual, self._manual = self._manual, None
            if manual == "listen" and self.state == "ready":
                self._settle()
                self._record(first=None)
                continue

            rms = self._level(frame)
            now = time.time()
            echo = self.is_speaking() or now < self.echo_until()
            if not echo:
                self._noise.append(rms)  # Jarvis's voice isn't "background noise"
            if was_echo and not echo and self.oww is not None:
                self.oww.reset()  # forget audio of Jarvis's own voice
            was_echo = echo
            if now - last_level_emit > 0.1:
                last_level_emit = now
                self.emit({"type": "level", "source": "mic", "value": min(1.0, rms * 12)})

            if not self.wake_enabled or now < cooldown_until or self.oww is None:
                continue
            score = max(self.oww.predict(frame).values())
            if echo:
                # While Jarvis talks: stricter, two frames in a row, and never while it says "Jarvis" itself.
                hits = hits + 1 if score >= WAKE_THRESHOLD_SPEAKING and not self.saying_wake_word() else 0
                triggered = hits >= WAKE_HITS_SPEAKING
            else:
                triggered = score >= WAKE_THRESHOLD
            if triggered:
                log.info("wake word (%.2f)%s", score, " over Jarvis's voice" if echo else "")
                hits = 0
                self.oww.reset()
                cooldown_until = now + 1.5
                if self.is_speaking():
                    self.on_barge_in()
                if echo:
                    self._settle()
                self._record(first=None)

    def _record(self, first: np.ndarray | None) -> None:
        """Capture one utterance, ending after a pause, then transcribe it."""
        self._set("listening")
        floor = float(np.median(self._noise)) if self._noise else 0.005
        start_thr = max(0.012, floor * 3.0)
        stop_thr = max(0.008, floor * 2.0)
        audio: list[np.ndarray] = [first] if first is not None else []
        began = time.time()
        heard_speech = False
        silence = 0.0
        last_emit = 0.0
        while True:
            try:
                frame = self.frames.get(timeout=1.0)
            except queue.Empty:
                continue
            manual, self._manual = self._manual, None
            if manual == "cancel":
                self._set("ready")
                return
            now = time.time()
            if self.is_speaking():  # e.g. a reminder is spoken while you talk: don't record Jarvis
                rms = stop_thr  # neutral: neither speech nor silence
            else:
                audio.append(frame)
                rms = self._level(frame)
            if now - last_emit > 0.06:
                last_emit = now
                self.emit({"type": "level", "source": "mic", "value": min(1.0, rms * 12)})
            if rms > start_thr:
                heard_speech, silence = True, 0.0
            elif heard_speech and rms < stop_thr:
                silence += FRAME / RATE
            elapsed = now - began
            if manual == "stop" or (heard_speech and silence >= self.end_silence) or elapsed >= MAX_RECORD_S:
                break
            if not heard_speech and elapsed >= NO_SPEECH_TIMEOUT_S:
                self.emit({"type": "heard", "text": "", "reason": "silence"})
                self._set("ready")
                return

        self._set("transcribing")
        pcm = np.concatenate(audio).astype(np.float32) / 32768
        text, lang = self._transcribe(pcm)
        # Drop audio that piled up while we were busy.
        while not self.frames.empty():
            self.frames.get_nowait()
        self._set("ready")
        if text and self.is_echo(text):
            log.info("ignored Jarvis's own voice: %r", text)
            self.emit({"type": "heard", "text": "", "reason": "echo"})
            return
        self.emit({"type": "heard", "text": text, "lang": lang})
        if text:
            self.on_text(text, lang)

    def _transcribe(self, pcm: np.ndarray) -> tuple[str, str]:
        try:
            segs, info = self.whisper.transcribe(pcm, beam_size=1, vad_filter=True, condition_on_previous_text=False)
            if info.language not in LANGUAGES:  # short clips get misdetected (e.g. Spanish as Portuguese)
                probs = dict(info.all_language_probs or [])
                lang = max(LANGUAGES, key=lambda x: probs.get(x, 0.0))
                segs, info = self.whisper.transcribe(pcm, beam_size=1, vad_filter=True, condition_on_previous_text=False, language=lang)
            segs = [s for s in segs if s.no_speech_prob < 0.6]
            text = " ".join(s.text.strip() for s in segs).strip()
        except Exception:  # noqa: BLE001
            log.exception("transcription failed")
            return "", "en"
        # Remove a leading wake phrase if it was captured.
        text = re.sub(r"^(hey|hi|ok|okay)?[\s,]*jarvis[\s,.!?]*", "", text, flags=re.I).strip()
        if text.lower() in HALLUCINATIONS:
            text = ""
        return text, info.language or "en"
