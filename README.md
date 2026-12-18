# Jarvis

A personal AI assistant for the Mac: a floating, glassy desktop UI (Tauri + React) talking to
**Jarvis Core**, a small local Python server that runs the AI through [Ollama](https://ollama.com).
It has voice, to-dos, notes, calendar and reminders, weather, news, live TV, a theme editor, and can
optionally use Claude/OpenAI for harder tasks and a home Windows PC as a background worker.

Everything runs on your own machine by default. No account or API key is needed to start.

```
Jarvis app (Tauri, React UI)  ◄─WebSocket─►  Jarvis Core (Python, :8765)  ◄──►  Ollama (local AI)
                                                    │
                                    optional: Claude / OpenAI / ElevenLabs / home PC worker
```

---

## Setup on a Mac (about 20 minutes, mostly downloads)

Needs macOS on Apple Silicon (M1 or newer) with 16 GB RAM recommended.

### 1. Install the tools

Install [Homebrew](https://brew.sh) if you don't have it, then in Terminal:

```bash
brew install ollama uv node rustup git
rustup-init -y
```

Close and reopen Terminal afterwards so Rust is on your PATH.

### 2. Get the code

Clone it into your home folder as `JARVIS` (the guides assume `~/JARVIS`):

```bash
cd ~
git clone https://github.com/raulwebberc/jarvis-assistant.git JARVIS
cd JARVIS
```

### 3. Download the AI model

```bash
brew services start ollama
ollama pull qwen3.5:9b
```

Any Ollama chat model with tool support works. To use another, set `JARVIS_MODEL` in `.env` (step 5).

### 4. Install Jarvis Core and the app

```bash
cd ~/JARVIS/core && uv sync --extra full
cd ~/JARVIS/app && npm install
```

The first `uv sync` downloads the voice and speech models' libraries, so it takes a few minutes.

### 5. Your own settings (private)

```bash
cd ~/JARVIS
cp .env.example .env
cp PREFERENCES.example.md PREFERENCES.md
```

- **`.env`** holds settings and API keys. Every line is optional; leave it as is to run fully local.
  Add `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` / `ELEVENLABS_API_KEY` only if you want those extras.
- **`PREFERENCES.md`** is how Jarvis should behave and what it should know about you, in plain
  English. Jarvis re-reads it on every message.

Both files are in `.gitignore`, as is the `data/` folder where Jarvis keeps your to-dos, notes and
history. **Never commit them.**

### 6. Run it

```bash
cd ~/JARVIS
./jarvis.sh
```

The first run compiles the desktop app (a few minutes). Other modes:

| Command | What it does |
|---|---|
| `./jarvis.sh` | Desktop app in dev mode (hot reload) |
| `./jarvis.sh web` | Same UI in your browser at http://localhost:1420 |
| `./jarvis.sh core` | Only Jarvis Core |
| `./jarvis.sh build` | Builds `Jarvis.app` into /Applications, then just open it like any app |

macOS will ask for **microphone** permission the first time you use voice. Press **⌥ Space**
(Option + Space) to summon Jarvis.

### Things to try

- "Open the weather and the to-do list."
- "Remind me at 6 to call home."
- "Switch to desktop mode." / "Make the theme green."
- "Put on the news channel."
- "Research the best budget mechanical keyboards." (runs in the background)

---

## Optional: home Windows PC + Telegram

A Windows PC can act as an always-on worker that runs jobs for the Mac and hosts a Telegram bot,
so you can message Jarvis from your phone. See **[SETUP-PC.md](SETUP-PC.md)**.

## Project layout

| Folder | What's in it |
|---|---|
| `app/` | Desktop app: React UI (`src/`), Tauri shell (`src-tauri/`), sound effects folder (`public/sfx/`, sounds not included, see its README) |
| `core/` | Jarvis Core: AI brain, tools, voice, scheduler, PC worker (`src/jarvis_core/`) |
| `scripts/` | Windows PC setup and worker launcher |
| `mockup/` | The original static HTML mockup of the UI |
| `jarvis.sh` | One-command launcher for the Mac |

## Troubleshooting

- **The app opens but Jarvis never connects:** run `./jarvis.sh core` and look at the error it prints.
- **Replies never come:** check Ollama is running (`brew services start ollama`) and the model is
  pulled (`ollama list`).
- **`uv run --no-sync` fails with a missing module:** rerun `cd core && uv sync --extra full`.
- **Rust/cargo not found:** run `rustup-init -y`, then open a new Terminal.
