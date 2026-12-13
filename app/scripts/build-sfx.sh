#!/usr/bin/env bash
# Converts the chosen sounds from the Ocular library into small AAC files
# for the app (public/sfx/<event>.m4a). Edit the list to remap any event.
set -euo pipefail
LIB="$(cd "$(dirname "$0")/../.." && pwd)/Next-Gen-UI-Designed-Ocular-Sounds/Next-Gen UI - Designed"
OUT="$(cd "$(dirname "$0")/.." && pwd)/public/sfx"
mkdir -p "$OUT"

map() { # event  "name fragment as it appears in the file name"
  local src
  src=$(find "$LIB" -name "*$2*.wav" | head -1)
  if [ -z "$src" ]; then echo "missing: $1 ($2)" >&2; return; fi
  afconvert "$src" "$OUT/$1.m4a" -f m4af -d aac@48000 -b 160000 -c 2
  printf '%-10s <- %s (%ss)\n' "$1" "$2" "$(afinfo "$src" | awk '/estimated duration/{printf "%.1f",$3}')"
}

map boot      "SYSTEMS-Online System"
map connect   "ACCESS GRANTED-Welcome"
map send      "SELECT-Transmit"
map receive   "SELECT-Receive"
map complete  "SELECT-Complete Command"
map cancel    "SELECT-Stand By"
map error     "ACCESS DENIED-Offline"
map click     "SELECT-Menu Selection"
map hover     "DATA KEYSTROKE-Type A1"
map open      "SELECT-Pop Up Open"
map close     "WHOOSH-Min Max"
map toggle    "SELECT-Input Switch"
map agentOn   "SELECT-Engaged"
map agentOff  "SELECT-Power Off"
map thinking  "SCAN SHORT-Burst Scan"
map mic       "SELECT-Comms Active"
map arrange   "SELECT-Big Screen Push"
map undo      "SELECT-Restore"
map check     "SELECT-Affirm"
map layout    "SCREEN-Main Control Screen"
map timerDone "ACCESS GRANTED-Confirmed"
map move      "WHOOSH-Data Field"
map tool      "DATA READOUT-Info Bar"
map winOpen   "SELECT-Open"
map winClose  "SELECT-Close All Windows"
