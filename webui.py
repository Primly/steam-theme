"""Browser-based configuration UI.

Zero-dependency (stdlib http.server), bound to localhost by default. Optional
credential-protected LAN access is configured under General → LAN web access.
  python main.py --ui        -> http://127.0.0.1:8765

API:
  GET  /api/config              current config.json
  POST /api/config              validate + atomically save config.json
  GET  /api/monitors            detected displays
  GET  /api/detect-steamid      SteamID64 from registry
  GET  /api/log?lines=200       tail of service.log
  POST /api/test/steam          {steam_api_key, steam_id64}
  POST /api/test/sgdb           {steamgriddb_api_key}
  POST /api/test/ai             {base_url, api_key, model}   (OpenAI-compatible)
  POST /api/test/topaz          {api_key}                    (auth check, no credits)
  POST /api/test/comfy          {host, port, workflow}       (connectivity + JSON, no GPU work)
  GET  /api/comfy-default-workflow   built-in default workflow (UI guide text)
  POST /api/test/livewall      {host, port, workflow}       (video workflow, no GPU work)
  GET  /api/livewall-default-workflow   built-in default video workflow
  POST /api/run-now             run the pipeline once in a background thread
  GET  /api/art?key&role&i      cached art; role=hero&i=N serves candidate N
  POST /api/hero-choice         {key, index} pick a hero candidate + regenerate
  POST /api/fetch-all           Ultimate Fetch: cache art for the whole library
                                ({"upscale": true} also upscales — Topaz credits)
  GET  /api/fetch-all-status    Ultimate Fetch progress
  POST /api/fetch-all-cancel    cancel a running Ultimate Fetch
  GET  /api/fetch-all-upscale-estimate   images an upscale pass would submit
  POST /api/regenerate-all      {videos}  repair every cached theme
  GET  /api/regenerate-all-status        Regenerate All progress
  POST /api/regenerate-all-cancel        cancel a running Regenerate All
  POST /api/regenerate-all-pause         pause a running Regenerate All
  POST /api/regenerate-all-resume        resume a paused Regenerate All
  GET  /api/background-status            deferred upscale/video drain status
  POST /api/background-pause             pause the background drain (state.json)
  POST /api/background-resume            resume the background drain
  POST /api/background-clear             discard queued upscale/video jobs
"""

import base64
import binascii
import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import socket
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import requests

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
HTML_PATH = os.path.join(BASE_DIR, "webui.html")

TOPAZ_BASE = "https://api.topazlabs.com/image/v1"

MAX_BODY_BYTES = 256 * 1024          # config JSON is a few KB; cap abuse
MAX_LOG_LINES = 1000
REDO_MODES = {"reapply", "regenerate", "refetch"}
LOCAL_HOSTNAMES = {"127.0.0.1", "localhost", "::1", "[::1]"}
LAN_NETWORKS = tuple(ipaddress.ip_network(n) for n in
                     ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",
                      "fc00::/7"))
LAN_USERNAME_DEFAULT = "admin"
LAN_PASSWORD_MIN = 12
PBKDF2_ITERATIONS = 600_000
AUTH_CACHE_SECONDS = 300
_AUTH_CACHE = {}
_AUTH_CACHE_LOCK = threading.Lock()
# Fast same-process rejection plus the OS-backed cross-process lock from
# main.pipeline_lock. Both UI jobs and the background poller use the latter,
# so they cannot race state.json, slides/, the cache, or theme application.
_PIPELINE_LOCK = threading.Lock()


def _spawn_locked(work, cfg=None):
    """Start work() under both pipeline locks; False means already busy.

    The worker releases both locks, including when work() raises. Acquiring
    the OS lock before answering lets the UI return 409 instead of claiming
    a job started while the service is busy.
    """
    if not _PIPELINE_LOCK.acquire(blocking=False):
        return False
    import main as app
    try:
        lock = app.pipeline_lock(
            cfg if cfg is not None else app.load_config(), blocking=False)
        lock.__enter__()
    except app.PipelineBusy:
        _PIPELINE_LOCK.release()
        return False
    except Exception:
        _PIPELINE_LOCK.release()
        raise

    def runner():
        try:
            work()
        finally:
            try:
                lock.__exit__(None, None, None)
            finally:
                _PIPELINE_LOCK.release()

    try:
        threading.Thread(target=runner, daemon=True).start()
    except RuntimeError:
        lock.__exit__(None, None, None)
        _PIPELINE_LOCK.release()
        return False
    return True


def load_config():
    # fresh checkout: serve example-config defaults until the user saves
    if not os.path.exists(CONFIG_PATH):
        import main as app
        return app.load_config()
    with open(CONFIG_PATH, encoding="utf-8") as f:
        return json.load(f)


def _lan_settings(cfg):
    raw = cfg.get("lan") if isinstance(cfg, dict) else {}
    if not isinstance(raw, dict):
        raw = {}
    username = raw.get("username")
    password_hash = raw.get("password_hash")
    return {
        "enabled": raw.get("enabled") is True,
        "username": (username.strip() if isinstance(username, str)
                     else LAN_USERNAME_DEFAULT),
        "password_hash": password_hash if isinstance(password_hash, str) else "",
    }


def _valid_lan_username(username):
    return (isinstance(username, str) and 1 <= len(username) <= 64
            and ":" not in username
            and not any(ord(c) < 32 or ord(c) == 127 for c in username))


def _password_parts(encoded):
    """Parse our versioned password format; never trust unbounded parameters."""
    try:
        algorithm, iterations, salt, digest = encoded.split("$")
        if algorithm != "pbkdf2_sha256" or int(iterations) != PBKDF2_ITERATIONS:
            return None
        salt = base64.b64decode(salt, validate=True)
        digest = base64.b64decode(digest, validate=True)
    except (AttributeError, ValueError, TypeError, binascii.Error):
        return None
    if len(salt) != 16 or len(digest) != 32:
        return None
    return salt, digest


