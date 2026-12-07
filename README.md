# 🎮 Steam Theme

**Turns your last-played Steam game into a full desktop theme — automatically.**

Every time you play something new, Steam Theme turns the game's key art into a
matching desktop: wallpaper on **every monitor**, your accent color, dark/light
mode, a terminal color scheme, and RGB lighting — all derived from the game's
artwork and named by AI. Play a game, and your whole PC reskins itself.

[![CI](https://github.com/Primly/steam-theme/actions/workflows/ci.yml/badge.svg)](https://github.com/Primly/steam-theme/actions/workflows/ci.yml)
[![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20Linux%20%28KDE%20Plasma%206%29-blue)](https://github.com/Primly/steam-theme)
[![Python](https://img.shields.io/badge/python-3.10%2B-3776ab)](https://www.python.org/)
[![Version](https://img.shields.io/badge/version-1.13.0-66c0f4)](https://github.com/Primly/steam-theme/releases)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

---

**Jump to:** [What it does](#-what-it-does) · [Install — Windows](#-installation--windows) · [Install — Linux](#-installation--linux-bazzite--other-kde-distros) · [How it works](#-how-it-works) · [Configuration](#️-configuration) · [AI naming](#-ai--vlm-theme-naming) · [Upscaling](#-upscaling) ([Topaz](#topaz-gigapixel-cloud-paid) · [ComfyUI](#comfyui-local-free)) · [Live wallpaper](#-live-wallpaper-wallpaper-engine) · [RGB lighting](#-rgb-lighting) · [Ultimate Fetch](#-ultimate-fetch) · [Troubleshooting](#-troubleshooting) · [Changelog](#-changelog)

---

## ✨ What it does

- **Detects** what you played — a Steam game running *right now*, your
  last-played Steam game, or a watched non-Steam process (Epic, GOG,
  emulators).
- **Fetches** proper key art — hero, logo and icon images (SteamGridDB →
  Steam CDN → wallhaven), cached per game so nothing is downloaded twice.
  Several hero candidates per game: **pick your favorite** in the gallery or
  **rotate them as a slideshow**.
- **Extracts a palette** — 16 colors, a WCAG-AA-checked accent, and a
  dark/light decision from the artwork itself.
- **Names the theme** with an AI/VLM of your choice (local LM Studio/Ollama
  model or any cloud endpoint) — e.g. *“Autumn Tempest”* for Ghost of Tsushima.
- **Upscales (optional)** — when art is smaller than the monitor it must
  fill, it's enlarged with [Topaz Gigapixel](https://www.topazlabs.com/)
  or, **free**, on your own GPU through [ComfyUI](https://www.comfy.org/).
  Results are cached, so each image is only ever processed once.
- **Animates (optional)** — the hero art becomes a short looping video
  (ComfyUI again) and lands in Wallpaper Engine as a live background on the
  hero display.
- **Applies it everywhere:**
  - per-monitor wallpapers (hero on the big screen, logo & icon on the others)
  - system accent color + dark/light mode
  - Windows Terminal / Konsole color scheme (text contrast guaranteed
    against the artwork backdrop — no more unreadable terminals)
  - RGB lighting: SignalRGB (Windows) or OpenRGB (Linux)
- **Runs itself** in the background and re-themes whenever you play a new game.

## 🖥️ Supported platforms

| Capability | Windows 10 / 11 | Linux · KDE Plasma 6 (Wayland) |
|---|---|---|
| Wallpaper (per monitor) | ✅ one span image | ✅ one exact-sized tile per screen |
| Accent + dark/light | ✅ registry | ✅ BreezeDark/Light + accent |
| Theme detection | ✅ registry + Steam API | ✅ /proc + Steam API |
| Terminal scheme | ✅ Windows Terminal | ✅ Konsole |
| RGB lighting | ✅ SignalRGB | ✅ OpenRGB |
| Autostart | ✅ scheduled tasks | ✅ systemd user services |
| Undo (restore) | ✅ | ✅ |

Developed and tested on Windows 11 and [Bazzite](https://bazzite.gg) 44
(Plasma 6.7, Wayland). Other Plasma 6 distros should work as-is — the
Troubleshooting section near the end covers the few platform quirks.

## 📋 What you'll need

- **Python 3.10 or newer** (Bazzite ships it)
- A **Steam account** and a free **Steam Web API key** —
  <https://steamcommunity.com/dev/apikey>
- Optional, for the best experience:
  - a free **SteamGridDB** key (much better art) —
    <https://www.steamgriddb.com/profile/preferences/api>
  - an **OpenAI-compatible VLM** (LM Studio, Ollama, OpenRouter, …) for theme
    naming — or skip it and get generated names
  - **upscaling**: a **Topaz Gigapixel** API key (paid, per-image
    credits) — or skip the credits entirely with a local
    [ComfyUI](https://www.comfy.org/) install (your GPU, free)
  - **SignalRGB Pro** (Windows) or **OpenRGB** (Linux) for lighting

No git or programming knowledge is required — the install below is
click-by-click.

---

## 🚀 Installation — Windows

Open **PowerShell** (Start menu → type `powershell` → Enter). All commands go
there, one at a time, pressing Enter after each.

### 1. Install Python

1. Download Python 3.10+ from <https://www.python.org/downloads/>.
2. Run the installer. **Tick the “Add python.exe to PATH” checkbox on the
   first screen** — this is required. Click Install.
3. Close and reopen PowerShell, then verify:

   ```powershell
   python --version
   ```

   You should see something like `Python 3.13.5`. If you get an error, the
   PATH checkbox was missed — re-run the installer and tick it.

### 2. Get the app

**Option A — with git (recommended, updates are one command):**

1. Install Git from <https://git-scm.com/download/win> — the defaults are
   fine, keep clicking Next.
2. In PowerShell:

   ```powershell
   cd $env:USERPROFILE\Documents
   git clone https://github.com/Primly/steam-theme.git
   cd steam-theme
   ```

   `git clone` downloads the app into a new folder
   `Documents\steam-theme` — you never need to touch git again except for
   updates.

**Option B — without git:**

1. Open <https://github.com/Primly/steam-theme> in your browser → green
   **Code** button → **Download ZIP**.
2. Extract the ZIP (right-click → Extract All), then:

   ```powershell
   cd $env:USERPROFILE\Downloads\steam-theme-main
   ```

### 3. Install the app's Python packages

From the project folder (a virtual environment avoids dependency conflicts
with other Python apps):

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Use `.venv\Scripts\python.exe` in place of `python` for the commands below.
The scheduled-task installer detects `.venv` automatically.

### 4. First run

```powershell
python main.py --once --dry-run   # full pipeline, changes nothing
python main.py --once             # the real thing: your desktop gets themed
```

### 5. Configure it in your browser

```powershell
python main.py --ui
```

opens the settings page at <http://127.0.0.1:8765> — everything is
point-and-click with test buttons. At minimum:

1. **Steam** — paste your Web API key, click **Auto-detect** for the
   SteamID64, then **Test connection**.
2. **Artwork sources** — a free SteamGridDB key gives you much better art.

Everything else (AI, upscaling, lighting, monitors) is optional and
documented inline in the UI. Saving creates `config.json` — your keys never
leave your machine.

### 6. Make it run itself

```powershell
powershell -ExecutionPolicy Bypass -File install_task.ps1
```

Registers the background service + config page to start at logon. It also
creates a *unlock* task (when run from an elevated shell) that fixes the
half-applied theme Windows can leave when a theme is applied while the
screen is locked.

## 🚀 Installation — Linux (Bazzite & other KDE distros)

Open a terminal (Konsole, or whatever your distro ships).

1. **Bazzite** already ships Python 3 with the needed libraries. On other
   distros install Python 3.10+ and, on immutable/atomic distros, prefer a
   venv (`python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`).
2. Get the app:

   ```bash
   git clone https://github.com/Primly/steam-theme.git
   cd steam-theme
   pip install -r requirements.txt   # no-op on Bazzite except the OpenRGB helper
   ```

3. Try it, then configure in a browser (same UI as Windows):

   ```bash
   python3 main.py --once --dry-run
   python3 main.py --ui
   ```

4. Autostart as systemd **user** services (no root):

   ```bash
   bash install_service.sh
   ```

**RGB lighting on Linux:** install OpenRGB (`ujust openrgb install` on
Bazzite), then run `openrgb --server` (add it to autostart). Enable
*OpenRGB lighting sync* in the config UI.

**Monitor matching on Linux:** matches are against connector names
(`HDMI-A-1`, `eDP-1`, `DP-1`, …) shown in the UI's Monitors section — the
Linux desktop doesn't expose monitor model names to apps.

## 🔄 Updating

- **With git:** open the project folder in your terminal and run
  `git pull`, then restart the service if it's running
  (Windows: `schtasks /End /TN SteamTheme & schtasks /Run /TN SteamTheme` ·
  Linux: `systemctl --user restart steam-theme.service`).
- **Without git:** download a fresh ZIP and replace the folder — keep your
  `config.json` (and `cache/` if you want to keep downloaded art).

## 🗑️ Uninstalling

1. In the config UI press **Restore** to put back your pre-app desktop look.
2. Remove the autostart tasks:
   - Windows: `Unregister-ScheduledTask -TaskName SteamTheme, SteamTheme-Unlock, SteamThemeUI -Confirm:$false`
   - Linux: `bash install_service.sh remove`
3. Delete the project folder. Nothing else was installed on your system.

---

## 🧠 How it works

The pipeline runs every poll (default 30 s) and only acts when the detected
game changes:

```
detect ──▶ fetch art ──▶ palette ──▶ (AI naming) ──▶ (upscale) ──▶ compose ──▶ apply ──▶ extras
```

1. **Detect** — priority order:
   1. a watched **non-Steam process** that is running (details in the
      non-Steam games section below),
   2. a **Steam game running right now** (optional *now playing* toggle —
      themes the moment a game launches),
   3. otherwise the **last-played** game from the Steam Web API
      (`GetOwnedGames`, sorted by last-play timestamp — more reliable than
      the recently-played endpoint).
   Your SteamID64 is auto-detected (registry on Windows, Steam's
   `loginusers.vdf` on Linux).
2. **Artwork** — per role (hero / logo / icon), with fallbacks:
   SteamGridDB → Steam CDN (`library_hero.jpg`, `logo.png`, `header.jpg`)
   → wallhaven search. Downloaded once per game, cached in `cache/`.
   Every download is **normalized to a real JPEG or PNG with a matching
   extension** (sources sometimes serve ICO/WebP files or PNGs at `.jpg`
   names) so upscaler APIs never reject them. Heroes come in multiples
   (`hero.count`, default 6) — see
   [Hero artwork](#️-hero-artwork-pick-or-rotate).
3. **Palette** — 16-color median cut (Colorful / Material / Muted styles),
   an accent checked for WCAG contrast, and a dark/light decision from the
   art's luminance. You can pin everything to dark (default), light, or auto.
4. **AI naming (optional)** — any OpenAI-compatible chat endpoint names the
   theme and describes its mood; the mood also steers generative upscaling.
   Failed/skipped naming falls back to `"<Game> — Steam Theme"`.
5. **Upscaling (optional)** — art smaller than its target monitor is
   enlarged by the configured provider: **Topaz Gigapixel** (cloud,
   per-image credits), a local **ComfyUI** workflow (your GPU, free — jobs
   can queue while you game), or an OpenAI-compatible images endpoint
   (best-effort). Details in the [upscaling section](#-upscaling).
6. **Compose + apply** — Windows: one span-style image across all monitors,
   accent/dark-mode registry keys, and a generated `.theme` applied exactly
   as if you double-clicked it. Linux: per-screen exact-sized tiles pushed
   to Plasma over D-Bus, plus the KDE color scheme + accent.

### Monitor roles

Each display gets a role — **hero** (big screen), **logo**, **icon** — set in
the config UI's Monitors section by matching a substring of the display name
(Windows: model names like `LS49AG95`; Linux: connector names like
`HDMI-A-1`). Unmatched monitors fall back by size: largest → hero, then
logo, then icon.

Heroes are cover-cropped to fill their screen. Transparent logos and icons
get a **centered treatment**: the art sits on a darkened, blurred backdrop of
the hero, so wordmarks stay crisp instead of being zoomed and cropped.

## ⚙️ Configuration

`python main.py --ui` serves <http://127.0.0.1:8765> (localhost only by
default; optional authenticated LAN access is below). The page is laid out as
a **left sidebar with one tab per section**:

| Section | What it controls |
|---|---|
| **General** | dark/light preference, palette style, hero artwork (pick/rotate), poll interval, excluded app IDs, *now playing* toggle, credential-protected LAN web access |
| **Non-Steam games** | process watch list (Epic/GOG/emulators) |
| **Steam** | API key, auto-detected SteamID64, live test |
| **Artwork sources** | SteamGridDB / wallhaven keys, live test |
| **AI / VLM** | OpenAI-compatible endpoint, presets, model dropdown, live test, *describe each image separately* toggle |
| **Upscaling** | provider (Topaz / AI images / ComfyUI), Topaz key + model picker (Precision/Generative), per-role models, creativity, prompt; ComfyUI host/port, Export-API workflow JSON + per-role workflow overrides, defer-while-gaming |
| **Live wallpaper** | enable, provider (ComfyUI), host/port, video workflow (Export API or normal save JSON), defer-while-gaming, generation timeout, Wallpaper Engine monitor |
| **Extras** | Windows Terminal (Windows) / Konsole (Linux), SignalRGB (Windows) / OpenRGB (Linux) |
| **Monitors** | detected displays → role mapping |
| **Ultimate Fetch** | pre-cache artwork for the whole Steam library, with progress + cancel; optional upscaling (Topaz credits with an estimate, or free ComfyUI GPU time) |
| **Regenerate All** | repair every cached theme: refetch missing art, re-run VLM naming, run pending upscales, queue missing hero videos (background, never applies a theme) — pause/resume + cancel |
| **Background processing** | pause/resume/clear the deferred upscale + video drain (jobs queue while gaming, drain when idle) |
| **Theme gallery** | thumbnails of every cached game — themed entries re-apply instantly, art-only entries show as *not themed yet* and generate from their cached art |
| **Activity log** | live tail of what the service is doing |

### LAN web access (optional)

The full config UI can be opened from another PC on a trusted LAN:

1. On the Steam Theme PC, open **General → LAN web access**.
2. Enable it, choose a username, and enter a **12–256 character password**.
   Only a PBKDF2-HMAC-SHA256 hash is stored; a blank password on later saves
   keeps the existing credential.
3. Save, then restart the UI listener:
   - Windows: `schtasks /End /TN SteamThemeUI`, then
     `schtasks /Run /TN SteamThemeUI`.
   - Linux: `systemctl --user restart steam-theme-ui`.
4. If Windows Firewall prompts, allow Python on **Private** networks only.
5. On the other PC, open `http://THIS-PC-NAME-OR-PRIVATE-IP:8765` and enter
   the credential. For example: `http://192.168.1.50:8765`.

This exposes the **full authenticated UI**, including settings, API keys, and
theme controls. It uses HTTP Basic Authentication, not TLS: use it only on a
trusted LAN and **never port-forward it to the internet**. Disabling LAN access
blocks remote requests immediately; restarting the UI also rebinds it to
localhost. Direct private IPs and the host PC's name are accepted; arbitrary
DNS names remain blocked to prevent rebinding.

The background service **re-reads config.json every cycle** — saving in the
UI takes effect without restarts. Only changing the LAN listen mode requires
the UI restart described above.

<details>
<summary><strong>config.json reference</strong> (all keys, with defaults)</summary>

| Key | Default | Meaning |
|---|---|---|
| `steam_api_key` | — | Steam Web API key (required) |
| `steam_id64` | auto | Your SteamID64 (auto-detected when empty) |
| `steamgriddb_api_key` | `""` | Better artwork from SteamGridDB |
| `wallhaven_api_key` | `""` | Optional wallhaven fallback key |
| `poll_interval_seconds` | `30` | How often to check what's playing |
| `now_playing` | `true` | Theme a game the moment it launches |
| `lan.enabled` / `username` / `password_hash` | `false` / `"admin"` / `""` | Optional full-UI LAN access; the UI writes a PBKDF2 hash, never the plaintext password. A valid credential is required before enabling |
| `custom_games` | `[]` | Non-Steam process watch list |
| `exclude_appids` | `[431960]` | Never theme these (Wallpaper Engine etc.) |
| `appearance_preference` | `"dark"` | `dark` / `light` / `auto` (from art luminance) |
| `system_mode` / `app_mode` | `"match"` | `match` the theme, or force `dark`/`light` |
| `palette_mode` | `"colorful"` | `colorful` / `material` / `muted` |
| `hero.count` / `mode` / `interval_minutes` / `shuffle` | `6` / `"pick"` / `30` / `false` | Hero candidates per game; `pick` one in the gallery or `rotate` as a slideshow |
| `ai.enabled` / `base_url` / `api_key` / `model` | `false` | OpenAI-compatible VLM for mood + per-image descriptions |
| `ai.use_for.theme_naming` / `per_image_prompts` | `true` / `true` | Enable AI; describe every image separately (off = one description per game, reused everywhere) |
| `ai.prompt` | built-in | Custom VLM prompt; `{game}`/`{colors}` placeholders |
| `upscaling.enabled` / `provider` | `false` | `topaz` (cloud, credits), `comfy` (local ComfyUI, free), or `ai` (OpenAI images endpoint) |
| `topaz.api_key` / `model` / `creativity` / `prompt` / `models` | — | Topaz settings; `models.hero/logo/icon` override per role |
| `comfy.host` / `port` / `workflow` / `workflows` / `defer_while_gaming` / `timeout_seconds` / `unload_models_after` / `randomize_seed` | `127.0.0.1` / `8188` / built-in / — / `true` / `900` / `true` / `true` | Local ComfyUI upscaling; `workflow` = Export-API JSON (empty = built-in Ultimate SD Upscale default); `workflows.hero/logo/icon` override per role; jobs defer to a queue while a game runs; `unload_models_after` frees models from RAM/VRAM after each generation; `randomize_seed` rolls a fresh seed per image (off = reuse the workflow's seed) |
| `ai.upscale_model` | `ai.model` | Model for the `ai` images provider |
| `livewall.enabled` / `provider` / `host` / `port` / `workflow` / `all_heroes` / `topaz_finish` / `randomize_seed` / `defer_while_gaming` / `timeout_seconds` / `we_monitor` | `false` / `comfy` / `127.0.0.1` / `8188` / built-in / `true` / `true` / `true` / `true` / `3600` / `-1` | Looping-video wallpaper: ComfyUI video workflow (empty = built-in LTX-2.5 default; graph saves accepted), one clip per hero candidate (`all_heroes`: every candidate, rotated on the theme interval; off = only the hero currently displayed gets a clip), queued while gaming; `we_monitor` -1 = hero display, else a WE monitor index; `topaz_finish` runs the local Topaz Video AI ×2 upscale + `apf-2` interpolation (off = raw diffusion video, no local Topaz license needed); `randomize_seed` rolls a fresh `seed`/`noise_seed` per clip (off = reuse the workflow's fixed seed) |
| `signalrgb.*` (Windows) | — | `enabled`, `base_url`, `custom_effect`, `effect_style`, `effect_scope` (`per_game`/`single`), `effects_dir`, `fallback_effect` |
| `windows_terminal.*` (Windows) | — | `enabled`, `set_background_image`, `background_opacity` |
| `konsole.*` (Linux) | — | `enabled`, `set_default_profile` |
| `openrgb.*` (Linux) | — | `enabled`, `host`, `port` |
| `monitors` | by size | `[{ "match": "…", "role": "hero" }]` |
| `cache_dir` / `state_file` / `log_file` | `cache` / `state.json` / `service.log` | Paths (must stay inside the app folder) |

</details>

## 🖼️ Theme gallery & manual holds

Every game you've themed is in the gallery with a thumbnail. **Applying one
re-applies it instantly** — no API calls, no upscaling, no credits.

Applying a gallery theme sets a **manual hold**: the background service keeps
your choice instead of reverting to the last-played game on its next poll.
The hold releases automatically the moment you actually play something, and
the UI shows a banner with a **Resume auto-theming now** button. The
Re-apply / Regenerate / Full refetch buttons also respect the hold — they
re-run the theme you're looking at, not whatever Steam happens to report.

## 🖼️ Hero artwork: pick or rotate

SteamGridDB usually has several heroes for a game, so the app fetches up to
`hero.count` (default 6, max 8) and keeps them all in the game's cache
folder. Fetching is free; what you do with them is your choice:

- **Pick one** (default) — the current theme's gallery card shows a
  thumbnail strip of every candidate. Clicking one regenerates the theme
  around it (palette, VLM name, composites). The choice is stored per game
  (`hero_choice.json`) and survives Regenerate; *Full refetch* wipes it
  along with the rest of the cache. If the new hero needs upscaling, that
  one upscale runs (a Topaz credit, cached afterwards).
- **Rotate** — every candidate becomes a wallpaper variant and the desktop
  cycles them on your interval (`hero.interval_minutes`, optional shuffle).
  Windows does this with a real `.theme` `[Slideshow]` (one span image per
  candidate — Settings → Personalization shows “Slideshow”); Linux switches
  each screen to Plasma's `org.kde.slideshow` plugin over per-role
  `slides/` folders, so all monitors rotate in lockstep when shuffle is
  off. Gallery re-applies keep rotating. **Heads-up:** rotate upscales
  *every* candidate, so first-time Topaz credit cost scales with
  `hero.count` (each upscale is cached per candidate + model — later runs
  are free).

Lowering `hero.count` prunes the extra candidates on the next run; raising
it tops the cache back up.

## 📚 Ultimate Fetch

One click in the config UI (or `python main.py --fetch-all`) pre-caches
artwork for your **entire Steam library** — every game's hero candidates,
logo and icon — so when you play something new, its theme applies
**instantly** instead of downloading art first.

What to expect:

- **It takes a while** — a few seconds per game (a 500-game library can take
  the better part of an hour) and a few hundred MB of disk, growing with
  `hero.count`. The UI shows a live progress bar and the log lists every game.
- **Free and safe by default** — artwork downloads only: no Topaz credits,
  no VLM calls, and it never touches your desktop.
- **Optional upscaling** — tick *Also upscale fetched art* (or
  `--fetch-all --upscale`) and each game also gets the same upscale pass a
  theme application would do: pick mode upscales the active hero + logo +
  icon, rotate mode upscales **every** hero candidate. Cost follows your
  provider: **Topaz spends credits** (the checkbox shows a live estimate of
  pending images and the confirm dialog warns you again), while **ComfyUI
  spends GPU time instead** — hours on a big library, and *defer while
  gaming* still applies: if you play mid-fetch, queued jobs wait until
  you're done. If AI naming is enabled the VLM runs per game too, so
  generative prompt placeholders (`{mood}` and friends) are filled properly.
  Results are cached per model, so it only ever pays for new work.
- **Resumable** — games whose cache is already complete are skipped without
  any network calls, and upscales that already exist are never re-billed, so
  cancelling and re-running picks up where it left off. Excluded app IDs are
  skipped too.

Anything Ultimate Fetch already upscaled is reused at theme time (the
per-model cache is shared), so pre-fetched games theme instantly with zero
extra credits.

## 🎨 AI / VLM descriptions

Point the AI section at any OpenAI-compatible chat endpoint — local (LM
Studio, Ollama, vLLM) or cloud (OpenRouter, etc.). Everything is optional —
with no AI configured, themes are still named after the game and upscaling
runs with plain prompts.

- **Themes are named after the game** (`"The Witcher 3: Wild Hunt"`). The
  AI's `theme_name` is ignored: it only ever described the single image it
  was shown, so it made a poor name for the whole theme.
- **Each image is described separately** (default): every hero candidate,
  logo and icon gets its own VLM pass — the image, the game name and *that*
  image's palette — so `{positive_upscale_prompt}`,
  `{negative_upscale_prompt}` and `{loop_prompt}` actually fit the picture
  being enlarged or animated. Passes are cached per image content in
  `cache/<game>/image_prompts.json`, so an image is only ever described once
  (delete the file to re-describe).
- **The active hero** also supplies the theme-wide dark/light + palette-style
  opinion (in auto mode), and the deferred queues store each job's own
  description, so a job drained days later still has the right prompts.
- **Cost**: 3 VLM passes per game in pick mode (hero, logo, icon), up to 8
  in rotate mode. Turn *Describe each image separately* off for one shared
  description per game (faster, but a logo can end up described like a hero).

**Custom prompts:** the *VLM prompt* field in the AI section is pre-filled
with the built-in default as a guide — edit it freely to steer the
style/mood vocabulary (e.g. "describe scenes like 80s synthwave album
covers"). `{game}` and `{colors}` placeholders are filled in per theme. If
your prompt omits the "respond with JSON" instruction, it's appended
automatically so parsing can't break; the **Reset** button restores the
default. Leaving the field unchanged (or empty) keeps the built-in prompt out
of your config entirely.

**Extra JSON keys become placeholders.** Ask the model for additional keys —
e.g. `"positive_upscale_prompt"` — and every value comes back through
the whole pipeline as a placeholder (`{positive_upscale_prompt}`), usable in
Topaz generative prompts *and* inside ComfyUI workflow JSON. This is how
the VLM steers your upscaler for **each individual image**; see the upscaling
sections below.

## 🔎 Upscaling

When artwork is smaller than the monitor it must fill, it gets enlarged by
whichever **provider** you pick in the Upscaling section:

- **Topaz Gigapixel** ([cloud](https://www.topazlabs.com/), per-image
  credits) — faithful or generative models, per role.
- **ComfyUI** (your own GPU, **free**) — any local workflow, queueable
  while you game.
- **AI images endpoint** (OpenAI-compatible `/images/edits`) — best-effort;
  few servers implement it.

Results are cached per provider + model (or per workflow) — a cached upscale
is never re-billed or re-run. The *Full refetch* button deletes the current
game's cached art and re-generates it, which **does** spend credits when
the provider is Topaz.

### Topaz Gigapixel (cloud, paid)

The **Test** button verifies your key *without* spending any credits:

- **Precision models** (`Standard V2`, `High Fidelity V2`, `Low Resolution
  V2`, `Text Refine`, `CGI`) — faithful enlargement, ~1 credit per 24 MP.
- **Generative models** (`Bloom 2`, `Wonder 3`, `Redefine`, `Bloom
  Realism`, `Recovery V2`, `Standard MAX`) — creative re-interpretation,
  ~1 credit per 2 MP. Steerable with a **creativity** slider and a prompt
  template whose placeholders are filled per game: `{game}`, `{role}`
  (hero/logo/icon), plus the VLM's JSON values `{mood}`, `{theme_name}`,
  `{appearance}`, `{palette_mode}`.
  Any extra keys you add to the AI naming prompt's JSON shape become
  placeholders too (a `"genre"` key becomes `{genre}`). Unknown
  placeholders are ignored, never an error.
- **Per-role models**: e.g. Bloom 2 for heroes, Text Refine for logos/icons.

### ComfyUI (local, free)

Prefer spending GPU cycles over credits? Set the upscaling provider to
**ComfyUI** and point it at a local [ComfyUI](https://www.comfy.org/)
install:

1. In ComfyUI Desktop: **Settings → Dev Mode → Export API** — this copies
   your workflow as API JSON. A normal **Workflow → Save** JSON works too
   (both formats are accepted here, same as the Live wallpaper node).
2. Paste that JSON into the **ComfyUI workflow** field in the config UI
   (or leave it empty to use the built-in default: *Ultimate SD Upscale*
   with SDXL + 4x-UltraSharp — install those models in ComfyUI first).
3. Set the **host/port** (default `127.0.0.1:8188`) and hit **Test** — it
   checks connectivity and that the workflow has the required `LoadImage` /
   `SaveImage` nodes, **without submitting any GPU work**.
4. **Every job stays editable.** Each submission carries a real workflow
   graph in ComfyUI's history metadata, so **Open as workflow in a new tab**
   restores it — your own graph (with your layout) when you pasted a
   `Workflow → Save` JSON, or an auto-laid-out graph synthesized from the
   executed job when you pasted Export-API JSON.

Details:

- **Placeholders work inside the workflow JSON.** Any string value may use
  `{game}`, `{role}` (hero/logo/icon), `{mood}`, `{theme_name}`,
  `{appearance}`, `{palette_mode}` (plus custom keys from your AI naming
  prompt) — they're filled in per game after the JSON is parsed, so VLM
  text can never corrupt the workflow. Unknown placeholders are dropped and
  logged.
- **Per-role workflow overrides**: paste a different Export-API workflow
  for heroes, logos, or icons (e.g. a text-preserving workflow for logos).
  Empty = the role uses the main workflow. Each override has its own upscale
  cache, so editing one role only re-generates that role.
- The `LoadImage` input and `SaveImage` filename prefix are wired
  automatically per job; everything else in the workflow is yours to tweak.
- **A fresh seed per upscale** (default on): the seed saved in the workflow is
  fixed, so a new `seed` / `noise_seed` is rolled for each image and logged
  (`[up] random seed: seed=412938475610`). Results are cached per source+model,
  so this only changes new renders. Untick *Randomize the sampler seed* to pin
  the workflow's own seed.
- **Defer while gaming** (on by default): while a game is running, upscale
  jobs are queued instead of competing with it for the GPU. The queue
  drains when you're idle, and if the current theme's art finishes
  upscaling it's re-applied automatically with the crisp version.
- **Per-image timeout** bounds how long one job may run (default 15 min).
- The cache is keyed by a hash of the workflow — **editing the workflow
  re-generates** upscales; old caches simply go unused.

## 🎬 Live wallpaper (Wallpaper Engine)

Generate a short looping video from the hero art and set it as an animated
[Wallpaper Engine](https://www.wallpaperengine.io) background on the hero
display:

- **ComfyUI does the generating.** Paste any video workflow — the built-in
  default is LTX-2.5 first/last-frame looping (subtle ambient motion that
  returns to the art). Both formats work: Dev-Mode **Export API** JSON *or*
  a normal ComfyUI save (the new `nodes`/`links` format, including
  subgraphs — flattened automatically).
- **Placeholders** work exactly like the upscaling node: `{game}`, `{role}`,
  `{mood}`, `{theme_name}`, `{appearance}`, `{palette_mode}` + custom keys
  from your naming prompt's JSON shape. The default prompt leans on
  `{loop_prompt}` — add a `"loop_prompt"` key to your naming prompt's JSON
  contract (a per-game ambient-motion description) and the VLM authors each
  video individually; without it the placeholder drops out harmlessly.
- **Looping by construction**: every `LoadImage` node receives the hero
  image, so the first and last frames match. The **original** art is sent —
  never the upscale — since video diffusion downsamples to the workflow's
  output size anyway and a 5120 px upload is pure wait.
- **A fresh seed per clip** (default on): ComfyUI's "randomize" seed control
  is frontend-only, so the number saved in your workflow would be sent with
  every job and every clip would come out identical. The app rolls a new
  `seed` / `noise_seed` for each submission and logs it
  (`[livewall] random seed: noise_seed=412938475610`) so you can reproduce a
  good one. Linked seed inputs and dotted sub-keys like `sampling_mode.seed`
  are left untouched. Untick *Randomize the noise seed* to keep the workflow's
  fixed value.
- **The history graph shows what actually ran**: the workflow ComfyUI stores
  with each job has the uploaded image name and the real seed written into it,
  so *Open as workflow in a new tab* shows the frames the job used — not the
  template's stale default filename — and can be re-run.
- **Defer while gaming** (default on): generation queues while a game runs
  and drains when you stop — one video takes minutes of GPU, so it never
  fights your game for it.
- **Every hero gets a video.** In rotate mode all candidates are queued
  (one clip at a time, in the background — the pipeline never blocks for
  an hour) and the rotation interval swaps the Wallpaper Engine video
  between them. Turn *Make a video for every hero image* off to limit it
  to the active one.
- **Cached per hero**: one video per hero image (content-hashed) under
  `cache/<game>/livewall/`, never re-generated — delete its folder to force
  a redo. *Full refetch* wipes them with the rest of the cache.
- **Wallpaper Engine apply** (Windows): applied live via
  `-control openWallpaper` when WE is running, otherwise written into WE's
  `config.json` so it's active on its next launch. Target monitor defaults
  to the hero display; `livewall.we_monitor` overrides. On other platforms
  videos are generated and cached, just not applied.
- **Topaz finishing defaults**: the shipped `TopazVideoAI` node runs the
  **local** Topaz Video AI (no cloud credits): **×2 upscale** (the 2560×736
  render lands on 5120×1472), **frame interpolation on** (`apf-2`, 24 fps ×
  2.5 → 60 fps) and **`use_gpu` off** — the GPU encoder path trips the
  node's FFmpeg fallback (`Trailing option(s) found in the command`), so
  CPU-side finishing is the reliable setting. All values are plain in the
  workflow JSON.

## 🌈 RGB lighting

### SignalRGB (Windows)

**What you get:** every themed game switches your lighting to an effect
**generated from that game's palette**. In the default *per-game* scope each
game gets its own effect — *“Steam Theme - The Witcher 3”*, *“Steam Theme -
ELDEN RING”*, … — which you can tweak individually in SignalRGB's Customize
page; each game's file is only rewritten when that game re-themes, so your
tweaks survive. Prefer one shared effect? Set **Effect scope → single**.

**How it works (and why it's set up this way):**

- SignalRGB's local REST API can *apply* effects and *read* their settings,
  but **cannot change an effect's colors** — parameter writes are silently
  ignored. Effects, however, are just HTML/JS canvas files ("Lightscripts").
  So the pipeline **authors** one per game: `Steam Theme - <Game>.html`,
  skinned with that game's palette, written into your Effects folder, then
  applied by name over the API.
- **SignalRGB only discovers new files at launch.** So the pipeline also
  refreshes a shared `Steam Theme.html` mirror every run — that file was
  discovered long ago, so lighting still updates live the moment a new game
  is themed. After your next SignalRGB restart, the per-game files are
  discovered and applied directly. Net: no restarts needed for lighting to
  track games; a restart only unlocks the individually-named effects.

**Setup checklist:**

1. SignalRGB installed and running, local API reachable (default
   `http://localhost:16038`). Most API endpoints need **SignalRGB Pro** — if
   tests fail in the config UI, check that first.
2. Effects folder: `Documents\WhirlwindFX\Effects` by default —
   OneDrive-redirected Documents folders are detected automatically;
   `signalrgb.effects_dir` overrides.
3. **Restart SignalRGB once** after the first themed game, so it discovers
   the `Steam Theme.html` mirror. That's the only restart you ever need.
4. Enable **SignalRGB lighting sync** in Extras.

**Effect styles** (selectable per config, re-skinned per game from the
palette — accent + two dominant colors):

| Style | Look |
|---|---|
| `gradient` | Palette gradient sweeping across devices; direction selectable in the effect's own controls |
| `pulse` | Accent glow breathing outward from the center |
| `ripple` | Ambient expanding rings in palette colors |
| `rain` | Falling palette streaks with fading trails |
| `comet` | Bright accent bar sweeping with a palette trail |
| `solid` | Flat accent color, optional breathing |

Every generated effect includes a **keypress layer** — rings radiate from
the pressed key (the same `onCanvasTapped` hook SignalRGB's own keytap
effects use), toggleable per effect on the Customize page. Keypress input
needs **SignalRGB Pro** and a keyboard/keypad with an LED layout; strips and
fans just keep the ambient animation. Apply order is: per-game effect →
shared mirror → the stock effect named in `fallback_effect` (default
`"Solid Color"`). Set `custom_effect: false` to skip generation entirely and
always apply a named stock effect (e.g. `fallback_effect: "Ripple"` for a
stock Pro keytap effect). Accumulated per-game files live in your Effects
folder — delete any you don't want; they're only recreated if you replay
that game.

### OpenRGB (Linux)

SignalRGB doesn't exist on Linux; [OpenRGB](https://openrgb.org) is the
standard there. Its SDK server lets clients push per-LED colors:

1. `ujust openrgb install` on Bazzite (or your distro's OpenRGB package).
2. Run `openrgb --server` (add it to autostart).
3. Enable **OpenRGB lighting sync** in the config UI.

The palette is distributed across each device's LEDs (accent first) in its
Direct/Static mode. Best-effort: if the SDK server isn't running, the
pipeline logs it and moves on.

## ↩️ Restore & snapshots

The first time a theme is applied, your current wallpaper, accent color and
light/dark modes are snapshotted (`windows_backup.json` on Windows,
`desktop_backup.json` on Linux — gitignored, never overwritten). The
**Restore** button in the UI puts that snapshot back.

> [!NOTE]
> The snapshot is taken on *first apply*. If your desktop was already themed
> by Steam Theme before you looked at this, restore may look like "one of
> our themes". Fix the baseline: set Windows/KDE exactly how you want it,
> delete the backup file, and the next apply re-snapshots.

## 🎮 Non-Steam games (Epic, GOG, emulators)

Steam's API only sees Steam-launched games, so the app can watch processes
instead. Add one per line in the UI:

```
eldenring.exe | 1245620 | ELDEN RING
retroarch.exe |         | RetroArch
```

`process | appid (optional) | display name (optional)`. While the process
runs it wins over Steam detection; when it exits, theming returns to your
Steam game. An appid (from any Steam store page URL) gets proper Steam CDN +
SteamGridDB art; without one, art comes from a SteamGridDB name search with
a wallhaven fallback. Linux process names are matched against the executable
name (Wine/Proton `.exe` names work too).

## 🧰 CLI reference

```powershell
python main.py                # polling service (foreground, Ctrl+C to stop)
python main.py --once         # check once, theme if the game changed
python main.py --once --force # re-theme even if unchanged (uses cache)
python main.py --once --dry-run  # full pipeline, changes nothing
python main.py --appid 440    # theme a specific game by appid
python main.py --fetch-all    # Ultimate Fetch: cache art for the whole library
python main.py --fetch-all --upscale   # ...and upscale it (Topaz credits, or ComfyUI GPU time)
python main.py --reapply      # re-apply the current cached theme
python main.py --ui           # browser config page
python main.py --ui --port 8800
```

## 📁 Files & data

Everything the app writes stays inside its own folder:

| Path | Contents |
|---|---|
| `config.json` | your settings + API keys (gitignored, never committed) |
| `cache/<appid>/` | per-game art, upscales, palette, theme file, wallpapers |
| `cache/<appid>/image_prompts.json` | per-image VLM descriptions (keyed by content hash; delete to re-describe) |
| `cache/comfy_queue.json` | ComfyUI upscale jobs deferred while a game is running (drained automatically) |
| `cache/<appid>/livewall/` | looping wallpaper videos + their Wallpaper Engine `project.json` (per hero-image hash) |
| `cache/video_queue.json` | live-wallpaper jobs deferred while a game is running (drained automatically) |
| `state.json` | last themed game, manual hold (gitignored) |
| `state.json.lock` | OS-backed coordination lock shared by the service, UI, and CLI (gitignored) |
| `service.log` | what the service has been doing (gitignored) |
| `windows_backup.json` / `desktop_backup.json` | pre-app desktop snapshot |

## 🔒 Privacy & security

- **Your config file stays on the host.** `config.json` holds your Steam /
  SteamGridDB / Topaz / AI keys. It is gitignored, and saving restricts it to
  the current user (`0600` on POSIX; a protected, current-user-only DACL on
  Windows). Only the placeholder `config.example.json` is committed. The local
  UI can read these keys; enabling the full LAN UI also makes them available
  to authenticated LAN users, so share the credential only with trusted people.
- **The config UI is localhost-only by default.** It binds to `127.0.0.1`
  unless LAN access is explicitly enabled with a valid credential. Every
  request passes `Host`/`Origin` and `Sec-Fetch-Site` checks, blocking
  DNS-rebinding and cross-site/cross-port requests. LAN mode requires HTTP
  Basic Authentication; passwords are stored as PBKDF2-HMAC-SHA256 hashes and
  successful verification is cached in memory for five minutes so gallery
  images do not each trigger an expensive hash. The config API never returns
  the password hash. Basic Auth over HTTP is for trusted LANs only.
- **Config-supplied paths are sandboxed.** `cache_dir`, `state_file` and
  `log_file` must resolve inside the app folder (including symlinks), so a
  hostile config can't turn the log viewer into a file reader or the refetch
  button into a directory deleter.
- **Jobs are single-flight across processes.** The UI, background service,
  and CLI share an OS-backed lock; state/palette writes use unique temporary
  files and atomic replacement, so concurrent readers never see partial JSON.
- **Downloads are bounded.** Artwork and generated media use streamed reads,
  hard byte caps, HTTPS checks, and per-source error containment.
- **Machine-generated content is untrusted by default.** VLM theme names are
  control-character-stripped before entering INI-like files, palette colors
  are validated as `#RRGGBB` before being baked into anything SignalRGB
  executes, and the UI renders all server strings as text (never HTML).
- **Supply chain:** Dependabot watches the pip requirements and GitHub
  Actions workflows; CI runs the full test suite (including the guard tests
  above) on every push and pull request.

## 🧪 Development

```bash
python -m unittest discover -s tests -v   # 323 tests
```

- `wallpaper.py` — shared, platform-agnostic compositing
- `theme.py` / `linux_theme.py` — per-platform backends (same interface)
- `main.py` — orchestration; picks the backend via `sys.platform`
- `steamdetect.py` — detection (Steam API + per-platform now-playing)
- `artwork.py`, `palette.py`, `upscale.py` — fetch → palette → upscale
- `livewall.py` (+ `livewall_default_workflow.json`) — looping video wallpapers: graph-format flattening, ComfyUI submit, Wallpaper Engine apply
- `extras.py` (+ `srgb_effects.py`, `openrgb_sync.py`) — terminal + RGB
- `webui.py` / `webui.html` — config server + UI

The suite runs on **both Windows and Linux** — CI runs it on
`windows-latest` and `ubuntu-latest` for every push and PR. The `main`
branch is protected; outside changes arrive via pull requests and must pass
CI. Platform-specific tests skip cleanly on the other OS.

## 🩺 Troubleshooting

| Symptom | Fix |
|---|---|
| `config.json not found` on first run | Normal on a fresh checkout — run `python main.py --ui` and save once |
| Steam test says "no player returned" | Wrong API key or SteamID64; re-check both in the Steam section |
| Nothing themes even though the key works | The game must be *your* last-played (play it for a minute) or running; check the Activity log in the UI |
| UI won't open at 127.0.0.1:8765 | Something else uses the port: `python main.py --ui --port 8800` |
| Another PC cannot open the UI | Enable LAN access with a password, save, and restart `SteamThemeUI`; use the host PC's private IP and allow Python on Private networks in the firewall |
| LAN UI returns 401 | Use the configured LAN username/password. The full UI requires the credential when LAN listening is active |
| LAN UI returns 403 | Use a direct private IP or the host PC's name, not an arbitrary DNS/domain name; cross-origin requests are intentionally blocked |
| Wallpaper didn't change | `cache/` was deleted — use **Full refetch** in the UI (note: re-runs upscaling — Topaz credits or ComfyUI GPU time) |
| Windows theme looks "half applied" after unlock | Expected occasionally; the unlock task re-applies it. Re-run `python main.py --reapply` |
| SignalRGB lighting never changes | SignalRGB must be running with local API (Pro). Restart it once after the first theme so it discovers the effect files |
| SignalRGB test fails | Pro subscription, or check the API URL in Extras |
| OpenRGB "SDK server not reachable" | Run `openrgb --server` (and autostart it); check host/port in Extras |
| Topaz test/upscale fails | Key invalid or out of credits — the Test button only verifies the key |
| Video gen fails with a Topaz **licence** error (`Failed to configure output pad`, `许可证检查失败`) | The `TopazVideoAI` node always loads models from the **newer** `C:\ProgramData\Topaz Labs LLC\Topaz Video\models`, so an ffmpeg from the legacy `Topaz Video AI` install can't read them. Set the node's `topaz_ffmpeg_path` to `C:\Program Files\Topaz Labs LLC\Topaz Video` (the folder, not the exe) — or uncheck **Topaz finish**. The app now warns about this before submitting |
| Gallery is missing games | The gallery lists every cache folder that has artwork — a missing game was never fetched (run *Ultimate Fetch*, or play it once). *not themed yet* entries just need “Generate this theme” |
| ComfyUI test fails | ComfyUI must be installed and running at the host/port in the Upscaling section; the Test button checks reachability **and** your workflow JSON |
| ComfyUI upscales never seem to run | *Defer while gaming* is on (default): jobs queue while you play and drain when you stop — the log names every deferred job. Also check the per-image timeout |
| ComfyUI job fails on the GPU side | Read the log line (`comfy job failed: …`) — usually a model missing from ComfyUI (the built-in default needs SDXL + the 4x-UltraSharp upscaler) or an out-of-memory tile size |
| Live wallpaper never generates | *Defer while gaming* is on (default): it queues while you play and generates when you stop — the log names every queued job. Also check the ComfyUI host/port in the Live wallpaper section and that its workflow passes Test |
| Video generated but Wallpaper Engine doesn't show it | WE must be running for live apply (otherwise it's queued in WE's config for its next launch); if it lands on the wrong display, set an explicit Wallpaper Engine monitor in the config UI. Videos are published into WE's own `projects/myprojects/steam-theme/` folder |
| WE warns that a slideshow/Spotlight wallpaper will show over the live wallpaper | Steam Theme forces the Windows background mode to **Picture** on every apply (a slideshow repaints the desktop periodically and flashes over WE). If you set a slideshow yourself afterwards, the warning returns — switch Settings → Personalisation → Background back to a picture |
| The video takes ages to generate | Cost scales with frames × pixels: a 12 s loop at 2560×736 is 289 frames of 22B video diffusion — hours on modest GPUs. In the workflow JSON, the Duration, height and Frame Rate primitives are the levers; 5 s is ~121 frames. Generation runs in the background (queued while gaming), so slow is fine — just let it work |
| Linux: monitor names don't match | Use connector names (`HDMI-A-1`) — the Monitors section shows exactly what to match |
| Linux: `xrdb: Can't open display` in logs | Harmless Wayland-session noise from KDE tools; can be ignored |
| Linux: nothing happens in Game Mode | Theming targets the Plasma desktop session — the theme applies when you return to the desktop; detection still runs |
| Restore looks like a Steam Theme | The snapshot was taken after theming began — see the note in the Restore & snapshots section |

## 📜 Changelog

- **1.13.0** — **credential-protected LAN web UI**: General now has an opt-in
  LAN section with a username and 12+ character password. Only a PBKDF2 hash
  is stored; authentication compares derived hashes. The hash is omitted from
  browser config responses, and blank passwords preserve the stored credential.
  The listener binds to all IPv4 interfaces only when enabled with a valid
  credential. Every UI/API/art request requires login, and strict
  Host/Origin/Sec-Fetch-Site checks remain in place for direct private IPs and
  the host PC's name. Includes listener
  status/restart guidance and twelve Windows/Linux security regressions.
- **1.12.6** — **security hardening + Windows/cross-process concurrency**:
  integrates the full hardening pass (path/symlink containment, Konsole
  profile-injection protection, bounded streamed downloads, robust config/UI
  parsing, CI pinning, and dependency bounds) and updates to Pillow 13. The
  UI-only job lock is now an OS-backed `state.json.lock` shared with the
  service and CLI, with correct release after errors or process termination.
  State/config writes use collision-proof temporary files; saving config
  enforces current-user-only permissions on both POSIX and Windows. The
  Windows task installer prefers `.venv` to isolate app dependencies.
- **1.12.5** — **hero picks actually apply**: the gallery's hero picker ran
  `check_once(force=True)` without a target, so it re-detected the last-played
  app — usually Wallpaper Engine, which is on the exclude list — and returned
  before touching the theme being edited. `check_once` gained a
  `cache_key_override` that targets that exact cached theme (Steam appid or a
  custom cache key, named from its `palette.json`), skips detection entirely,
  and keeps the manual hold.
- **1.12.4** — **the history graph matches the job**: `extra_pnginfo.workflow`
  embedded the saved workflow verbatim, so a submitted job still displayed the
  template's default image (`hero_1_upscaled_…png`) in its `LoadImage` nodes
  even though the executed prompt used the uploaded hero. The embedded graph
  is now synced with the runtime values (`image`, `seed` / `noise_seed`,
  `filename_prefix`) for both the video and upscale paths, so *Open as workflow
  in a new tab* shows — and can re-run — exactly what happened.
- **1.12.3** — **random seeds for upscaling too**: the ComfyUI upscale path now
  rolls a fresh `seed` / `noise_seed` per image (new *Randomize the sampler
  seed* toggle in the Upscaling tab, default on) and logs it, matching the video
  path. Cached upscales are untouched — only new renders differ.
- **1.12.2** — **random seeds for video**: ComfyUI's "randomize" seed control is
  frontend-only, so the fixed `noise_seed` saved in the workflow was sent with
  every job and every clip came out identical. The app now rolls a fresh
  `seed` / `noise_seed` per submission (new *Randomize the noise seed* toggle,
  default on) and logs it so a good clip can be reproduced. Linked seed inputs
  and dotted sub-keys (`sampling_mode.seed`) are left alone.
- **1.12.1** — **legacy-Topaz guard**: the `TopazVideoAI` node resolves models
  itself and always prefers the newer `…\Topaz Video\models` folder, so an
  ffmpeg from the old `Topaz Video AI` install can't read them — the job dies
  with `Failed to configure output pad`, which the node reports as a **licence
  error** (very misleading). The app now spots that mismatch before submitting
  (definitively when ComfyUI is local, as a conditional hint when it's remote)
  and says so in the log and in the Live wallpaper **Test** result. The Test
  result also no longer claims the local Topaz node spends cloud credits.
- **1.12.0** — **per-image AI prompts + game-based theme names**. One VLM pass
  used to describe only the active hero, and that one description was reused for
  every hero candidate, the logo, the icon and every looping video — so
  `{positive_upscale_prompt}` could describe a completely different picture from
  the one being upscaled. Now every image gets its own VLM pass (content-hash
  cached in `cache/<game>/image_prompts.json`, so it's one call per image ever),
  and each deferred upscale/video job stores its own prompts. The *Describe each
  image separately* toggle (AI section, default on) restores the old
  one-per-game behaviour. Themes are also named after the game
  (`"The Witcher 3: Wild Hunt"`) instead of the AI's `theme_name`, which only
  ever described the hero.
- **1.11.1** — **editable jobs in ComfyUI's history**: every job the app
  submits now carries a real *graph* in `extra_data.extra_pnginfo.workflow`,
  so "Open as workflow in a new tab" actually restores the workflow. (An
  API-format blob in that field fails ComfyUI's graph validator **and**
  disables its API-prompt fallback, so the action used to silently open
  nothing.) A configured `Workflow → Save` JSON is embedded verbatim; an
  Export-API job is synthesized into a graph using ComfyUI's `/object_info`
  for correct input slots and widget values. The Upscaling node now also
  accepts a normal `Workflow → Save` JSON, like the Live wallpaper node.
- **1.11.0** — a hardening + UX pass:
  - **Background processing control** (Library tab): pause/resume/clear the
    deferred upscale + video drain while it works through the queue.
  - **Regenerate All** now **re-runs VLM naming** so renamed art gets a fresh
    name/mood, gained **pause/resume**, and reuses any existing upscale
    regardless of provider (no needless re-upscales of art you've already
    processed).
  - **VLM JSON persisted raw** and prompt keys recovered on cache passes, so
    custom naming-prompt keys keep flowing through as placeholders.
  - **Config UI reorganized** into a left sidebar with one tab per section.
  - **Live-wallpaper default workflow** rewritten to ComfyUI's Export-API
    format, its prompt now driven by the `{loop_prompt}` placeholder.
  - **Security & robustness sweep**: closed unclosed file handles, hardened
    `openrgb_sync` port parsing and Windows-Terminal/backup guards, clamped
    the poll interval, and tightened path sandboxing; added `ARCHITECTURE.md`.
  - 242 tests (was 237); CI now also compiles `livewall.py`.
- **1.10.3** — Live-wallpaper controls: a **Topaz-finish toggle** (off = bypass the local Topaz Video AI node and ship the raw diffusion video — no Topaz license needed), a clarified **"only the currently-displayed hero"** option, and **auto-unload of ComfyUI models from RAM/VRAM** after every generation (upscale and video, via ComfyUI's `/free` endpoint).
- **1.10.2** — ComfyUI: include editable workflow in history so "Open as workflow in a new tab" works for every job the app queues (upscale + live-wallpaper video).
- **1.10.1** — **the gallery shows every cached game**, not just the ones
  that were displayed: entries with artwork but no generated theme
  (Ultimate Fetch / Regenerate All) now appear as *not themed yet* — named
  from the Steam library (cached 10 min) or your custom-games list — and
  their button generates the theme from the cached art
  (`check_once(appid_override=…)`, no refetch needed). Themed entries still
  apply instantly; themed sort first, then alphabetical. 3 new tests (237
  total).
- **1.10.0** — **Regenerate All**: a maintenance pass over every theme in
  the cache. For each one it refetches absent artwork (gap-filling, so
  existing picks and candidates are untouched), runs the upscale pass for
  images without a cached result, and queues a looping video for every hero
  that doesn't have one yet. It never applies a theme, skips excluded
  appids, is fully idempotent (cancel and re-run freely) and lives in the
  Ultimate Fetch section with its own progress bar + cancel; Ultimate Fetch
  and Regenerate All refuse to run at the same time. Videos are only
  queued — the background worker renders them one at a time. `maybe_generate`
  gained an `apply=False` path so cache passes can't flip the wallpaper
  mid-walk, and upscales are queued (`upscale.queue_upscale`) rather than
  run inline, so the pass can't block for hours; non-ComfyUI upscale
  providers are skipped by this pass (only ComfyUI has a background
  queue). 13 new tests (234 total).
- **1.9.6** — **Topaz video finishing: ×2 upscale on**: the shipped
  `TopazVideoAI` node now upscales ×2 (2560×720 → 5120×1440) on top of the
  `apf-2` interpolation, staying CPU-side (`use_gpu` false) — with
  `use_gpu` on, the node's FFmpeg encoder fallback breaks
  (`Trailing option(s) found in the command` / *At least one output file
  must be specified*). It's the local Topaz Video AI, so this spends no
  cloud credits.
- **1.9.5** — **Topaz finishing defaults for video**: the shipped
  `TopazVideoAI` node now enables frame interpolation with the `apf-2`
  model (input 24 fps × 2.5 → 60 fps) and runs on the CPU (`use_gpu`
  false) so the local Topaz pass doesn't contend with the diffusion
  render on the same GPU; `enable_upscale` stays off. Locked in by
  assertions in the graph-conversion test.
- **1.9.4** — **a video for every hero image**: in rotate mode every hero
  candidate now gets its own looping clip (queued and rendered one at a
  time by a background worker, so a theme apply never blocks for an hour),
  and the rotation interval swaps the Wallpaper Engine video between them —
  necessary because the Windows wallpaper slideshow is pinned to Picture
  for WE coexistence. The queue is reconciled per game: stale jobs from old
  art are pruned and missing heroes queued. `livewall.all_heroes` (UI
  toggle, default on) limits it to the active hero. The drain also
  stands off while ComfyUI already has someone else's work queued. 12 new
  tests (221 total).
- **1.9.3** — **live wallpapers use the original hero art**: the video
  stage no longer uploads the upscaled hero (a 5120 px image is a slow
  upload and gets downsampled to the workflow's output size regardless).
  The pipeline passes the pre-upscale hero explicitly, and the module maps
  any `hero_N_upscaled_*` path back to its source file defensively. 209
  tests.
- **1.9.2** — **live wallpaper x Wallpaper Engine coexistence**: the video
  is now published into Wallpaper Engine's own `projects/myprojects/steam-theme/`
  tree (like WE's built-in video wallpapers) and applied as a video file —
  so a cache wipe or *Full refetch* can't orphan the wallpaper. Applying a
  theme now also forces Windows' modern desktop background mode to plain
  **Picture**: a Windows slideshow (`BackgroundType=2`) or Spotlight repaints
  the real desktop periodically and flashes over WE's animated layer — the
  exact thing WE warns about when both are installed (`WindowsSpotlight=0`
  was already in the .theme; the modern mode key is now re-asserted too).
  Also: hand-edited workflows with bare `{placeholder}` tokens are
  auto-quoted instead of failing as invalid JSON.
- **1.9.1** — **excluded utilities aren't games** (live-wallpaper edition):
  Steam's now-playing registry reports Wallpaper Engine as "running"
  while it sits in the tray — so every deferred upscale/video job thought
  a game was in progress and queued forever, never draining. Running
  apps on the exclude list no longer count as games for the defer gates
  (and can't release manual holds, as of 1.9.0's hold fix). The live-wallpaper
  queue also keeps only the newest job per game, so refetches that change
  the hero don't stack stale generations.
- **1.9.0** — **live wallpapers**: the hero art becomes a short looping
  video through a ComfyUI workflow and is installed as a Wallpaper Engine
  animated background on the hero display. Accepts both workflow formats —
  Dev-Mode Export API JSON *and* normal ComfyUI saves (the new
  `nodes`/`links` graph format, with subgraph flattening: boundary
  constants resolved by name, frontend-only widgets dropped, widget values
  filtered against the server's input specs at submit). The built-in
  default is LTX-2.5 first/last-frame looping (the attached workflow, with a
  placeholder-driven prompt and the Topaz video node's credit-spending
  upscale turned OFF by default). Placeholders `{game}`/`{role}`/`{mood}`/
  `{theme_name}`/… fill into workflow strings JSON-safely; every `LoadImage`
  gets the hero so the loop returns to the art. Videos are content-hash
  cached per hero and defer-while-gaming queues them like upscales; finished
  videos apply live via `-control openWallpaper` or via WE's config.json
  when it isn't running. Dynamic-combo widgets (dotted names like
  `resize_type.crop`) assemble into the API's nested `{"key", "inputs"}`
  shape instead of being dropped. The default prompt leans on a
  `{loop_prompt}` placeholder so the VLM can author the ambient motion per
  game. 22 new tests (197 total).
- **1.8.1** — **readable terminals, always**: the terminal scheme's text
  colors are now contrast-guaranteed against what's actually behind them —
  the foreground clears WCAG AA (4.5:1) against the *worst-case* region of
  the background-image blend, the image is dimmed (never brightened) when
  even pure white/black text couldn't clear AA over bright/dark art, ANSI
  colors are lightness-shifted (hue preserved) to 3:1 against the typical
  backdrop, and the cursor/selection accent gets the same treatment. Fixes
  theme art (e.g. bright skies) rendering terminal text invisible.
- **1.8.0** — **per-role ComfyUI workflows**: optional Export-API JSON
  overrides for hero / logo / icon (empty = the role uses the main
  workflow), each with its own upscale cache slot so editing one role only
  re-generates that role. New `{role}` placeholder for workflow strings and
  Topaz generative prompts. Deferred queue jobs re-resolve their cache slot
  against the *current* workflow at drain time, and jobs whose upscale
  already exists are dropped instead of re-run. Fix: the UI's *Reset to
  default workflow* / clearing an override now actually persists (the stale
  value survived a save before).
- **1.7.0** — **ComfyUI upscaling provider**: upscale artwork on your own
  GPU with any local ComfyUI workflow (paste the Export-API JSON; the
  built-in default is Ultimate SD Upscale). VLM placeholders
  (`{game}`, `{mood}`, …) are filled into workflow strings per game —
  JSON-safely, after parsing. *Defer while gaming* queues jobs so upscales
  never fight your game for the GPU; the queue drains when idle and the
  current theme re-applies itself with the crisp art. Test button validates
  connectivity + workflow structure without GPU work. Workflow edits change
  a content-hash cache key, so tweaking the workflow regenerates upscales.
- **1.6.0** — **Ultimate Fetch can upscale**: opt-in checkbox (or
  `--fetch-all --upscale`) runs the same credit-safe upscale pass a theme
  application does, per game — with a pre-flight estimate of pending images
  (no credits spent estimating), VLM-filled prompt placeholders when AI
  naming is on, and resume that never re-bills cached upscales. The theme
  pipeline's upscale logic was extracted into a shared helper both paths use.
- **1.5.3** — fix: a manual theme hold no longer dies after a redo button
  (Regenerate / Full refetch). The forced rerun deliberately ignores the
  detected game, but the post-run cleanup cleared the hold anyway, so the
  next poll reverted to the last-played game ~30 s later. Holds now
  survive redos and still release when you actually play something new.
- **1.5.2** — extra keys in the VLM's JSON answer are forwarded as Topaz
  prompt placeholders, so custom naming-prompt JSON shapes (e.g. a
  `"genre"` or `"art_style"` key) can steer generative upscaling.
  Strings pass through, numbers/booleans stringify, scalar lists
  comma-join; the five fixed placeholders keep their effective values.
- **1.5.1** — generative Topaz prompts accept the VLM's JSON values as
  placeholders: `{mood}`, `{theme_name}`, `{appearance}`, `{palette_mode}`
  alongside `{game}`. Unknown placeholders are dropped and logged instead of
  failing the run.
- **1.5.0** — **Ultimate Fetch**: pre-cache artwork for the entire Steam
  library from the config UI or `--fetch-all`, with a live progress bar,
  cancellation, and resume-on-rerun (complete caches are skipped). Fetch
  only — no upscaling, no theme application.
- **1.4.1** — downloads are normalized to genuine JPEG/PNG with matching
  extensions on arrival (Steam community icons are actually ICO files, some
  SGDB art is WebP/PNG-at-.jpg-names — the Topaz API 415-rejected them);
  existing caches are repaired in place on the next run. Fixes hero
  candidate lists accidentally including upscale cache files.
- **1.4.0** — hero artwork choice: up to 8 SteamGridDB hero candidates per
  game, a thumbnail picker on the current theme's gallery card, and a
  rotate mode (Windows `.theme` slideshow / Plasma slideshow plugin) with
  configurable interval and shuffle.
- **1.3.0** — custom AI naming prompts: editable prompt field in the config
  UI with the built-in default as a guide, `{game}`/`{colors}` placeholders,
  and automatic JSON-contract appending.
- **1.2.0** — Linux support (KDE Plasma 6 / Bazzite): per-screen wallpapers,
  Breeze dark/light + accent, Konsole, OpenRGB, systemd user services,
  cross-platform CI. Platform dispatch in the UI.
- **1.1.0** — theme gallery **manual holds**: applying an old theme no longer
  gets reverted by the poller; Re-apply/Regenerate/Refetch respect the hold.
- **1.0.0** — initial release: full pipeline, per-game SignalRGB effects
  (with the shared live-apply mirror), Windows Terminal, Topaz upscaling,
  VLM naming, config UI, scheduled tasks, security hardening.

## 📄 License

[MIT](LICENSE) — use it, fork it, change it; just keep the copyright notice.

---

**Credits:** built on top of [SteamGridDB](https://www.steamgriddb.com) (art),
the [Steam Web API](https://steamcommunity.com/dev) (library data),
[SignalRGB](https://www.signalrgb.com) and [OpenRGB](https://openrgb.org)
(lighting), [Topaz Gigapixel](https://www.topazlabs.com/gigapixel) (upscaling),
and KDE Plasma's theming stack. Not affiliated with Valve, WhirlwindFX, or
Topaz Labs.
