#!/usr/bin/env bash
# Start Jarvis: Ollama check -> Jarvis Core -> desktop app.
#   ./jarvis.sh        run the desktop app (dev mode, hot reload)
#   ./jarvis.sh web    run in the browser instead (http://localhost:1420)
#   ./jarvis.sh core   run only Jarvis Core
#   ./jarvis.sh build  build Jarvis.app and put it in /Applications (then just double-click it)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
export PATH="/opt/homebrew/opt/rustup/bin:$HOME/.cargo/bin:/opt/homebrew/bin:$PATH"
MODE="${1:-app}"

if [ "$MODE" = build ]; then
  cd "$ROOT/app"
  [ -d node_modules ] || npm install
  npm run tauri build -- --bundles app
  rm -rf /Applications/Jarvis.app
  cp -R src-tauri/target/release/bundle/macos/Jarvis.app /Applications/
  echo "▸ Installed /Applications/Jarvis.app. Open it from Launchpad or Spotlight."
  exit 0
fi

if ! curl -sf http://127.0.0.1:11434/api/version >/dev/null; then
  echo "▸ Starting Ollama…"
  brew services start ollama >/dev/null
  for _ in $(seq 1 20); do curl -sf http://127.0.0.1:11434/api/version >/dev/null && break; sleep 0.5; done
fi

CORE_PID=""
if curl -sf http://127.0.0.1:8765/health >/dev/null; then
  echo "▸ Jarvis Core already running"
else
  echo "▸ Starting Jarvis Core on :8765"
  (cd "$ROOT/core" && uv run --no-sync --extra full jarvis-core) &
  CORE_PID=$!
  for _ in $(seq 1 40); do curl -sf http://127.0.0.1:8765/health >/dev/null && break; sleep 0.25; done
fi
cleanup() { [ -n "$CORE_PID" ] && kill "$CORE_PID" 2>/dev/null || true; }
trap cleanup EXIT INT TERM

cd "$ROOT/app"
[ -d node_modules ] || npm install
case "$MODE" in
  web)  echo "▸ Open http://localhost:1420"; npm run dev ;;
  core) echo "▸ Core running. Ctrl+C to stop."; wait "$CORE_PID" ;;
  *)    npm run tauri dev ;;
esac