def _hash_password(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt,
                                 PBKDF2_ITERATIONS)
    encode = lambda b: base64.b64encode(b).decode("ascii")
    return (f"pbkdf2_sha256${PBKDF2_ITERATIONS}${encode(salt)}$"
            f"{encode(digest)}")


def _verify_password(password, encoded):
    parts = _password_parts(encoded)
    if parts is None:
        return False
    salt, expected = parts
    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt,
                                 PBKDF2_ITERATIONS)
    return hmac.compare_digest(actual, expected)


def _lan_ready(settings):
    return (_valid_lan_username(settings["username"])
            and _password_parts(settings["password_hash"]) is not None)


def _public_config(cfg):
    """Config for the browser: never expose the reusable password hash."""
    out = dict(cfg)
    lan = _lan_settings(cfg)
    out["lan"] = {"enabled": lan["enabled"], "username": lan["username"],
                  "password_set": _password_parts(lan["password_hash"]) is not None}
    return out


def _host_allowed(value, lan_enabled):
    """Allow loopback, or only direct LAN IPs/this machine's name in LAN mode."""
    try:
        parsed = urlparse(value if "://" in value else f"//{value}")
        if parsed.username is not None or parsed.password is not None:
            return False
        hostname = (parsed.hostname or "").lower().rstrip(".")
        parsed.port  # validate a supplied port even when the caller ignores it
    except (ValueError, UnicodeError):
        return False
    if hostname in {h.rstrip(".") for h in LOCAL_HOSTNAMES}:
        return True
    if not lan_enabled or not hostname:
        return False
    machine = socket.gethostname().lower().rstrip(".")
    if machine and hostname in {machine, machine + ".local"}:
        return True
    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        return False  # arbitrary DNS names remain a rebinding risk
    return any(address in network for network in LAN_NETWORKS
               if address.version == network.version)


