"""Offline test of the echo guard: feeds Jarvis's own Kokoro voice into the listener as if the
mic heard the speakers, and checks Jarvis doesn't treat itself as the user. No mic or speakers used.

    uv run --extra full python tests/voice_echo.py
"""
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import numpy as np
import soundfile as sf

from jarvis_core import voice
from jarvis_core.speech import Speaker

TMP = Path(tempfile.mkdtemp())


def kokoro(text: str) -> np.ndarray:
    from kokoro import KPipeline
    pipe = KPipeline(lang_code="b", repo_id="hexgrad/Kokoro-82M")
    wav = np.concatenate([a.numpy() for _, _, a in pipe(text, voice="bm_george")])
    idx = np.linspace(0, len(wav) - 1, int(len(wav) * 16000 / 24000))  # 24 kHz -> 16 kHz
    return (np.interp(idx, np.arange(len(wav)), wav) * 32767 * 0.6).astype(np.int16)  # quieter: through the room


def user_says(text: str) -> np.ndarray:
    aiff, wav = TMP / "u.aiff", TMP / "u.wav"
    subprocess.run(["say", "-v", "Samantha", "-o", str(aiff), text], check=True)
    subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16@16000", "-c", "1", str(aiff), str(wav)], check=True)
    return sf.read(wav, dtype="int16")[0]


def make_listener(speaker: Speaker, speaking: dict):
    events, heard = [], []
    L = voice.Listener(events.append, lambda t, lang: heard.append(t), lambda: speaking["on"], lambda: speaking.update(barged=True),
                       echo_until=lambda: time.time() + 0.6 if speaking["on"] else speaking.get("ended", 0) + 0.6,
                       is_echo=speaker.is_echo, saying_wake_word=lambda: speaking.get("wake_in_sentence", False))
    import openwakeword
    from faster_whisper import WhisperModel
    from openwakeword.model import Model
    L.oww = Model(wakeword_model_paths=[openwakeword.models["hey_jarvis"]["model_path"]])
    L.whisper = WhisperModel(voice.WHISPER_MODEL, device="cpu", compute_type="int8")
    L.state = "ready"
    threading.Thread(target=L._loop, daemon=True).start()
    return L, events, heard


def feed(L, audio: np.ndarray, speed: float = 2.0) -> None:
    audio = audio + (np.random.randn(len(audio)) * 40).astype(np.int16)
    for i in range(0, len(audio) - voice.FRAME, voice.FRAME):
        L.frames.put(audio[i:i + voice.FRAME])
        time.sleep(voice.FRAME / voice.RATE / speed)


def wait_heard(events, n_before: int, secs: float = 25) -> dict | None:
    t = time.time()
    while time.time() - t < secs:
        hs = [e for e in events if e.get("type") == "heard"]
        if len(hs) > n_before:
            return hs[-1]
        time.sleep(0.2)
    return None


S = Speaker(lambda e: None)
speaking = {"on": False}
L, events, heard = make_listener(S, speaking)
silence = np.zeros(16000, dtype=np.int16)
feed(L, silence)  # let it learn the room's quiet level
results = []

# 1. Jarvis says its own wake word while speaking: it must NOT wake itself.
line = "You can wake me any time by saying hey Jarvis, and I'll be listening."
S.recent.append((time.time(), line))
speaking.update(on=True, wake_in_sentence=True)
feed(L, kokoro(line))
speaking.update(on=False, ended=time.time(), wake_in_sentence=False)
feed(L, silence)
woke = any(e.get("state") == "listening" for e in events if e.get("type") == "voice")
results.append(("Jarvis saying 'hey Jarvis' doesn't wake itself", not woke))

# 2. The mic picks up Jarvis's voice while you're being listened to (e.g. ⌘J right after it spoke).
line2 = "The news window is open on the right, and your five minute timer is running."
S.recent.append((time.time(), line2))
n = len([e for e in events if e.get("type") == "heard"])
L.listen()
feed(L, silence[:1280])
feed(L, kokoro(line2))
feed(L, np.zeros(16000 * 2, dtype=np.int16))
h = wait_heard(events, n)
results.append(("Its own words picked up by the mic are ignored", bool(h) and h.get("reason") == "echo" and not heard))

# 3. You, after Jarvis spoke: still heard normally.
n = len([e for e in events if e.get("type") == "heard"])
feed(L, user_says("Hey Jarvis, add buy milk to my shopping list."))
feed(L, np.zeros(16000 * 2, dtype=np.int16))
h = wait_heard(events, n)
results.append((f"Your real request still gets through ({(h or {}).get('text')!r})", bool(h and h.get("text") and "milk" in h["text"].lower())))

for name, ok in results:
    print(("PASS  " if ok else "FAIL  ") + name)
