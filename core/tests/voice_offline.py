"""Offline test of the listening pipeline: feeds a WAV file instead of the microphone."""
import sys, threading, time
import numpy as np, soundfile as sf
from jarvis_core import voice
from jarvis_core.speech import Speaker

events, heard = [], []
L = voice.Listener(lambda e: events.append(e), lambda t, l: heard.append((t, l)), lambda: False, lambda: None)
import openwakeword
from openwakeword.model import Model
from faster_whisper import WhisperModel
L.oww = Model(wakeword_model_paths=[openwakeword.models["hey_jarvis"]["model_path"]])
L.whisper = WhisperModel(voice.WHISPER_MODEL, device="cpu", compute_type="int8")
L.state = "ready"
threading.Thread(target=L._loop, daemon=True).start()
audio, sr = sf.read(sys.argv[1], dtype="int16")
# A quiet room before you speak (the listener learns the background level from it), and the pause after.
audio = np.concatenate([np.zeros(int(sr * 1.5), dtype=np.int16), audio, np.zeros(sr * 2, dtype=np.int16)])
noise = (np.random.randn(len(audio)) * 40).astype(np.int16)  # light room noise
audio = audio + noise
t0 = time.time()
for i in range(0, len(audio) - voice.FRAME, voice.FRAME):
    L.frames.put(audio[i:i + voice.FRAME]); time.sleep(voice.FRAME / voice.RATE / 4)  # 4x real time
for _ in range(80):
    if heard or any(e.get("type") == "heard" for e in events): break
    time.sleep(0.25)
states = [e["state"] for e in events if e["type"] == "voice"]
print("states:", " -> ".join(dict.fromkeys(states)))
print("heard:", heard, f"({time.time()-t0:.1f}s incl. feeding)")

played = []
import types
class _FakeOut:  # capture audio instead of using the speakers
    latency = 0.1
    def __init__(self, **k): pass
    def start(self): pass
    def close(self): pass
    def write(self, x): played.append({"type": "audio", "secs": len(x) / 24000})
sys.modules["sounddevice"] = types.SimpleNamespace(OutputStream=_FakeOut)
S = Speaker(lambda e: played.append(e))
t = time.time(); S.say("Done. The news is on the right, and a five minute timer is running.", "en")
while not any(e.get("type") == "speaking" and e["on"] is False for e in played) and time.time() - t < 60: time.sleep(0.1)
secs = sum(e["secs"] for e in played if e["type"] == "audio")
print("tts:", [e for e in played if e["type"] == "speaking"], f"{secs:.1f}s of audio, in {time.time()-t:.1f}s")