def _secure_config_file(path):
    """Restrict config.json to the current OS user before it is installed.

    chmod sets the POSIX mode. Windows ignores those permission bits, so use
    a protected DACL containing only the current process user's SID instead.
    Scheduled tasks and the UI run as that same user and retain full access.
    """
    if os.name != "nt":
        os.chmod(path, 0o600)
        return
    import ntsecuritycon
    import win32api
    import win32con
    import win32security

    token = win32security.OpenProcessToken(
        win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
    try:
        user_sid = win32security.GetTokenInformation(
            token, win32security.TokenUser)[0]
    finally:
        token.Close()
    dacl = win32security.ACL()
    dacl.AddAccessAllowedAce(win32security.ACL_REVISION,
                             ntsecuritycon.FILE_ALL_ACCESS, user_sid)
    descriptor = win32security.SECURITY_DESCRIPTOR()
    descriptor.SetSecurityDescriptorDacl(1, dacl, 0)
    win32security.SetFileSecurity(
        path,
        win32security.DACL_SECURITY_INFORMATION
        | win32security.PROTECTED_DACL_SECURITY_INFORMATION,
        descriptor)


def save_config(cfg):
    if not isinstance(cfg, dict):
        raise ValueError("config must be a JSON object")
    # path-like settings must stay inside the app directory — a hostile value
    # here would otherwise turn /api/log into an arbitrary file read and the
    # refetch handler into an arbitrary directory delete
    import main as app
    for key, default in (("cache_dir", "cache"), ("state_file", "state.json"),
                         ("log_file", "service.log")):
        val = cfg.get(key)
        if val:
            try:
                app.safe_join(BASE_DIR, val)
            except ValueError:
                raise ValueError(f"{key!r} must be a path inside the app folder")

    old = (_lan_settings(load_config()) if os.path.exists(CONFIG_PATH)
           else _lan_settings({}))
    raw_lan = cfg.get("lan")
    if raw_lan is None:
        lan = old
    else:
        if not isinstance(raw_lan, dict):
            raise ValueError("lan must be a JSON object")
        enabled = raw_lan.get("enabled", False)
        if not isinstance(enabled, bool):
            raise ValueError("lan.enabled must be true or false")
        username = raw_lan.get("username", LAN_USERNAME_DEFAULT)
        if not isinstance(username, str):
            raise ValueError("lan.username must be a string")
        lan = _lan_settings({"lan": {"enabled": enabled,
                                    "username": username}})
        new_password = raw_lan.get("password", "")
        if not isinstance(new_password, str):
            raise ValueError("lan.password must be a string")
        if new_password:
            if (len(new_password) < LAN_PASSWORD_MIN or len(new_password) > 256
                    or not new_password.strip()):
                raise ValueError(
                    f"LAN password must be {LAN_PASSWORD_MIN}–256 characters")
            lan["password_hash"] = _hash_password(new_password)
        else:
            # The browser never receives the old hash. Blank means unchanged.
            lan["password_hash"] = old["password_hash"]
    if not _valid_lan_username(lan["username"]):
        raise ValueError("LAN username must be 1–64 characters and contain no colon")
    if lan["enabled"] and not _lan_ready(lan):
        raise ValueError("set a LAN password before enabling LAN access")

    cfg = dict(cfg)
    cfg["lan"] = lan
    # config.json holds every API key: private temp file, owner-only ACL/mode,
    # then an atomic replacement that concurrent readers never see partially.
    app._atomic_json_write(CONFIG_PATH, cfg,
                           before_replace=_secure_config_file)
    return {"lan_restart_required": old["enabled"] != lan["enabled"]}


# ------------------------------------------------------------------- testers

def test_steam(body):
    import steamdetect
    key, sid = body.get("steam_api_key", ""), body.get("steam_id64", "")
    if not sid:
        sid = steamdetect.get_steam_id64() or ""
    t = time.time()
    r = requests.get(
        "https://api.steampowered.com/ISteamUser/GetPlayerSummaries/v2/",
        params={"key": key, "steamids": sid}, timeout=15)
    r.raise_for_status()
    players = r.json().get("response", {}).get("players") or []
    if not players:
        return {"ok": False, "error": "no player returned — check key and SteamID64"}
    p = players[0]
    return {"ok": True, "latency_ms": round((time.time() - t) * 1000),
            "detail": f"{p.get('personaname')} ({p.get('steamid')})"}


def test_sgdb(body):
    t = time.time()
    r = requests.get("https://www.steamgriddb.com/api/v2/search/autocomplete/quasimorph",
                     headers={"Authorization": f"Bearer {body.get('steamgriddb_api_key', '')}"},
                     timeout=15)
    if r.status_code in (401, 403):
        return {"ok": False, "error": f"HTTP {r.status_code} — invalid API key"}
    r.raise_for_status()
    n = len(r.json().get("data") or [])
    return {"ok": True, "latency_ms": round((time.time() - t) * 1000),
            "detail": f"key valid, search returned {n} results"}


def test_ai(body):
    """OpenAI-compatible: list models, then a 1-token chat completion."""
    base = (body.get("base_url") or "").rstrip("/")
    if urlparse(base).scheme not in ("http", "https"):
        return {"ok": False, "error": "base_url must be an http(s) URL"}
    key = body.get("api_key") or ""
    model = body.get("model") or ""
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    out = {"ok": False}
    t = time.time()
    try:
        r = requests.get(base + "/models", headers=headers, timeout=10)
        if r.status_code == 200:
            ids = [m.get("id") for m in r.json().get("data", []) if m.get("id")]
            out["models"] = ids
    except requests.RequestException:
        pass  # some servers don't implement /models; chat test is authoritative
    try:
        r = requests.post(base + "/chat/completions", headers=headers, timeout=45,
                          json={"model": model,
                                "messages": [{"role": "user",
                                              "content": "Reply with exactly: ok"}],
                                "max_tokens": 8, "temperature": 0})
        if r.status_code != 200:
            out["error"] = f"chat HTTP {r.status_code}: {r.text[:300]}"
            return out
        reply = r.json()["choices"][0]["message"]["content"]
        out.update(ok=True, latency_ms=round((time.time() - t) * 1000),
                   detail=f"model '{model}' replied: {reply.strip()!r}")
        return out
    except requests.RequestException as e:
        out["error"] = f"unreachable: {e}"
        return out


def test_topaz(body):
    """Auth check that uses NO credits: POST /enhance/async with no image.
    A valid key gets a 4xx validation error; an invalid key gets 401/403."""
    key = body.get("api_key") or ""
    t = time.time()
    try:
        r = requests.post(TOPAZ_BASE + "/enhance/async",
                          headers={"X-API-Key": key}, timeout=20)
    except requests.RequestException as e:
        return {"ok": False, "error": f"unreachable: {e}"}
    ms = round((time.time() - t) * 1000)
    if r.status_code in (401, 403):
        return {"ok": False, "latency_ms": ms,
                "error": f"HTTP {r.status_code} — API key rejected"}
    return {"ok": True, "latency_ms": ms,
            "detail": f"key accepted (HTTP {r.status_code} on purposefully-empty job; "
                      "no image was processed, no credits used)"}


def test_comfy(body):
    """ComfyUI connectivity + workflow validation. No GPU work is submitted —
    GET /system_stats for reachability, then a structural check of the
    Export-API JSON (must contain LoadImage + SaveImage nodes)."""
    import re as _re
    host = str(body.get("host") or "127.0.0.1").strip()
    if not _re.fullmatch(r"[A-Za-z0-9.\-]+", host):
        return {"ok": False, "error": f"bad host {host!r}"}
    raw_port = body.get("port")
    try:
        port = int(raw_port) if raw_port not in (None, "") else 8188
    except (TypeError, ValueError):
        return {"ok": False, "error": "bad port"}
    if not 1 <= port <= 65535:
        return {"ok": False, "error": "bad port"}
    base = f"http://{host}:{port}"
    t = time.time()
    try:
        r = requests.get(base + "/system_stats", timeout=8)
    except requests.RequestException as e:
        return {"ok": False, "error": f"unreachable: {e}"}
    if r.status_code != 200:
        return {"ok": False,
                "error": f"HTTP {r.status_code} from /system_stats"}
    ms = round((time.time() - t) * 1000)
    gpu = ""
    try:
        devs = r.json().get("devices") or []
        if devs:
            gpu = devs[0].get("name", "")
    except ValueError:
        pass
    import upscale as _up
    _, werr = _up.validate_workflow(body.get("workflow") or "")
    if werr:
        return {"ok": False, "error":
                f"connected ({gpu or 'ComfyUI up'}) but workflow: {werr}"}
    overrides = body.get("workflows")
    if isinstance(overrides, dict):
        for role in ("hero", "logo", "icon"):
            rw = str(overrides.get(role) or "").strip()
            if not rw:
                continue
            _, rerr = _up.validate_workflow(rw)
            if rerr:
                return {"ok": False, "error":
                        f"connected ({gpu or 'ComfyUI up'}) but {role} "
                        f"workflow: {rerr}"}
    return {"ok": True, "latency_ms": ms,
            "detail": f"connected — {gpu or 'ComfyUI is up'}; workflow OK "
                      "(LoadImage + SaveImage found)"}


def test_livewall(body):
    """Live-wallpaper ComfyUI connectivity + workflow validation. No GPU
    work is submitted — GET /system_stats for reachability, then a
    structural check of the video workflow (both formats accepted, graph
    format is flattened: needs LoadImage and a video output or a wireable
    terminal IMAGE)."""
    import re as _re
    import livewall as _lw
    host = str(body.get("host") or "127.0.0.1").strip()
    if not _re.fullmatch(r"[A-Za-z0-9.\-]+", host):
        return {"ok": False, "error": f"bad host {host!r}"}
    raw_port = body.get("port")
    try:
        port = int(raw_port) if raw_port not in (None, "") else 8188
    except (TypeError, ValueError):
        return {"ok": False, "error": "bad port"}
    if not 1 <= port <= 65535:
        return {"ok": False, "error": "bad port"}
    base = f"http://{host}:{port}"
    t = time.time()
    try:
        r = requests.get(base + "/system_stats", timeout=8)
    except requests.RequestException as e:
        return {"ok": False, "error": f"unreachable: {e}"}
    if r.status_code != 200:
        return {"ok": False, "error": f"HTTP {r.status_code} from /system_stats"}
    ms = round((time.time() - t) * 1000)
    gpu = ""
    try:
        devs = r.json().get("devices") or []
        if devs:
            gpu = devs[0].get("name", "")
    except ValueError:
        pass
    api, werr = _lw.validate_workflow(body.get("workflow") or "",
                                      body.get("topaz_finish", True))
    if werr:
        return {"ok": False, "error":
                f"connected ({gpu or 'ComfyUI up'}) but workflow: {werr}"}
    n_topaz = sum(1 for n in api.values()
                  if n.get("class_type") == "TopazVideoAI"
                  and n.get("inputs", {}).get("enable_upscale"))
    detail = (f"connected — {gpu or 'ComfyUI is up'}; workflow OK "
              f"({len(api)} nodes incl. subgraph flattening; video output "
              "found; placeholders supported)")
    if n_topaz:
        detail += (f" — note: {n_topaz} TopazVideoAI node(s) run the LOCAL "
                   "Topaz install (no cloud credits); Topaz must be licensed "
                   "on that machine")
    warn = _lw.topaz_path_warning(api, base)
    if warn:
        detail += f" — WARNING: {warn}"
    return {"ok": True, "latency_ms": ms, "detail": detail}


TESTS = {"steam": test_steam, "sgdb": test_sgdb, "ai": test_ai,
         "topaz": test_topaz, "comfy": test_comfy,
         "livewall": test_livewall}

# Ultimate Fetch progress (single worker at a time; written by its thread,
# read by the status endpoint — plain dict swaps are GIL-atomic enough here)
FETCH_ALL = {"running": False, "done": 0, "total": 0, "current": "",
             "cancel_requested": False, "stats": None, "error": None,
             "upscale": False}

# Regenerate All (cached themes: refetch gaps, upscales, hero videos)
REGEN = {"running": False, "done": 0, "total": 0, "current": "",
         "cancel_requested": False, "paused": False, "stats": None,
         "error": None, "videos": True}


_NAMES = {"at": 0.0, "map": {}}


def _game_names(cfg):
    """cache-key -> game name for gallery tiles, cached for 10 minutes.
    Steam library covers appid keys; custom_games covers custom_<slug>."""
    import time as _t
    now = _t.time()
    if _NAMES["map"] and now - _NAMES["at"] < 600:
        return _NAMES["map"]
    import re as _re
    import main as app
    names = {}
    try:
        steam_key = cfg.get("steam_api_key")
        if steam_key:
            sid = cfg.get("steam_id64") or app.steamdetect.get_steam_id64()
            for g in app.steamdetect.get_owned_games(steam_key, sid):
                if g.get("appid"):
                    names[str(g["appid"])] = g.get("name") or ""
    except Exception:
        pass
    for g in cfg.get("custom_games") or []:
        if not isinstance(g, dict) or not isinstance(g.get("name"), str) \
                or not g["name"]:
            continue
        slug = "custom_" + _re.sub(r"[^a-z0-9]+", "-",
                                    g["name"].lower()).strip("-")
        names[slug] = g["name"]
    _NAMES.update(at=now, map=names)
    return names


def _gallery():
    """Every cached theme for the UI gallery — themed entries AND games
    whose art is cached but that were never displayed (Ultimate Fetch)."""
    import main as app
    import artwork
    cfg = app.load_config()
    root = app.cfg_path(cfg, "cache_dir", "cache")
    items = []
    try:
        entries = sorted(os.listdir(root))
    except OSError:
        return items
    state = app.load_state(cfg)
    current = str(state.get("last_cache_key") or state.get("last_appid") or "")
    names = _game_names(cfg)
    for entry in entries:
        try:
            folder = app.safe_join(root, entry)
        except ValueError:
            continue
        if not os.path.isdir(folder):
            continue
        cands = artwork.hero_candidates(folder)
        try:
            with open(os.path.join(folder, "palette.json"),
                      encoding="utf-8") as f:
                p = json.load(f)
            if not isinstance(p, dict):
                p = {}
        except (OSError, ValueError):
            p = {}
        if not cands and not p:
            continue   # no art and never themed: nothing to show
        themed = bool(p) and os.path.exists(
            os.path.join(folder, app.theme_mod.THEME_FILENAME))
        game = str(p.get("game_name") or names.get(entry)
                   or (f"app {entry}" if entry.isdigit() else entry))
        items.append({
            "key": entry,
            "theme_name": p.get("theme_name") or game,
            "game_name": game,
            "themed": themed,
            "accent": p.get("accent"),
            "appearance": p.get("appearance"),
            "has_art": bool(cands),
            "hero_count": len(cands),
            "hero_active": artwork.hero_choice(folder),
            "current": entry == current,
        })
    # themed first, then alphabetical by game name
    items.sort(key=lambda t: (not t["themed"], t["game_name"].lower()))
    return items


# -------------------------------------------------------------------- server

class Handler(BaseHTTPRequestHandler):
    server_version = "SteamThemeUI/1.0"
    # socket timeout: a client dribbling a declared body must not pin a worker
    # thread forever (the size cap alone doesn't help — the block is in read)
    timeout = 15

    def _send(self, code, obj=None, content_type="application/json", raw=None,
              extra_headers=None):
        body = raw if raw is not None else json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for name, value in (extra_headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        """Parse the JSON request body. Returns None when the body is absent,
        unreadable, or over the size cap — callers must reject the request
        rather than treating it as an empty object."""
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return None
        if n <= 0 or n > MAX_BODY_BYTES:
            # drain a bounded amount so the client can actually read our 400
            # (closing with unread request data triggers a TCP RST on Windows
            # and the response is lost)
            self.close_connection = True
            remaining = min(max(n, 0), 4 * 1024 * 1024)
            try:
                while remaining > 0:
                    chunk = self.rfile.read(min(65536, remaining))
                    if not chunk:
                        break
                    remaining -= len(chunk)
            except OSError:
                pass
            return None
        try:
            data = json.loads(self.rfile.read(n))
            return data if isinstance(data, (dict, list)) else None
        except (OSError, ValueError, RecursionError):
            # OSError: socket timeout/reset mid-read; ValueError: bad JSON or
            # encoding; RecursionError: pathologically nested JSON
            return None

    def _lan_active(self, cfg):
        settings = _lan_settings(cfg)
        active = settings["enabled"] and _lan_ready(settings)
        # The listen address changes only at process startup. Until then, a
        # newly-enabled credential is not demanded from the local Save & apply
        # request; disabling still closes LAN access immediately in the guard.
        mode = getattr(self.server, "lan_mode", None)
        return active if mode is None else bool(mode and active)

    def _local_only(self, cfg=None):
        """DNS-rebinding / CSRF guard for both loopback and optional LAN mode.

        Host is loopback-only by default. LAN mode additionally accepts direct
        RFC1918/ULA addresses and this machine's hostname, never arbitrary DNS
        names. Origin must be the exact HTTP origin being requested, which also
        stops compromised apps on other local/LAN ports from POSTing here.
        """
        cfg = load_config() if cfg is None else cfg
        port = self.server.server_address[1]
        host_value = self.headers.get("Host", "")
        if not _host_allowed(host_value, self._lan_active(cfg)):
            return False
        try:
            host = urlparse(f"//{host_value}")
            if (host.path or host.query or host.fragment
                    or (host.port or 80) != port):
                return False
            hostname = (host.hostname or "").lower().rstrip(".")
        except (ValueError, UnicodeError):
            return False

        origin = self.headers.get("Origin")
        if origin:
            try:
                parsed = urlparse(origin)
                origin_host = (parsed.hostname or "").lower().rstrip(".")
                if (parsed.scheme.lower() != "http"
                        or parsed.username is not None
                        or parsed.password is not None or parsed.path
                        or parsed.query or parsed.fragment
                        or (parsed.port or 80) != port
                        or origin_host != hostname):
                    return False
            except (ValueError, UnicodeError):
                return False
        if (self.headers.get("Sec-Fetch-Site") or "").lower() == "cross-site":
            return False
        return True

    def _authenticated(self, cfg=None):
        cfg = load_config() if cfg is None else cfg
        if not self._lan_active(cfg):
            return True
        settings = _lan_settings(cfg)
        authorization = self.headers.get("Authorization", "")
        cache_material = (authorization.encode("utf-8", "replace") + b"\0"
                          + settings["username"].encode("utf-8") + b"\0"
                          + settings["password_hash"].encode("ascii", "replace"))
        cache_key = hashlib.sha256(cache_material).digest()
        now = time.monotonic()
        with _AUTH_CACHE_LOCK:
            if _AUTH_CACHE.get(cache_key, 0) > now:
                return True
            _AUTH_CACHE.pop(cache_key, None)

        try:
            scheme, separator, token = authorization.partition(" ")
            if scheme.lower() != "basic" or not separator:
                return False
            decoded = base64.b64decode(token, validate=True).decode("utf-8")
            username, separator, password = decoded.partition(":")
            if not separator:
                return False
        except (ValueError, UnicodeError, binascii.Error):
            return False
        user_ok = hmac.compare_digest(username.encode("utf-8"),
                                      settings["username"].encode("utf-8"))
        password_ok = _verify_password(password, settings["password_hash"])
        if not (user_ok and password_ok):
            return False

        # Browsers send Basic credentials on every image/API request. Cache a
        # digest of the verified header briefly instead of running PBKDF2 for
        # every thumbnail. Changing username/password produces a different key.
        with _AUTH_CACHE_LOCK:
            expired = [key for key, expiry in _AUTH_CACHE.items() if expiry <= now]
            for key in expired:
                _AUTH_CACHE.pop(key, None)
            if len(_AUTH_CACHE) >= 16:
                _AUTH_CACHE.pop(min(_AUTH_CACHE, key=_AUTH_CACHE.get), None)
            _AUTH_CACHE[cache_key] = now + AUTH_CACHE_SECONDS
        return True

    def _auth_challenge(self):
        self.close_connection = True
        self._send(401, {"ok": False, "error": "authentication required"},
                   extra_headers={"WWW-Authenticate":
                                  'Basic realm="Steam Theme", charset="UTF-8"'})

    def log_message(self, *a):
        pass  # quiet

    # ---- GET
    def do_GET(self):
        cfg = load_config()
        if not self._local_only(cfg):
            self._send(403, {"error": "forbidden: invalid host or origin"})
            return
        if not self._authenticated(cfg):
            self._auth_challenge()
            return
        path = self.path.split("?")[0]
        if path == "/":
            with open(HTML_PATH, "rb") as f:
                self._send(200, content_type="text/html; charset=utf-8", raw=f.read())
        elif path == "/api/config":
            self._send(200, _public_config(cfg))
        elif path == "/api/monitors":
            try:
                import main as app
                self._send(200, {"ok": True,
                                 "monitors": app.theme_mod.enumerate_monitors()})
            except Exception as e:
                self._send(200, {"ok": False, "error": str(e), "monitors": []})
        elif path == "/api/detect-steamid":
            import steamdetect
            self._send(200, {"steam_id64": steamdetect.get_steam_id64()})
        elif path == "/api/state":
            import main as app
            cfg = app.load_config()
            state = app.load_state(cfg)
            state["version"] = app.__version__
            state["platform"] = sys.platform
            state["lan_enabled"] = _lan_settings(cfg)["enabled"]
            state["lan_listening"] = self._lan_active(cfg)
            state["theme_name"] = None
            cache_key = str(state.get("last_cache_key")
                            or state.get("last_appid") or "")
            try:
                pal = app.safe_join(app.cfg_path(cfg, "cache_dir", "cache"),
                                    cache_key, "palette.json")
                with open(pal, encoding="utf-8") as f:
                    state["theme_name"] = json.load(f).get("theme_name")
            except (OSError, ValueError, json.JSONDecodeError):
                pass
            self._send(200, state)
        elif path == "/api/gallery":
            self._send(200, {"ok": True, "themes": _gallery()})
        elif path == "/api/fetch-all-status":
            self._send(200, dict(FETCH_ALL))
        elif path == "/api/regenerate-all-status":
            self._send(200, dict(REGEN))
        elif path == "/api/background-status":
            import main as app
            import upscale as _up
            cfg = app.load_config()
            state = app.load_state(cfg)
            up_q = vq = 0
            try:
                q = json.load(open(_up._queue_file(cfg), encoding="utf-8"))
                up_q = len(q) if isinstance(q, list) else 0
            except (OSError, json.JSONDecodeError):
                pass
            try:
                import livewall as _lw
                q = json.load(open(_lw._queue_file(cfg), encoding="utf-8"))
                vq = len(q) if isinstance(q, list) else 0
            except (OSError, json.JSONDecodeError):
                pass
            self._send(200, {"ok": True,
                             "paused": bool(state.get("pause_background")),
                             "upscales": up_q, "videos": vq})
        elif path == "/api/comfy-default-workflow":
            import upscale as _up
            self._send(200, {"ok": True, "workflow": _up.DEFAULT_COMFY_WORKFLOW})
        elif path == "/api/livewall-default-workflow":
            import livewall as _lw
            self._send(200, {"ok": True,
                             "workflow": _lw.default_workflow()})
        elif path == "/api/fetch-all-upscale-estimate":
            import main as app
            try:
                est = app.upscale_pending_estimate(app.load_config(),
                                                   lambda m: None)
                self._send(200, {"ok": True, **est})
            except Exception as e:
                self._send(500, {"ok": False, "error": str(e)})
        elif path == "/api/art":
            import artwork
            import main as app
            q = parse_qs(urlparse(self.path).query)
            key, role = q.get("key", [""])[0], q.get("role", ["hero"])[0]
            if role not in ("hero", "logo", "icon"):
                self._send(400, {"error": "bad role"})
                return
            raw_i = q.get("i", [""])[0]
            idx = None
            if raw_i:
                try:
                    idx = int(raw_i)
                except ValueError:
                    self._send(400, {"error": "bad index"})
                    return
            try:
                cache = app.safe_join(
                    app.cfg_path(load_config(), "cache_dir", "cache"), key)
                if role == "hero":
                    cands = artwork.hero_candidates(cache)
                    img = (cands[idx] if idx is not None and 0 <= idx < len(cands)
                           else artwork.active_hero(cache) if idx is None else None)
                else:
                    # normalized on download: logo/icon are .jpg or .png
                    img = next((os.path.join(cache, f"{role}{e}")
                                for e in (".jpg", ".png")
                                if os.path.exists(os.path.join(cache, f"{role}{e}"))),
                               None)
                if not img:
                    raise OSError("no such candidate")
                with open(img, "rb") as f:
                    data = f.read()
                ctype = ("image/png" if img.lower().endswith(".png")
                         else "image/jpeg")
                self._send(200, content_type=ctype, raw=data)
            except (OSError, ValueError):
                self._send(404, {"error": "no art"})
        elif path == "/api/log":
            import main as app
            try:
                lines = max(1, min(int(parse_qs(urlparse(self.path).query)
                                       .get("lines", [200])[0]), MAX_LOG_LINES))
            except ValueError:
                lines = 200
            log_path = app.cfg_path(load_config(), "log_file", "service.log")
            try:
                with open(log_path, encoding="utf-8", errors="replace") as f:
                    tail = f.readlines()[-lines:]
                self._send(200, {"ok": True, "log": "".join(tail)})
            except OSError:
                self._send(200, {"ok": False, "log": "(no log yet)"})
        else:
            self._send(404, {"error": "not found"})

    # ---- POST
    def do_POST(self):
        cfg = load_config()
        if not self._local_only(cfg):
            self._send(403, {"error": "forbidden: invalid host or origin"})
            return
        if not self._authenticated(cfg):
            self._auth_challenge()
            return
        path = self.path.split("?")[0]
        body = self._body()
        if body is None:
            self._send(400, {"ok": False, "error": "missing or invalid JSON body"})
            return
        if path == "/api/config":
            try:
                result = save_config(body)
                self._send(200, {"ok": True, **result})
            except Exception as e:
                self._send(400, {"ok": False, "error": str(e)})
        elif path.startswith("/api/test/"):
            kind = path.rsplit("/", 1)[-1]
            fn = TESTS.get(kind)
            if not fn:
                self._send(404, {"error": "unknown test"})
                return
            try:
                self._send(200, fn(body))
            except Exception as e:
                self._send(200, {"ok": False, "error": str(e)})
        elif path == "/api/redo":
            mode = body.get("mode", "regenerate")
            if mode not in REDO_MODES:
                self._send(400, {"ok": False, "error": f"unknown redo mode {mode!r}"})
                return

            def work():
                import shutil
                import main as app
                cfg = app.load_config()
                log = app._log_factory(cfg)
                state = app.load_state(cfg)
                cache_key = str(state.get("last_cache_key")
                                or state.get("last_appid") or "")
                try:
                    if mode == "reapply":
                        app.reapply(cfg, log)
                        return
                    if mode == "refetch" and cache_key:
                        target = app.safe_join(
                            app.cfg_path(cfg, "cache_dir", "cache"), cache_key)
                        shutil.rmtree(target, ignore_errors=True)
                        log(f"redo: cleared cache for {cache_key} "
                            "(art + upscales will be re-created)")
                    app.check_once(cfg, log, force=True)
                except Exception as e:
                    log(f"redo error: {e}")
            if not _spawn_locked(work):
                self._send(409, {"ok": False,
                                 "error": "a pipeline run is already in progress"})
                return
            self._send(200, {"ok": True, "detail": f"{mode} started; watch the log"})
        elif path == "/api/hero-choice":
            import re as _re
            import artwork
            key = str(body.get("key") or "")
            if not _re.fullmatch(r"[A-Za-z0-9._-]+", key) or not key.strip("."):
                self._send(400, {"ok": False, "error": "bad theme key"})
                return
            try:
                index = int(body.get("index"))
            except (TypeError, ValueError):
                self._send(400, {"ok": False, "error": "bad index"})
                return
            import main as app
            cfg = app.load_config()
            state = app.load_state(cfg)
            current = str(state.get("last_cache_key")
                          or state.get("last_appid") or "")
            if key != current:
                self._send(400, {"ok": False,
                                 "error": "hero picks apply to the current theme "
                                          "— apply this theme from the gallery first"})
                return
            try:
                cache = app.safe_join(app.cfg_path(cfg, "cache_dir", "cache"), key)
                artwork.set_hero_choice(cache, index)
            except ValueError as e:
                self._send(400, {"ok": False, "error": str(e)})
                return

            def work():
                log = app._log_factory(cfg)
                log(f"hero choice: candidate #{index + 1} selected for {key} "
                    "— regenerating the theme")
                try:
                    # regenerate THE theme this pick belongs to — never the
                    # detected game (Wallpaper Engine is excluded and would
                    # abort the run before reaching the theme)
                    app.check_once(cfg, log, force=True,
                                   cache_key_override=key)
                except Exception as e:
                    log(f"hero-choice regenerate error: {e}")
            if not _spawn_locked(work, cfg):
                self._send(409, {"ok": False,
                                 "error": "a pipeline run is already in progress"})
                return
            self._send(200, {"ok": True,
                             "detail": f"hero #{index + 1} selected — regenerating "
                                       "(a new hero may need one upscale; watch the log)"})
        elif path == "/api/regenerate-all":
            if REGEN["running"]:
                self._send(409, {"ok": False,
                                 "error": "Regenerate All is already "
                                          "running"})
                return
            if FETCH_ALL["running"]:
                self._send(409, {"ok": False,
                                 "error": "Ultimate Fetch is running — "
                                          "wait for it to finish first"})
                return
            import main as app
            cfg = app.load_config()
            with_videos = bool(body.get("videos", True))
            REGEN.update(running=True, done=0, total=0, current="",
                         cancel_requested=False, paused=False, stats=None,
                         error=None, videos=with_videos)

            def work():
                log = lambda m: None
                try:
                    log = app._log_factory(cfg)
                    stats = app.regenerate_cache(
                        cfg, log, with_videos=with_videos,
                        should_cancel=lambda: REGEN["cancel_requested"],
                        should_pause=lambda: REGEN["paused"],
                        progress=lambda i, total, name: REGEN.update(
                            done=i, total=total, current=name))
                    REGEN["stats"] = stats
                except Exception as e:
                    REGEN["error"] = str(e)
                    log(f"regenerate all error: {e}")
                finally:
                    REGEN["running"] = False
                    REGEN["current"] = ""
            if not _spawn_locked(work, cfg):
                REGEN["running"] = False
                self._send(409, {"ok": False,
                                 "error": "a pipeline run is already in progress"})
                return
            self._send(200, {"ok": True,
                             "detail": "Regenerate All started — artwork "
                                       "gaps refetched, pending upscales "
                                       "submitted, missing hero videos "
                                       "queued. Watch the progress bar or "
                                       "the activity log"})
        elif path == "/api/regenerate-all-cancel":
            if not REGEN["running"]:
                self._send(200, {"ok": False, "error": "nothing is running"})
                return
            REGEN["cancel_requested"] = True
            REGEN["paused"] = False
            self._send(200, {"ok": True,
                             "detail": "cancelling after the current "
                                       "theme…"})
        elif path == "/api/regenerate-all-pause":
            if not REGEN["running"]:
                self._send(200, {"ok": False, "error": "nothing is running"})
                return
            REGEN["paused"] = True
            self._send(200, {"ok": True,
                             "detail": "pausing after the current theme…"})
        elif path == "/api/regenerate-all-resume":
            if not REGEN["running"]:
                self._send(200, {"ok": False, "error": "nothing is running"})
                return
            REGEN["paused"] = False
            self._send(200, {"ok": True, "detail": "resumed"})
        elif path == "/api/fetch-all":
            if FETCH_ALL["running"]:
                self._send(409, {"ok": False,
                                 "error": "Ultimate Fetch is already running"})
                return
            if REGEN["running"]:
                self._send(409, {"ok": False,
                                 "error": "Regenerate All is running — "
                                          "wait for it to finish first"})
                return
            import main as app
            cfg = app.load_config()
            with_up = bool(body.get("upscale"))
            if with_up and not cfg.get("upscaling", {}).get("enabled"):
                self._send(400, {"ok": False,
                                 "error": "upscaling is disabled — enable and "
                                          "configure it in the Upscaling "
                                          "section first"})
                return
            FETCH_ALL.update(running=True, done=0, total=0, current="",
                             cancel_requested=False, stats=None, error=None,
                             upscale=with_up)

            def work():
                log = lambda m: None
                try:
                    log = app._log_factory(cfg)
                    stats = app.fetch_library(
                        cfg, log, with_upscale=with_up,
                        should_cancel=lambda: FETCH_ALL["cancel_requested"],
                        progress=lambda i, total, name: FETCH_ALL.update(
                            done=i, total=total, current=name))
                    FETCH_ALL["stats"] = stats
                except Exception as e:
                    FETCH_ALL["error"] = str(e)
                    log(f"ultimate fetch error: {e}")
                finally:
                    FETCH_ALL["running"] = False
                    FETCH_ALL["current"] = ""
            if not _spawn_locked(work, cfg):
                FETCH_ALL["running"] = False
                self._send(409, {"ok": False,
                                 "error": "a pipeline run is already in progress"})
                return
            self._send(200, {"ok": True,
                             "detail": "Ultimate Fetch started" +
                                      (" (with upscaling — spending Topaz "
                                       "credits)" if with_up else "") +
                                      " — watch the progress bar or the "
                                      "activity log"})
        elif path == "/api/fetch-all-cancel":
            if not FETCH_ALL["running"]:
                self._send(200, {"ok": False, "error": "nothing is running"})
                return
            FETCH_ALL["cancel_requested"] = True
            self._send(200, {"ok": True,
                             "detail": "cancelling after the current game…"})
        elif path == "/api/apply-theme":
            import re as _re
            key = str(body.get("key") or "")
            # cache keys are appids or custom_<slug> — reject anything fancier
            # up front (safe_join would catch it too, but fail fast + cheap);
            # dot-only keys ("..") pass the charset but must still be refused
            if not _re.fullmatch(r"[A-Za-z0-9._-]+", key) or not key.strip("."):
                self._send(400, {"ok": False, "error": "bad theme key"})
                return

            def work():
                import main as app
                cfg = app.load_config()
                log = app._log_factory(cfg)
                try:
                    app.reapply_from_cache(cfg, log, key)
                except FileNotFoundError:
                    # art is cached but the theme was never generated
                    # (Ultimate Fetch / Regenerate All): build it now
                    if key.isdigit():
                        log(f"gallery: '{key}' has art but no theme yet — "
                            "generating it from the cached art")
                        app.check_once(cfg, log, force=True,
                                       appid_override=int(key))
                    else:
                        log(f"gallery: '{key}' has no cached theme — it "
                            "will be themed next time it is played")
                except Exception as e:
                    log(f"gallery apply error: {e}")
            if not _spawn_locked(work):
                self._send(409, {"ok": False,
                                 "error": "a pipeline run is already in progress"})
                return
            self._send(200, {"ok": True, "detail": f"applying '{key}'; watch the log"})
        elif path == "/api/release-hold":
            def work():
                import main as app
                cfg = app.load_config()
                log = app._log_factory(cfg)
                state = app.load_state(cfg)
                hold = state.pop("manual_hold", None)
                if not hold:
                    log("release-hold: no manual theme hold was active")
                    return
                app.save_state(cfg, state)
                log(f"manual theme hold released "
                    f"('{hold.get('name') or hold.get('identity')}') — "
                    "auto-theming resumed")
                try:
                    app.check_once(cfg, log)  # catch up to the last-played game
                except Exception as e:
                    log(f"release-hold check error: {e}")
            if not _spawn_locked(work):
                self._send(409, {"ok": False,
                                 "error": "a pipeline run is already in progress"})
                return
            self._send(200, {"ok": True,
                             "detail": "auto-theming resumed; catching up to "
                                       "your last-played game"})
        elif path == "/api/restore":
            def work():
                import main as app
                log = app._log_factory(app.load_config())
                try:
                    app.theme_mod.restore_windows_look(log)
                except FileNotFoundError:
                    log("restore: no snapshot found "
                        "(windows_backup.json missing — nothing was ever applied?)")
                except Exception as e:
                    log(f"restore error: {e}")
            if not _spawn_locked(work):
                self._send(409, {"ok": False,
                                 "error": "a pipeline run is already in progress"})
                return
            self._send(200, {"ok": True,
                             "detail": "restoring previous Windows look; watch the log"})
        elif path == "/api/run-now":
            def work():
                import main as app
                cfg = app.load_config()
                log = app._log_factory(cfg)
                try:
                    app.check_once(cfg, log, force=True)
                except Exception as e:
                    log(f"run-now error: {e}")
            if not _spawn_locked(work):
                self._send(409, {"ok": False,
                                 "error": "a pipeline run is already in progress"})
                return
            self._send(200, {"ok": True, "detail": "pipeline started; watch the log below"})
        elif path == "/api/background-pause":
            import main as app
            cfg = app.load_config()
            state = app.load_state(cfg)
            state["pause_background"] = True
            app.save_state(cfg, state)
            self._send(200, {"ok": True,
                             "detail": "background processing paused"})
        elif path == "/api/background-resume":
            import main as app
            cfg = app.load_config()
            state = app.load_state(cfg)
            state.pop("pause_background", None)
            app.save_state(cfg, state)
            self._send(200, {"ok": True,
                             "detail": "background processing resumed"})
        elif path == "/api/background-clear":
            import main as app
            import upscale as _up
            cfg = app.load_config()
            n = vn = 0
            try:
                q = json.load(open(_up._queue_file(cfg), encoding="utf-8"))
                n = len(q) if isinstance(q, list) else 0
            except (OSError, json.JSONDecodeError):
                n = 0
            try:
                with open(_up._queue_file(cfg), "w", encoding="utf-8") as f:
                    json.dump([], f)
            except OSError:
                pass
            try:
                import livewall as _lw
                q = json.load(open(_lw._queue_file(cfg), encoding="utf-8"))
                vn = len(q) if isinstance(q, list) else 0
            except (OSError, json.JSONDecodeError):
                vn = 0
            try:
                with open(_lw._queue_file(cfg), "w", encoding="utf-8") as f:
                    json.dump([], f)
            except OSError:
                pass
            self._send(200, {"ok": True,
                             "detail": f"cleared {n} upscale(s) and "
                                       f"{vn} video(s) from the background "
                                       "queue"})
        else:
            self._send(404, {"error": "not found"})


def serve(port=8765, open_browser=True):
    settings = _lan_settings(load_config())
    lan_mode = settings["enabled"] and _lan_ready(settings)
    if settings["enabled"] and not lan_mode:
        print("LAN access is enabled but its credential is invalid; "
              "staying on localhost")
    addr = ("0.0.0.0" if lan_mode else "127.0.0.1", port)
    httpd = ThreadingHTTPServer(addr, Handler)
    httpd.lan_mode = lan_mode
    url = f"http://127.0.0.1:{port}"
    print(f"config UI at {url} (Ctrl+C to stop)")
    if lan_mode:
        print(f"LAN UI: http://{socket.gethostname()}:{port} "
              "(or this PC's private IP; credential required)")
    if open_browser:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    # direct launch = background server (e.g. scheduled task): no browser pop-up.
    # use `python main.py --ui` for an interactive launch that opens the page.
    serve(open_browser=False)
