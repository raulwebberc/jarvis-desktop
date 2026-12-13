# Setting up the home PC (Windows)

The PC is Jarvis's always-on **worker**: it runs jobs your Mac sends it, reports back,
holds the job board (Redis), and runs the Telegram bot so you can message Jarvis from your phone.
It doesn't run the big AI model or voice. Your Mac stays the main Jarvis.

```
Mac (Jarvis) ──Tailscale (private, encrypted)──► PC: Redis job board + worker + Telegram bot
                                                       ▲
                                         your phone ───┘ (Telegram)
```

About 30 minutes, once. You need: the PC, your Mac, your phone.

**Checklist** (tick as you go):
- [ ] 1. Tailscale on PC and Mac, PC renamed `jarvis-pc`, `ping jarvis-pc` works from the Mac
- [ ] 2. Git + WSL Ubuntu on the PC, PC restarted
- [ ] 3. Repo cloned to `%USERPROFILE%\JARVIS`
- [ ] 4. Setup script run, `JARVIS_REDIS_URL=…` line pasted into the **Mac's** `~/JARVIS/.env`
- [ ] 5. Claude Code installed and logged in on the PC
- [ ] 6. Telegram bot created, token + your user ID in the **PC's** `JARVIS\.env`
- [ ] 7. Mac's Home PC window says **online**, Telegram `/status` answers

Secrets (Redis URL, bot token) only ever go in `.env` files, never in a chat or in git.

---

## 1. Tailscale on both machines (5 min)

1. Install Tailscale from **tailscale.com/download** on the **PC** and on the **Mac**.
2. Log in on both with the **same account** (Google, Microsoft, Apple or GitHub).
3. In the Tailscale admin page (login.tailscale.com → Machines), rename the PC to **`jarvis-pc`**
   (⋯ → Edit machine name). Check that **MagicDNS** is on (DNS tab). It's on by default.
4. Test from the Mac's Terminal: `ping jarvis-pc` should get replies.

## 2. Tools on the PC (10 min)

Open **PowerShell as administrator** (Start → type PowerShell → right-click → Run as administrator):

```powershell
winget install --id Git.Git -e
wsl --install -d Ubuntu
```

**Restart the PC.** Ubuntu opens once after the restart. Pick a username and password; it's only
for this Linux layer.

## 3. Get Jarvis onto the PC

In a normal PowerShell:

```powershell
cd $HOME
git clone https://github.com/raulwebberc/jarvis-assistant.git JARVIS
cd JARVIS
```

(If the repository is private, Git will ask you to sign in to GitHub in the browser the first time.)

## 4. Run the setup script (5 min)

In **PowerShell as administrator**, inside the JARVIS folder:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\setup-pc.ps1
```

It installs what the worker needs and sets up Redis with a strong password. It also lets only your
Tailscale devices reach Redis, keeps the PC awake while plugged in, and starts the worker when you log in.

At the end it prints a line like:

```
JARVIS_REDIS_URL=redis://:3f9c…@jarvis-pc:6379/0
```

**On your Mac**, create or open `~/JARVIS/.env` and paste that line in. Then restart Jarvis on the Mac.

## 5. Claude on the PC (3 min)

This is what answers your Telegram messages and does "task" jobs.

```powershell
irm https://claude.ai/install.ps1 | iex
claude
```

In Claude, type `/login`, finish in the browser, then `/exit`.

## 6. Your Telegram bot (5 min)

1. In Telegram, open **@BotFather** → send `/newbot` → pick a name (e.g. *Jarvis*) and a
   username ending in `bot` (e.g. *myjarvis_home_bot*). BotFather replies with a **token**.
2. Open `JARVIS\.env` on the PC (Notepad) and add:
   ```
   TELEGRAM_BOT_TOKEN=123456:ABC…   (the token)
   ```
3. Start the worker: `Start-ScheduledTask 'Jarvis Worker'`
4. Message your bot anything. It replies with **your Telegram user ID**. Add it to `.env`:
   ```
   TELEGRAM_ALLOWED_USER=123456789
   ```
5. Restart the worker:
   `Stop-ScheduledTask 'Jarvis Worker'; Start-ScheduledTask 'Jarvis Worker'`

The bot greets you. From then on it only answers you; anyone else just sees their own ID.
Optional: `/setuserpic` in BotFather with `app/icon-src/icon.png` (the Jarvis icon).

**Try these from your phone:**

| Send | What happens |
|---|---|
| `/status` | PC and Mac online/offline, plus running jobs |
| "open Spotify on the PC" | Claude on the PC opens it |
| "what's on my calendar tomorrow?" | The PC asks your Mac's Jarvis |
| `/mac remind me at 6 to call mom` | Goes straight to the Mac's Jarvis |
| `/run Get-Date` | Approve/Deny button first, then the result |
| `/new` | Starts a fresh conversation |

Every exchange also appears in your Mac's Jarvis chat. Calendar, to-do and reminder questions need
the Mac awake with Jarvis open (the bot tells you if it isn't); PC-only requests always work.
Jarvis reminders are also sent to your Telegram.
**Keep the token secret.** Anyone with it could pose as your bot. They still couldn't use Jarvis,
though: it only answers your user ID.

## 7. Check it works

On the Mac, open the **Home PC** window (rail icon). It should say **online**. Then try:
- "Have the PC open Notepad."
- "Ask the PC how much disk space is left."
- From Telegram: "open Spotify on the PC", "/run Get-Date".

---

## Everyday use

- The worker starts by itself when you log in to the PC. Log: `JARVIS\data\worker.log`.
- If the PC is off or asleep, jobs wait and run when it's back. The Mac shows "offline".
- **Updating:** after changes on the Mac are pushed to GitHub, on the PC run:
  `cd $HOME\JARVIS; git pull; cd core; uv sync`, then restart the worker.

## Troubleshooting

- **Mac says "unreachable":** is Tailscale on (both machines)? Does `ping jarvis-pc` work from the Mac?
- **Mac says "offline" but the PC is on:** run `Start-ScheduledTask 'Jarvis Worker'` and check `data\worker.log`.
- **Firewall step failed (older Windows 10):** mirrored WSL networking needs Windows 11 22H2+. On
  Windows 10, forward the port instead (admin PowerShell):
  `netsh interface portproxy add v4tov4 listenport=6379 listenaddress=0.0.0.0 connectport=6379 connectaddress=(wsl hostname -I).Trim().Split()[0]`
- **Redis check:** `wsl -d Ubuntu -- redis-cli -a (Get-Content data\redis-password.txt) --no-auth-warning ping` should print `PONG`.
