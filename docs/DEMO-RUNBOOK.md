# ASHA Didi — Zero-Cost Finale Demo Runbook

**Setup:** Laptop server + free Cloudflare Quick Tunnel (`cloudflared`) as primary (zero cold start, local SQLite disk, ₹0 cost) + Render Free (`https://asha-didi.onrender.com`) as public backup.

---

## 1. One-Time Prerequisites (Before Demo Day)

1. **Install `cloudflared` (free, no account needed for quick tunnels):**
   ```powershell
   winget install --id Cloudflare.cloudflared
   cloudflared --version
   ```
2. **Build the production web bundle once (or after any frontend change):**
   ```powershell
   cd "D:\Dev 2.0\Hackathons\WHISPER FLOW\asha-didi\web"
   npm ci
   npm run build
   ```
3. **Optional `.env` file** at `backend/.env` (never print or commit keys):
   - `SARVAM_API_KEY` (+ optional `SARVAM_API_KEY_2`) for online STT/TTS.
   - `GEMINI_API_KEY` (+ optional `GEMINI_API_KEY_2`) for free-form speech fallback.
   - Without keys, the server still runs end-to-end using deterministic rules + pre-baked Bulbul clips.

---

## 2. Start the Laptop Server (Terminal 1)

Run from PowerShell:

```powershell
cd "D:\Dev 2.0\Hackathons\WHISPER FLOW\asha-didi\backend"
$env:STATIC_DIR = "D:\Dev 2.0\Hackathons\WHISPER FLOW\asha-didi\web\dist"
$env:DB_DIR = "D:\Dev 2.0\Hackathons\WHISPER FLOW\asha-didi\backend\demo-workspaces"
$env:TTS_CACHE_DIR = "D:\Dev 2.0\Hackathons\WHISPER FLOW\asha-didi\backend\tts-cache"
$env:DATA_RETENTION_DAYS = "7"

# Load .env silently if present (does not print any keys)
if (Test-Path .env) {
  Get-Content .env | Where-Object { $_ -match '^\s*[^#]\S+=' } | ForEach-Object {
    $name, $val = $_ -split '=', 2
    [Environment]::SetEnvironmentVariable($name.Trim(), $val.Trim(), 'Process')
  }
}

uv run --no-project --with-requirements requirements.txt python -m uvicorn app.main:app --host 127.0.0.1 --port 3700
```

Verify locally before starting the tunnel:
```powershell
Invoke-RestMethod http://127.0.0.1:3700/api/health
```
Check that `ok: true` and `sarvam` is `"ok"` (or `"missing"` if running keyless). Local data is stored under `backend/demo-workspaces/` and TTS audio cache under `backend/tts-cache/` so restarts never wipe your demo or re-spend TTS credits.

---

## 3. Start the Free Cloudflare Tunnel (Terminal 2)

```powershell
cloudflared tunnel --url http://127.0.0.1:3700
```

`cloudflared` will print a public HTTPS URL like:
```text
https://<random-words>.trycloudflare.com
```
- **Why HTTPS matters:** Mobile Chrome requires HTTPS for microphone (`getUserMedia`) and Service Worker / offline PWA installation. `trycloudflare.com` gives valid HTTPS automatically for ₹0.
- **CORS note:** The app serves frontend and `/api/*` from the exact same tunnel origin, so no CORS configuration is needed.
- Keep **both** Terminal 1 (uvicorn) and Terminal 2 (`cloudflared`) open during the demo. Plug the laptop into power and disable sleep while plugged in.

---

## 4. Which Links to Share

Replace `<TUNNEL>` with the `https://<random-words>.trycloudflare.com` URL printed in Terminal 2.

| Audience / Device | URL | Purpose |
|---|---|---|
| **ASHA Phone (primary stage demo)** | `<TUNNEL>/?demo=finale` | Hindi default, shared `finale` village on your laptop disk. |
| **ANM Supervisor (judge / laptop)** | `<TUNNEL>/?demo=finale#/anm` | Scan the supervisor face once when the tab opens (a reload keeps it open; a new tab or browser scans again). Shares the exact same `finale` village live — danger visits and claims logged on the ASHA phone appear immediately here. |
| **Private judge sandbox** | `<TUNNEL>/` | Each judge gets their own isolated village cookie so they don't overwrite your stage village. |
| **Testing / QA modes** | `<TUNNEL>/?demo=finale&engine=auto&debug=1` | Switch engine mode via `?engine=auto` (local-first default), `?engine=online` (force APIs), or `?engine=local` (zero API calls, airplane-mode simulation). Add `&debug=1` to see mode & mic diagnostics. |
| **Public Backup (Render Free)** | `https://asha-didi.onrender.com/?demo=finale` | Public backup if the laptop loses Wi-Fi or the tunnel drops. |
| **Backup ANM View (Render Free)** | `https://asha-didi.onrender.com/?demo=finale#/anm` | Supervisor view on the public backup. |

### 2-Minute Pre-Demo Warmup on the Phone
1. Open `<TUNNEL>/?demo=finale` on the demo Android phone once on Wi-Fi and wait ~3 seconds so the Service Worker caches the app shell, households, and offline Bulbul clips.
2. Tap the mic once and grant microphone permission so Chrome never prompts on stage.
3. Optional: if resetting the stage village to a clean slate before going on stage, run:
   ```powershell
   Invoke-RestMethod -Method Post -Headers @{ "X-Demo-Workspace" = "finale" } http://127.0.0.1:3700/api/workspace/reset
   ```

---

## 5. What To Do If the Tunnel Drops

### Case A: `cloudflared` disconnects or freezes, laptop still has internet
1. In Terminal 2, press `Ctrl+C` and re-run:
   ```powershell
   cloudflared tunnel --url http://127.0.0.1:3700
   ```
2. **Note:** A quick tunnel generates a **new** `https://<new-words>.trycloudflare.com` URL each time it restarts. Your local server (`uvicorn`) and SQLite village (`finale`) are untouched — just open the new URL with `/?demo=finale` (and update the ANM tab to `/?demo=finale#/anm`, then scan the supervisor face once).
3. If your phone is already loaded and mid-visit when the tunnel drops, **keep going**: ASHA Didi automatically degrades to offline local-first mode, plays stitched Bulbul clips, fires local danger alerts, and saves the visit to IndexedDB.

### Case B: Venue Wi-Fi dies completely on the laptop
1. **On the ASHA phone:** Toggle Airplane Mode (or stay offline) — the cached PWA works 100% locally with zero network calls, including voice readback (stitched Bulbul clips), clinical danger alerts, and saving to the phone queue.
2. **For judges on mobile data:** Point them to the public Render Free backup:
   - ASHA: `https://asha-didi.onrender.com/?demo=finale`
   - ANM: `https://asha-didi.onrender.com/?demo=finale#/anm`
   - Even if Render Free spun down and wiped its ephemeral disk, the server automatically re-seeds the full 20-household Bakraur village on boot.

### Case C: Sarvam credits hit zero or APIs are slow
- Nothing to do manually: in default **Auto** (`local-first`) mode, deterministic rules, cached/baked TTS, and stitched offline clips take over silently with zero `429` or error walls.
- You can also switch to **Local only** in **Settings** (or `?engine=local`) at any time for guaranteed zero-API, instant responses.

---

## 6. Render Free Backup Keep-Alive

`.github/workflows/keepalive.yml` pings `https://asha-didi.onrender.com/api/health` every 10 minutes during **9–13 December** so the free Render backup stays warm with zero spin-down cold starts during finale week.

- **Cost:** ₹0 (uses standard GitHub Actions free minutes).
- **To disable after 13 Dec:** Open GitHub → **Actions** → **Keep Render Backup Warm** → `...` → **Disable workflow** (or delete `.github/workflows/keepalive.yml`).
