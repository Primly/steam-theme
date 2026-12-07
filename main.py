"""Steam Theme service.

Polls Steam for the last-played game; when it changes, runs the pipeline:
  detect -> fetch art -> palette -> compose per-monitor wallpaper -> theme
  -> terminal / RGB extras. Runs on Windows (registry + .theme) and Linux
  (KDE Plasma 6 — Bazzite).

Usage:
  python main.py                run the polling service (forever)
  python main.py --once         check once, apply if the game changed
  python main.py --force        apply even if the game hasn't changed
  python main.py --appid 440    theme a specific game
  python main.py --reapply      re-apply the current cached theme (unlock trigger)
  python main.py --dry-run      full pipeline but no theme/registry/extras writes
"""

import argparse
import errno
import hashlib
import json
import os
import re
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timezone

import artwork
import extras
import livewall
import palette as palette_mod
import steamdetect
import upscale
import wallpaper as wallpaper_mod

if sys.platform == "win32":
    import theme as theme_mod
else:
    import linux_theme as theme_mod

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
__version__ = "1.13.0"


def safe_join(base, *parts):
    """Join parts under base; refuse anything that escapes it (path traversal).
    realpath (not abspath) so a symlink inside base pointing out is caught too."""
    base = os.path.realpath(base)
    p = os.path.realpath(os.path.join(base, *parts))
    try:
        inside = os.path.commonpath([base, p]) == base
    except ValueError:  # different drive
        inside = False
    if not inside:
        raise ValueError(f"refusing path outside the app directory: {p}")
    return p


def cfg_path(cfg, key, default):
    """Resolve a config path setting (cache_dir/state_file/log_file) inside
    BASE_DIR, falling back to the default if a (hostile) value would escape."""
    try:
        return safe_join(BASE_DIR, cfg.get(key) or default)
    except ValueError:
        return os.path.join(BASE_DIR, default)


def _exclude_set(cfg):
    """appid ints from exclude_appids, tolerant of junk: an explicit null must
    not crash the poll, and a string list must not silently fail open (str
    entries never match an int appid, letting Wallpaper Engine get themed)."""
    raw = cfg.get("exclude_appids")
    out = set()
    for a in raw if isinstance(raw, list) else []:
        try:
            out.add(int(a))
        except (TypeError, ValueError):
            pass
    return out


def load_config():
    """Load config.json, falling back to config.example.json on a fresh
    checkout so the config UI works before the first save. Placeholder values
    ('YOUR_...') are blanked so no API gets called with a junk key."""
    path = os.path.join(BASE_DIR, "config.json")
    if not os.path.exists(path):
        path = os.path.join(BASE_DIR, "config.example.json")
    with open(path, encoding="utf-8") as f:
        cfg = json.load(f)
    for k, v in list(cfg.items()):
        if isinstance(v, str) and v.startswith("YOUR_"):
            cfg[k] = ""
    return cfg


def _log_factory(cfg):
    log_path = cfg_path(cfg, "log_file", "service.log")

    def log(msg):
        line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
        print(line, flush=True)
        try:
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass
    return log


def _state_path(cfg):
    return cfg_path(cfg, "state_file", "state.json")


def load_state(cfg):
    try:
        with open(_state_path(cfg), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}


def _atomic_json_write(path, obj, before_replace=None):
    """Atomically replace a JSON file without sharing a temp pathname.

    Unique temp files matter because the UI and service are separate
    processes: a fixed '<file>.tmp' lets concurrent writers truncate or move
    each other's file. before_replace can set permissions on the private temp
    file before it becomes visible at the destination. Windows can return a
    transient sharing/access error when two replacements target the same path,
    so those errors get a bounded retry without giving up atomicity.
    """
    directory = os.path.dirname(path) or "."
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=directory,
                prefix="." + os.path.basename(path) + ".", suffix=".tmp",
                delete=False) as f:
            tmp = f.name
            json.dump(obj, f, indent=2)
        if before_replace:
            before_replace(tmp)
        for attempt in range(100):
            try:
                os.replace(tmp, path)
                break
            except PermissionError as e:
                # MoveFileExW can transiently reject concurrent replacements
                # of the same destination. Other permission errors are real.
                if (getattr(e, "winerror", None) not in (5, 32)
                        or attempt == 99):
                    raise
                time.sleep(0.01)
    except BaseException:
        if tmp:
            try:
                os.remove(tmp)
            except OSError:
                pass
        raise


class PipelineBusy(RuntimeError):
    """Another Steam Theme process is already running a pipeline job."""


@contextmanager
def pipeline_lock(cfg, blocking=True):
    """Serialize pipeline work across the UI, service, and CLI processes.

    The lock is an OS-backed byte lock beside state.json, not a lock-file
    existence check: Windows/POSIX release it automatically if a process
    crashes. blocking=False raises PipelineBusy instead of waiting.
    """
    path = _state_path(cfg) + ".lock"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    handle = open(path, "a+b")
    locked = False
    try:
        # msvcrt.locking requires the locked byte range to exist.
        handle.seek(0, os.SEEK_END)
        if handle.tell() == 0:
            handle.write(b"\0")
            handle.flush()
        while True:
            try:
                handle.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(),
                                fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
                break
            except OSError as e:
                busy = {errno.EACCES, errno.EAGAIN, errno.EDEADLK,
                        getattr(errno, "EBUSY", errno.EAGAIN)}
                if e.errno not in busy:
                    raise
                if not blocking:
                    raise PipelineBusy(
                        "a pipeline run is already in progress") from e
                time.sleep(0.1)
        yield
    finally:
        try:
            if locked:
                handle.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()


def save_state(cfg, state):
    _atomic_json_write(_state_path(cfg), state)


def _hero_settings(cfg):
    """Sanitized cfg['hero']: {"mode": pick|rotate, "interval_minutes": int,
    "shuffle": bool}. Tolerates junk types from hand-edited configs."""
    h = cfg.get("hero") if isinstance(cfg.get("hero"), dict) else {}
    mode = h.get("mode") if h.get("mode") in ("pick", "rotate") else "pick"
    try:
        interval = int(h.get("interval_minutes", 30) or 30)
    except (TypeError, ValueError):
        interval = 30
    return {"mode": mode, "interval_minutes": max(1, min(interval, 24 * 60)),
            "shuffle": bool(h.get("shuffle"))}


def _upscale_context(name, pal, ai, cfg):
    """Prompt context for generative upscalers: {game} plus the VLM's JSON
    values ({mood}, {theme_name}, {appearance}, {palette_mode}).

    Extra keys a user adds to their naming prompt's JSON shape are forwarded
    too, so any custom key becomes a usable {placeholder}: strings pass
    through, bools/numbers stringify, scalar lists comma-join; nested
    objects, nulls and unplaceholdable key names are skipped. The fixed five
    keys always win — they hold the EFFECTIVE post-override values.
    """
    ctx = {"game": name,
           "mood": (ai or {}).get("mood") or "",
           # themes are named after the game; the VLM's theme_name only ever
           # described the one image it was shown
           "theme_name": pal.get("theme_name") or name,
           "appearance": pal.get("appearance", "dark"),
           "palette_mode": (ai or {}).get("palette_mode")
                           or cfg.get("palette_mode", "colorful")}
    for k, v in (ai or {}).items():
        k = str(k)
        if k in ctx or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k):
            continue
        if isinstance(v, bool):
            ctx[k] = "true" if v else "false"
        elif isinstance(v, (int, float)):
            ctx[k] = str(v)
        elif isinstance(v, str):
            ctx[k] = v
        elif (isinstance(v, (list, tuple))
              and all(isinstance(x, (str, int, float))
                      and not isinstance(x, bool) for x in v)):
            ctx[k] = ", ".join(str(x) for x in v)
        # nested objects / null / anything else: not prompt material
        if k in ctx:
            ctx[k] = ctx[k][:200]  # one runaway value can't eat the prompt
    return ctx


def _prompt_sig(cfg):
    """Fingerprint of the VLM setup: editing the model, endpoint or naming
    prompt invalidates the cached per-image descriptions."""
    ai = cfg.get("ai", {}) or {}
    blob = json.dumps({"model": ai.get("model"),
                       "base": ai.get("base_url"),
                       "prompt": ai.get("prompt") or ""}, sort_keys=True)
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()[:10]


def _image_key(path, role):
    """Per-image cache key: content hash + role, so refetched/edited art gets
    a fresh description and a renamed file reuses its old one."""
    with open(path, "rb") as f:
        digest = hashlib.sha1(f.read()).hexdigest()[:12]
    return f"{digest}:{role or 'hero'}"


def _load_image_prompts(path, sig):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict) or data.get("prompt_sig") != sig:
        return {}          # model/naming prompt changed — describe again
    images = data.get("images")
    return images if isinstance(images, dict) else {}


def _save_image_prompts(path, sig, images):
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "prompt_sig": sig, "images": images},
                      f, indent=2)
        os.replace(tmp, path)
    except OSError:
        pass


def _per_image_contexts(cfg, cache, name, pal, hero_ai, hero_path, log):
    """Build a `ctx_for(path, role) -> prompt context` for THIS image.

    One VLM pass per image (cached in cache/image_prompts.json), so a
    generative upscale or a looping video gets prompts describing the picture
    it is actually working on instead of the hero's. The active hero reuses
    the theme-level VLM pass (no duplicate request). Returns
    `(ctx_for, flush)`; flush() persists anything newly described."""
    ai_cfg = cfg.get("ai", {}) or {}
    use = ai_cfg.get("use_for") or {}
    per_image = use.get("per_image_prompts", True) is not False
    enabled = bool(ai_cfg.get("enabled") and use.get("theme_naming", True))
    store = os.path.join(cache, "image_prompts.json")
    sig = _prompt_sig(cfg)
    images = _load_image_prompts(store, sig) if per_image else {}
    dirty = [False]

    if per_image and enabled and hero_ai and hero_path:
        try:
            hk = _image_key(hero_path, "hero")
            if hk not in images:
                images[hk] = hero_ai
                dirty[0] = True
        except OSError:
            pass

    def flush():
        if dirty[0]:
            _save_image_prompts(store, sig, images)
            dirty[0] = False

    def fallback():
        return _upscale_context(name, pal, hero_ai, cfg)

    def ctx_for(path, role):
        role = role or "hero"
        if not (per_image and enabled):
            return fallback()
        try:
            key = _image_key(path, role)
        except OSError:
            return fallback()
        ai = images.get(key)
        if ai is None:
            try:
                img_pal = palette_mod.build_palette(
                    path,
                    pal.get("mode") or cfg.get("palette_mode", "colorful"),
                    force=pal.get("appearance"))
                ai = palette_mod.ai_theme_naming(cfg, path, img_pal, name, log)
            except Exception as e:
                log(f"  [vlm] {os.path.basename(path)}: {e}")
                ai = None
            if not isinstance(ai, dict) or not ai:
                return fallback()
            log(f"  [vlm] {os.path.basename(path)} ({role}): "
                f"{(ai.get('mood') or ai.get('description') or '')[:70]}")
            images[key] = ai
            dirty[0] = True
            flush()
        ctx = _upscale_context(name, pal, ai, cfg)
        # theme-wide attributes never vary per image
        ctx["appearance"] = pal.get("appearance", "dark")
        ctx["palette_mode"] = (pal.get("mode")
                               or cfg.get("palette_mode", "colorful"))
        ctx["theme_name"] = pal.get("theme_name") or name
        return ctx

    return ctx_for, flush


def upscale_toward_monitors(cfg, art, monitors, name, log, up_ctx,
                            queue_only=False, ctx_for=None):
    """The upscale pass shared by theme runs, Ultimate Fetch and Regenerate
    All: rotate mode upscales ALL hero candidates toward the hero monitor,
    pick mode only the active one; logo/icon upscale toward their centered
    fit boxes. Mutates art paths to their upscaled versions. Credit-safe —
    maybe_upscale no-ops on cached results or already-big-enough sources.
    Returns the number of NEW upscale jobs submitted (0 when upscaling is
    disabled).

    queue_only=True submits ComfyUI jobs to the background queue instead of
    waiting for them (bulk passes can't afford to block per image) and
    leaves art paths untouched — pending files don't exist yet.
    """
    submitted = 0

    def ctx_of(path, role):
        # per-image prompt context; the shared game-level context is the
        # fallback when the VLM is off or this image failed its pass
        return ctx_for(path, role) if ctx_for else up_ctx

    def up(path, w, h, role):
        nonlocal submitted
        dst = upscale.cache_path(path, cfg, role)
        ctx = up_ctx
        if queue_only:
            if os.path.exists(dst):
                return dst
            # a different provider/model may already have upscaled this
            # source — reuse it instead of queueing redundant work
            existing = upscale.find_existing_upscale(path)
            if existing:
                return existing
            # only the ComfyUI provider has a background queue; Topaz/AI
            # runs inline and would block a bulk pass for hours
            if cfg.get("upscaling", {}).get("provider") != "comfy":
                return path
            needed, _ = upscale._needs_upscale(path, w, h)
            if not needed:
                return path
            if upscale.queue_upscale(path, dst, cfg, w, h,
                                     ctx_of(path, role), role):
                submitted += 1
            return path
        had_cache = os.path.exists(dst)
        if (not had_cache and cfg.get("upscaling", {}).get("enabled")
                and not upscale.find_existing_upscale(path)):
            # only describe the image when an upscale will actually run —
            # no VLM passes for art that is already done
            try:
                needed, _ = upscale._needs_upscale(path, w, h)
            except Exception:
                needed = False
            if needed:
                ctx = ctx_of(path, role)
        out = upscale.maybe_upscale(path, w, h, cfg, log, context=ctx,
                                    role=role)
        if out == dst and out != path and not had_cache:
            submitted += 1
        return out

    hero_set = _hero_settings(cfg)
    candidates = [c for c in (art.get("hero_candidates") or [])
                  if isinstance(c, str)]
    if hero_set["mode"] == "rotate" and len(candidates) > 1:
        # every candidate becomes a wallpaper variant, so upscale them ALL
        # toward the hero monitor (cached per candidate+model: only the first
        # rotate run per game/model spends Topaz credits)
        hero_mon = next((m for m in monitors if m["role"] == "hero"), None)
        if hero_mon:
            if cfg.get("upscaling", {}).get("enabled"):
                log(f"  [hero] rotate mode: {len(candidates)} candidates — "
                    "each may need an upscale (Topaz credits scale with the "
                    "hero count; cached afterwards)")
            hw = hero_mon["rect"][2] - hero_mon["rect"][0]
            hh = hero_mon["rect"][3] - hero_mon["rect"][1]
            try:
                active_idx = candidates.index(art.get("hero"))
            except ValueError:
                active_idx = 0
            candidates = [up(c, hw, hh, "hero") for c in candidates]
            art["hero"] = candidates[active_idx]
            art["hero_candidates"] = candidates
    for m in monitors:
        role = m["role"]
        if role in art:
            w, h = m["rect"][2] - m["rect"][0], m["rect"][3] - m["rect"][1]
            if role in ("logo", "icon"):  # centered roles only need the fit box
                w, h = round(w * 0.8), round(h * 0.7)
            art[role] = up(art[role], w, h, role)
    return submitted


def run_pipeline(cfg, game, log, dry_run=False):
    appid, name = game.get("appid"), game["name"]
    # custom (non-Steam) games may have no appid; cache under a stable key
    cache_key = game.get("cache_key") or str(appid)
    cache_root = cfg_path(cfg, "cache_dir", "cache")
    cache = safe_join(cache_root, cache_key)
    log(f"pipeline: {name} ({appid or cache_key})")

    # Stage 2 — art (cached per game)
    art = artwork.fetch_artwork(appid, name, game.get("icon_url"),
                                {**cfg, "cache_dir": cache_root},
                                log, cache_key=cache_key)
    if not art:
        log("  !! no artwork found at all; aborting")
        return None

    # monitors first, so art can be upscaled toward its target display
    monitors = theme_mod.assign_roles(theme_mod.enumerate_monitors(),
                                      cfg.get("monitors", []), log)

    # Stage 3 — palette (+ optional VLM naming)
    hero = art.get("hero") or next(iter(art.values()))
    pref = cfg.get("appearance_preference")
    if pref not in ("dark", "light", "auto"):  # back-compat with force_dark_mode
        pref = "dark" if cfg.get("force_dark_mode") else "auto"
    force = None if pref == "auto" else pref
    pal = palette_mod.build_palette(hero, cfg.get("palette_mode", "colorful"),
                                    force=force)
    ai = palette_mod.ai_theme_naming(cfg, hero, pal, name, log)
    if ai:
        log(f"  [vlm] {ai}")
        if ai.get("appearance") in ("dark", "light") and pref == "auto":
            pal["appearance"] = ai["appearance"]
        if ai.get("palette_mode") in ("material", "muted", "colorful"):
            pal = palette_mod.build_palette(hero, ai["palette_mode"], force=force)
            if pref == "auto":
                pal["appearance"] = ai.get("appearance", pal["appearance"])
    # Themes are named after the game they belong to. A VLM theme_name only
    # ever described the single image it was shown (the hero), so it was a
    # poor name for the theme as a whole.
    theme_name = name
    mood = (ai or {}).get("mood", "")
    pal["theme_name"] = theme_name

    # upscale after VLM naming so its JSON values (mood, plus any custom keys
    # the user's naming prompt asks for) can steer generative Topaz models
    # via prompt placeholders. Each image gets its own VLM description.
    up_ctx = _upscale_context(name, pal, ai, cfg)
    ctx_for, flush_ctx = _per_image_contexts(cfg, cache, name, pal, ai, hero,
                                             log)
    # the live-wallpaper videos use the ORIGINAL hero art: video diffusion
    # downsamples to the workflow's output size anyway, and a 5120px upscale
    # is pure upload/wait overhead. EVERY candidate gets a video (rotate
    # mode eventually shows each one); active hero first for the initial apply.
    video_hero = art.get("hero")
    video_candidates = [video_hero] if video_hero else []
    for _c in (art.get("hero_candidates") or []):
        if isinstance(_c, str) and _c not in video_candidates:
            video_candidates.append(_c)
    upscale_toward_monitors(cfg, art, monitors, name, log, up_ctx,
                            ctx_for=ctx_for)
    flush_ctx()
    # re-derive after the upscale pass: rotate mode swaps candidate paths for
    # their upscaled versions, which Stage 4 composes into slide variants
    hero_set = _hero_settings(cfg)
    candidates = [c for c in (art.get("hero_candidates") or [])
                  if isinstance(c, str)]
    rotate_ok = hero_set["mode"] == "rotate" and len(candidates) > 1
    pal["mood"] = mood
    pal["game_name"] = name  # per-game SignalRGB effect titles, gallery, etc.
    if ai:
        pal["_vlm"] = ai  # keep the raw VLM JSON so bulk passes reuse its prompts
    log(f"  [pal] {pal['appearance']} mode, accent {pal['accent']} "
        f"({pal['accent_grade']}, {pal['accent_contrast']}:1), theme '{theme_name}'")

    # Stage 4 — composite + theme
    # Unique filename per run: Windows keys its TranscodedWallpaper cache by
    # path, so reusing the same filename would silently keep the OLD image.
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    variants = None
    if rotate_ok and sys.platform == "win32":
        # Windows: one span variant per candidate in a dedicated slides/
        # folder (the .theme [Slideshow] section's ImagesRootPath must point
        # at a folder containing ONLY the variants); the theme rotates them.
        # prune=False while composing (each call would otherwise delete the
        # previous variant), then a single prune.
        import shutil
        slides = os.path.join(cache, "slides")
        shutil.rmtree(slides, ignore_errors=True)
        os.makedirs(slides, exist_ok=True)
        variants = []
        for i, cand in enumerate(candidates):
            vp = os.path.join(slides, f"wallpaper_{stamp}_{i + 1}.jpg")
            variants.append(theme_mod.compose_wallpaper(
                monitors, {**art, "hero": cand}, vp, log, prune=False))
        wallpaper_mod._prune_old_composites(cache, [])
        wallpaper = variants[0]
        log(f"  [hero] rotate: {len(variants)} span variants, "
            f"{hero_set['interval_minutes']} min interval"
            f"{', shuffle' if hero_set['shuffle'] else ''}")
    else:
        if rotate_ok:
            # Linux: compose_wallpaper builds per-role slides/ folders and a
            # slideshow.json that write_theme_file/apply_theme pick up
            art["_rotate"] = {"candidates": candidates,
                              "interval_minutes": hero_set["interval_minutes"],
                              "shuffle": hero_set["shuffle"]}
        elif sys.platform == "win32":
            # switched back to pick mode: clear this game's stale slideshow
            import shutil
            shutil.rmtree(os.path.join(cache, "slides"), ignore_errors=True)
        wallpaper = theme_mod.compose_wallpaper(
            monitors, art, os.path.join(cache, f"wallpaper_{stamp}.jpg"), log)
    theme_path = theme_mod.write_theme_file(
        os.path.join(cache, theme_mod.THEME_FILENAME), theme_name, wallpaper,
        pal, variants=variants,
        interval_minutes=hero_set["interval_minutes"],
        shuffle=hero_set["shuffle"])

    _atomic_json_write(os.path.join(cache, "palette.json"),
                       {**pal, "wallpaper": os.path.abspath(wallpaper)})

    if dry_run:
        log("  [dry-run] skipping registry writes, theme apply, and extras")
        return {"theme_path": theme_path, "palette": pal, "wallpaper": wallpaper}

    # snapshot the pre-app Windows look once so 'Restore' can undo us later
    theme_mod.snapshot_windows_look(log)
    sys_mode = cfg.get("system_mode", "match")
    app_mode = cfg.get("app_mode", "match")
    theme_mod.write_registry_colors(pal, log, sys_mode, app_mode)
    theme_mod.apply_theme(theme_path, log, cfg=cfg)
    # the theme engine applies its own mode defaults on launch — re-assert
    # ours after it finishes so app/system modes land as configured
    time.sleep(3)
    theme_mod.write_registry_colors(pal, log, sys_mode, app_mode)
    extras.apply_terminal(cfg, pal, theme_name, art.get("hero"), log)
    extras.apply_rgb(cfg, pal, log)
    # optional looping-video wallpaper (ComfyUI -> Wallpaper Engine);
    # reuses the upscaler's VLM placeholder context
    livewall.maybe_generate(cfg, video_candidates, up_ctx, cache_key,
                            theme_name,
                            next((m["device"] for m in monitors
                                  if m["role"] == "hero"), ""), log,
                            ctx_for=ctx_for)
    flush_ctx()
    return {"theme_path": theme_path, "palette": pal, "wallpaper": wallpaper}


def reapply(cfg, log):
    state = load_state(cfg)
    theme_path = state.get("theme_path")
    if not (theme_path and os.path.exists(theme_path)):
        log("nothing to re-apply")
        return
    log("re-applying cached theme after unlock")
    # palette.json sits next to the cached .theme; needed to re-assert the
    # registry colors/modes that the theme engine clobbers on launch
    pal = None
    try:
        with open(os.path.join(os.path.dirname(theme_path), "palette.json"),
                  encoding="utf-8") as f:
            pal = json.load(f)
    except (OSError, json.JSONDecodeError):
        pass
    sys_mode = cfg.get("system_mode", "match")
    app_mode = cfg.get("app_mode", "match")
    if pal:
        theme_mod.write_registry_colors(pal, log, sys_mode, app_mode)
    theme_mod.apply_theme(theme_path, log, cfg=cfg)
    if pal:
        time.sleep(3)
        theme_mod.write_registry_colors(pal, log, sys_mode, app_mode)


def _palette_title(pal, cache_key):
    """Display/apply name for a cached theme — the game it belongs to (themes
    are no longer named after a VLM suggestion)."""
    return str(pal.get("game_name") or pal.get("theme_name") or cache_key)


def reapply_from_cache(cfg, log, cache_key):
    """Re-apply a theme straight from its cache folder (theme gallery)."""
    cache = safe_join(cfg_path(cfg, "cache_dir", "cache"), cache_key)
    theme_path = os.path.join(cache, theme_mod.THEME_FILENAME)
    if not os.path.exists(theme_path):
        raise FileNotFoundError(f"no cached theme for {cache_key!r}")
    with open(os.path.join(cache, "palette.json"), encoding="utf-8") as f:
        pal = json.load(f)
    title = _palette_title(pal, cache_key)
    log(f"gallery: re-applying '{title}'")
    sys_mode = cfg.get("system_mode", "match")
    app_mode = cfg.get("app_mode", "match")
    theme_mod.write_registry_colors(pal, log, sys_mode, app_mode)
    theme_mod.apply_theme(theme_path, log, cfg=cfg)
    time.sleep(3)
    theme_mod.write_registry_colors(pal, log, sys_mode, app_mode)
    extras.apply_terminal(cfg, pal, title, pal.get("wallpaper"), log)
    extras.apply_rgb(cfg, pal, log)
    mon = theme_mod.assign_roles(theme_mod.enumerate_monitors(),
                                 cfg.get("monitors", []), lambda m: None)
    hero_dev = next((m["device"] for m in mon if m["role"] == "hero"), "")
    livewall.reapply_cached(cfg, cache_key, pal, hero_dev, log)
    # point state at this theme and set a manual hold: the poller keeps
    # this theme until the user actually plays a (different) game, instead of
    # reverting to the last-played game on the next poll
    state = load_state(cfg)
    state.update({"theme_path": theme_path, "last_cache_key": cache_key,
                  "last_identity": cache_key, "last_name": title,
                  "manual_hold": {"identity": cache_key, "name": title,
                                  "held_at": time.time()}})
    try:
        state["last_appid"] = int(cache_key)
    except ValueError:
        pass
    save_state(cfg, state)


def _livewall_rotation_tick(cfg, log):
    """Swap the applied WE video across hero candidates on the theme's
    rotation interval. Windows' own wallpaper slideshow is pinned to
    Picture (so WE's animated layer isn't repainted), which means the
    video rotation has to be driven from here."""
    hs = _hero_settings(cfg)
    if hs["mode"] != "rotate":
        return
    st = load_state(cfg)
    key = str(st.get("last_cache_key") or "")
    if not key:
        return
    rot = st.get("livewall_rotate")
    rot = rot if isinstance(rot, dict) else {}
    if str(rot.get("cache_key") or "") == key:
        try:
            last = float(rot.get("at") or 0)
        except (TypeError, ValueError):
            last = 0.0
        if time.time() - last < hs["interval_minutes"] * 60:
            return
    cache = os.path.join(cfg_path(cfg, "cache_dir", "cache"), key)
    art = artwork.art_from_cache(cache) or {}
    candidates = [c for c in (art.get("hero_candidates") or [])
                  if isinstance(c, str)]
    if len(candidates) < 2:
        return
    title = key
    try:
        with open(os.path.join(cache, "palette.json"),
                  encoding="utf-8") as f:
            tp = json.load(f)
        title = _palette_title(tp, key)
    except (OSError, json.JSONDecodeError):
        pass
    mon = theme_mod.assign_roles(theme_mod.enumerate_monitors(),
                                 cfg.get("monitors", []), lambda m: None)
    hero_dev = next((m["device"] for m in mon if m["role"] == "hero"), "")
    livewall.rotate_step(cfg, candidates, key, title, hero_dev, log)


def _cached_palette_ctx(cfg, art, pal, name, cache=None, log=print):
    """Prompt context for a cache pass, from the theme's stored palette —
    no theme-level VLM round-trip (palette.json already holds what the VLM
    produced when the theme was made). Returns `(game_ctx, ctx_for)`, where
    ctx_for describes individual images by their own cached passes."""
    hero = art.get("hero") or next(iter(art.values()))
    pref = cfg.get("appearance_preference")
    if pref not in ("dark", "light", "auto"):
        pref = "dark" if cfg.get("force_dark_mode") else "auto"
    try:
        p = palette_mod.build_palette(hero, pal.get("mode")
                                      or cfg.get("palette_mode", "colorful"),
                                      force=None if pref == "auto" else pref)
    except Exception:
        # unreadable art must not break a cache pass — reuse the stored values
        p = {"appearance": pal.get("appearance") or "dark",
             "mode": pal.get("mode") or cfg.get("palette_mode", "colorful")}
    for k in ("mood", "appearance"):
        if pal.get(k):
            p[k] = pal[k]
    p["theme_name"] = name      # themes are named after the game
    ctx_for = None
    if cache:
        ctx_for, _flush = _per_image_contexts(cfg, cache, name, p,
                                              pal.get("_vlm"), hero, log)
    return _upscale_context(name, p, pal.get("_vlm"), cfg), ctx_for


def _ufetch_upscale(cfg, art, monitors, name, log, queue_only=False,
                    cache=None):
    """Ultimate Fetch's upscale pass for one game. Builds the same prompt
    context a real theme run would — a palette for appearance, and VLM
    naming when AI is enabled (local/free; its JSON values fill generative
    Topaz prompt placeholders) — then upscales toward the monitors.
    Returns the number of new jobs submitted."""
    hero = art.get("hero") or next(iter(art.values()))
    pref = cfg.get("appearance_preference")
    if pref not in ("dark", "light", "auto"):
        pref = "dark" if cfg.get("force_dark_mode") else "auto"
    pal = palette_mod.build_palette(hero, cfg.get("palette_mode", "colorful"),
                                    force=None if pref == "auto" else pref)
    ai = palette_mod.ai_theme_naming(cfg, hero, pal, name, log)
    if ai and pref == "auto" and ai.get("appearance") in ("dark", "light"):
        pal["appearance"] = ai["appearance"]
    pal["theme_name"] = name
    ctx_for = None
    if cache:
        ctx_for, _flush = _per_image_contexts(cfg, cache, name, pal, ai,
                                              hero, log)
    return upscale_toward_monitors(cfg, art, monitors, name, log,
                                   _upscale_context(name, pal, ai, cfg),
                                   queue_only=queue_only, ctx_for=ctx_for)


def _pending_upscales(cfg, art, monitors):
    """Images an upscale pass would actually submit for this art — mirrors
    upscale_toward_monitors' targeting (rotate = ALL hero candidates, pick =
    active only; logo/icon fit boxes). Free: no credits, no downloads."""
    hero_set = _hero_settings(cfg)
    candidates = [c for c in (art.get("hero_candidates") or [])
                  if isinstance(c, str)]
    rotate_ok = hero_set["mode"] == "rotate" and len(candidates) > 1
    count = 0
    if rotate_ok:
        hero_mon = next((m for m in monitors if m["role"] == "hero"), None)
        if hero_mon:
            hw = hero_mon["rect"][2] - hero_mon["rect"][0]
            hh = hero_mon["rect"][3] - hero_mon["rect"][1]
            count += sum(1 for c in candidates
                         if upscale.pending(c, hw, hh, cfg, "hero"))
    for m in monitors:
        role = m["role"]
        src = art.get(role)
        if not src or (rotate_ok and role == "hero"):
            continue  # rotate heroes were all counted above
        w, h = m["rect"][2] - m["rect"][0], m["rect"][3] - m["rect"][1]
        if role in ("logo", "icon"):
            w, h = round(w * 0.8), round(h * 0.7)
        if upscale.pending(src, w, h, cfg, role):
            count += 1
    return count


def upscale_pending_estimate(cfg, log=print):
    """Pre-flight for Ultimate Fetch's upscale option: how many images in
    the EXISTING cache a pass would submit (smaller than their target, no
    cached result). Games whose art isn't fetched yet add more on top.
    Never spends credits or touches the network."""
    empty = {"games": 0, "images": 0}
    if not cfg.get("upscaling", {}).get("enabled"):
        return empty
    monitors = theme_mod.assign_roles(theme_mod.enumerate_monitors(),
                                      cfg.get("monitors", []), log)
    root = cfg_path(cfg, "cache_dir", "cache")
    try:
        entries = sorted(os.listdir(root))
    except OSError:
        return empty
    games = images = 0
    for entry in entries:
        cache = os.path.join(root, entry)
        if not os.path.isdir(cache):
            continue
        art = artwork.art_from_cache(cache)
        if not art:
            continue
        n = _pending_upscales(cfg, art, monitors)
        if n:
            games += 1
            images += n
    return {"games": games, "images": images}


def fetch_library(cfg, log=print, should_cancel=lambda: False,
                  progress=None, with_upscale=False):
    """Ultimate Fetch: cache artwork for the ENTIRE Steam library, so themes
    apply instantly when a game is played later. Never applies a theme.

    Fetch-only by default. with_upscale=True also runs the theme-time
    upscale pass per game (SPENDS TOPAZ CREDITS — cached per model, so
    re-runs only do new work); when AI naming is enabled it runs too, so
    generative prompt placeholders ({mood} & co) are filled.

    Skips excluded appids and (fetch-wise) games whose cache is complete, so
    a cancelled/interrupted run resumes cheaply. Returns a stats dict.
    """
    if not cfg.get("steam_api_key"):
        raise ValueError("no Steam API key configured")
    steam_id = cfg.get("steam_id64") or steamdetect.get_steam_id64()
    games = steamdetect.get_owned_games(cfg["steam_api_key"], steam_id)
    excludes = _exclude_set(cfg)
    root = cfg_path(cfg, "cache_dir", "cache")
    hero_count = artwork.hero_count_for(cfg)
    stats = {"total": len(games), "fetched": 0, "skipped": 0, "excluded": 0,
             "failed": 0, "upscaled": 0, "cancelled": False}
    monitors = None
    if with_upscale:
        if cfg.get("upscaling", {}).get("enabled"):
            monitors = theme_mod.assign_roles(theme_mod.enumerate_monitors(),
                                              cfg.get("monitors", []), log)
            log("ultimate fetch: UPSCALING ENABLED — this spends Topaz "
                "credits on art smaller than its target monitor (results "
                "cached per model; already-upscaled images are skipped)")
        else:
            log("ultimate fetch: upscaling requested but disabled in the "
                "config — running fetch-only")
            with_upscale = False
    log(f"ultimate fetch: {len(games)} games in the library, "
        f"hero count {hero_count}"
        f"{'' if with_upscale else ' — upscaling NOT included'}")
    for i, g in enumerate(games):
        if should_cancel():
            stats["cancelled"] = True
            log(f"  [ufetch] cancelled after {i} games")
            break
        appid = g.get("appid")
        name = g.get("name") or f"app {appid}"
        if progress:
            progress(i, stats["total"], name)
        if appid in excludes:
            stats["excluded"] += 1
            continue
        try:
            cache = safe_join(root, str(appid))
        except ValueError:
            stats["failed"] += 1
            continue
        art = None
        if artwork.art_is_cached(cache, hero_count):
            if not with_upscale:
                stats["skipped"] += 1
                continue
            # already fetched — still due an upscale pass if results are missing
            art = artwork.art_from_cache(cache)
        else:
            try:
                log(f"  [ufetch] {i + 1}/{stats['total']}: {name}")
                art = artwork.fetch_artwork(appid, name, g.get("icon_url"),
                                            {**cfg, "cache_dir": root}, log,
                                            cache_key=str(appid))
                if art:
                    stats["fetched"] += 1
                else:
                    stats["failed"] += 1
                    log(f"  [ufetch] {name}: no artwork found")
            except Exception as e:
                stats["failed"] += 1
                log(f"  [ufetch] {name}: {e}")
            time.sleep(0.5)  # be polite to SteamGridDB / the CDNs
        if art and with_upscale:
            try:
                stats["upscaled"] += _ufetch_upscale(cfg, art, monitors,
                                                     name, log, cache=cache)
            except Exception as e:
                log(f"  [ufetch] {name}: upscale pass failed: {e}")
    if progress:
        progress(stats["total"] if not stats["cancelled"] else i,
                 stats["total"], "")
    log(f"ultimate fetch finished: {stats['fetched']} fetched, "
        f"{stats['skipped']} already cached, {stats['excluded']} excluded, "
        f"{stats['failed']} failed"
        + (f", {stats['upscaled']} images upscaled" if with_upscale else "")
        + f"{' (cancelled)' if stats['cancelled'] else ''}")
    return stats


def regenerate_cache(cfg, log=print, should_cancel=lambda: False,
                     should_pause=lambda: False, progress=None,
                     with_videos=True):
    """Regenerate All: walk every theme already in the cache and fill in
    what's missing — art (gaps refetched), upscales (images with no cached
    result), and live-wallpaper videos (heroes with no clip). Never applies
    a theme; every step is idempotent, so a cancelled run resumes cheaply.

    Upscaling follows the configured provider — ComfyUI is free, Topaz
    spends credits (rotating heroes scale with the hero count). Videos are
    only QUEUED for the background worker, never rendered inline here.
    Excluded appids are skipped. Returns a stats dict."""
    root = cfg_path(cfg, "cache_dir", "cache")
    try:
        entries = sorted(e for e in os.listdir(root)
                         if os.path.isdir(os.path.join(root, e)))
    except OSError:
        entries = []
    excludes = _exclude_set(cfg)
    hero_count = artwork.hero_count_for(cfg)
    up_cfg = cfg.get("upscaling", {}) or {}
    up = bool(up_cfg.get("enabled")) and up_cfg.get("provider") == "comfy"
    lw = cfg.get("livewall", {}) or {}
    if cfg.get("upscaling", {}).get("enabled") and not up:
        log("regenerate all: upscaling provider is "
            f"'{up_cfg.get('provider')}' — only ComfyUI upscales queue in "
            "the background, so upscaling is skipped here (run Ultimate "
            "Fetch with its upscale option for that provider)")
    lw_on = bool(lw.get("enabled")) and lw.get("provider") == "comfy"
    with_videos = bool(with_videos) and lw_on
    monitors = None
    if up:
        monitors = theme_mod.assign_roles(theme_mod.enumerate_monitors(),
                                          cfg.get("monitors", []), log)
    hero_dev = ""
    if with_videos:
        mons = monitors or theme_mod.assign_roles(
            theme_mod.enumerate_monitors(), cfg.get("monitors", []),
            lambda m: None)
        hero_dev = next((m["device"] for m in mons
                         if m["role"] == "hero"), "")
    stats = {"total": len(entries), "complete": 0, "fetched": 0,
             "upscaled": 0, "videos": 0, "failed": 0, "skipped": 0,
             "upscaling": up, "videos_on": with_videos,
             "cancelled": False}
    log(f"regenerate all: {len(entries)} cached theme(s) — upscaling "
        f"{'on' if up else 'off'}, videos {'on' if with_videos else 'off'}")
    for i, key in enumerate(entries):
        while should_pause() and not should_cancel():
            time.sleep(0.2)
        if should_cancel():
            stats["cancelled"] = True
            log(f"  [regen] cancelled after {i} theme(s)")
            break
        if key.isdigit() and int(key) in excludes:
            stats["skipped"] += 1
            continue
        try:
            cache = safe_join(root, key)
        except ValueError:
            continue
        pal = {}
        try:
            with open(os.path.join(cache, "palette.json"),
                      encoding="utf-8") as f:
                pal = json.load(f)
        except (OSError, json.JSONDecodeError):
            pass
        name = str(pal.get("game_name") or key)
        if progress:
            progress(i, stats["total"], name)
        acted = False
        art = artwork.art_from_cache(cache)
        if not art or not artwork.art_is_cached(cache, hero_count):
            try:
                log(f"  [regen] {i + 1}/{stats['total']}: {name} — "
                    "refetching missing art")
                appid = int(key) if key.isdigit() else None
                fresh = artwork.fetch_artwork(
                    appid, name, None, {**cfg, "cache_dir": root}, log,
                    cache_key=key)
                if fresh:
                    art = {**(art or {}), **fresh}
                    stats["fetched"] += 1
                    acted = True
                else:
                    stats["failed"] += 1
                    log(f"  [regen] {name}: no artwork found")
                time.sleep(0.4)  # be polite to SteamGridDB / the CDNs
            except Exception as e:
                stats["failed"] += 1
                log(f"  [regen] {name}: fetch failed: {e}")
        # cached themes that predate the _vlm persistence carry no AI
        # description/mood/prompt keys — (re)run VLM naming once so the
        # deferred upscale/video jobs get real prompt context. Skipped when
        # the VLM is unconfigured (ai_theme_naming self-gates) or when this
        # theme already has a stored _vlm.
        if art and not pal.get("_vlm") and (up or with_videos):
            try:
                hero = art.get("hero") or next(iter(art.values()))
                naming_pal = pal
                if "colors" not in pal:
                    pref = cfg.get("appearance_preference")
                    if pref not in ("dark", "light", "auto"):
                        pref = "dark" if cfg.get("force_dark_mode") else "auto"
                    naming_pal = palette_mod.build_palette(
                        hero, pal.get("mode")
                        or cfg.get("palette_mode", "colorful"),
                        force=None if pref == "auto" else pref)
                ai = palette_mod.ai_theme_naming(cfg, hero, naming_pal, name,
                                                 log)
                if ai:
                    pal["_vlm"] = ai
                    pal["theme_name"] = name   # named after the game
                    if ai.get("mood"):
                        pal["mood"] = ai["mood"]
                    log(f"  [regen] {name}: VLM described the hero"
                        + (f" (mood '{pal['mood']}')"
                           if pal.get("mood") else ""))
                    try:
                        _atomic_json_write(os.path.join(cache, "palette.json"), pal)
                    except OSError:
                        pass
            except Exception as e:
                log(f"  [regen] {name}: VLM naming failed: {e}")
        ctx = ctx_for = None
        if art and (up or with_videos):
            try:
                ctx, ctx_for = _cached_palette_ctx(cfg, art, pal, name,
                                                   cache, log)
            except Exception as e:
                log(f"  [regen] {name}: prompt context failed: {e}")
        if art and up:
            try:
                n = upscale_toward_monitors(cfg, art, monitors, name, log,
                                            ctx, queue_only=True,
                                            ctx_for=ctx_for)
                if n:
                    stats["upscaled"] += n
                    acted = True
            except Exception as e:
                log(f"  [regen] {name}: upscale pass failed: {e}")
        if art and with_videos:
            try:
                hero = art.get("hero")
                heroes = ([hero] if hero else []) + [
                    c for c in (art.get("hero_candidates") or [])
                    if isinstance(c, str) and c != hero]
                out = livewall.maybe_generate(
                    cfg, heroes, ctx or {}, key, name, hero_dev, log,
                    apply=False, ctx_for=ctx_for) or {}
                if out.get("queued"):
                    stats["videos"] += out["queued"]
                    acted = True
            except Exception as e:
                log(f"  [regen] {name}: video pass failed: {e}")
        if not acted:
            stats["complete"] += 1
    if progress:
        progress(stats["total"] if not stats["cancelled"] else i,
                 stats["total"], "")
    log(f"regenerate all finished: {stats['fetched']} theme(s) refetched, "
        f"{stats['upscaled']} image(s) queued for upscale, "
        f"{stats['videos']} video(s) queued, {stats['complete']} already "
        f"complete, {stats['skipped']} skipped, {stats['failed']} failed"
        f"{' (cancelled)' if stats['cancelled'] else ''}")
    return stats


def check_once(cfg, log, force=False, appid_override=None, dry_run=False,
               cache_key_override=None):
    """Detection priority: custom (non-Steam) process > Steam now-playing >
    Steam last-played. Theming is keyed per game ('identity'), so replaying
    the same game never triggers a redundant re-theme.

    cache_key_override targets an explicit cached theme (the one the user is
    editing in the UI) and skips detection entirely."""
    steam_id = cfg.get("steam_id64") or steamdetect.get_steam_id64()
    excludes = _exclude_set(cfg)
    state = load_state(cfg)

    if cache_key_override:
        # An explicit target: Steam detection is irrelevant here. Wallpaper
        # Engine is usually the last-played app AND sits on the exclude list,
        # which used to abort the run before it ever reached the theme the
        # user was editing (hero picks looked like they did nothing).
        target = str(cache_key_override)
        appid_t = int(target) if target.isdigit() else None
        name_t = target
        try:
            with open(safe_join(cfg_path(cfg, "cache_dir", "cache"),
                                target, "palette.json"),
                      encoding="utf-8") as f:
                name_t = json.load(f).get("game_name") or name_t
        except (OSError, ValueError):
            pass
        game = {"appid": appid_t, "name": name_t,
                "rtime_last_played": int(time.time()), "icon_url": None}
        if appid_t is None:
            game["cache_key"] = target
        source = "hero-pick"
    elif appid_override:
        game = {"appid": appid_override, "name": f"app {appid_override}",
                "rtime_last_played": int(time.time()), "icon_url": None}
        # resolve the real name if we can
        try:
            for g in steamdetect.get_owned_games(cfg["steam_api_key"], steam_id):
                if g["appid"] == appid_override:
                    game = g
                    break
        except Exception:
            pass
        source = "cli"
    else:
        try:
            games = steamdetect.get_owned_games(cfg["steam_api_key"], steam_id)
        except Exception as e:
            log(f"steam api error: {e}")
            return
        played = [g for g in games if g.get("rtime_last_played")]
        game = max(played, key=lambda x: x["rtime_last_played"]) if played else None
        source = "last-played"

        # priority 1: a running custom (non-Steam) game
        custom = steamdetect.find_running_custom_game(cfg.get("custom_games"))
        if custom:
            # appid must be a positive int; a hand-edited config value that
            # isn't is ignored rather than ever reaching a path
            try:
                c_appid = int(custom.get("appid") or 0) or None
            except (TypeError, ValueError):
                c_appid = None
            c_name = (custom.get("name") or "").strip() or custom["process"]
            if c_appid in excludes:
                log(f"  custom game {c_name} is in the exclude list; skipping")
            else:
                by_id = {g["appid"]: g for g in games}
                game = dict(by_id.get(c_appid) or {
                    "appid": c_appid, "name": c_name,
                    "rtime_last_played": 0, "icon_url": None})
                game["name"] = (custom.get("name") or "").strip() or game["name"]
                game["cache_key"] = (str(c_appid) if c_appid else
                                     "custom_" + re.sub(r"[^a-z0-9]+", "-",
                                                         c_name.lower()).strip("-"))
                source = "custom-process"
        # priority 2: a Steam game running right now
        elif cfg.get("now_playing", True):
            running = steamdetect.get_running_appid()
            if running and running not in excludes:
                by_id = {g["appid"]: g for g in games}
                game = by_id.get(running) or {
                    "appid": running, "name": f"app {running}",
                    "rtime_last_played": 0, "icon_url": None}
                source = "now-playing"

    if not game:
        log("no played games returned by the Steam API")
        return

    appid = game.get("appid")
    cache_key = game.get("cache_key") or str(appid)
    identity = cache_key  # one theme per game regardless of play timestamps

    # A theme manually applied from the web UI gallery sets a "hold" so the
    # poller doesn't immediately revert it to the last-played game. The hold
    # releases as soon as the user actually plays something: a running game
    # is detected, or Steam reports a last-played time newer than the hold.
    hold = state.get("manual_hold")
    held = str(hold.get("identity") or "") if isinstance(hold, dict) else ""
    if held and not (appid_override or cache_key_override):
        if identity == held:
            # the held game is what's detected now — the hold did its job
            state.pop("manual_hold", None)
            save_state(cfg, state)
        elif force:
            # a forced re-run (UI redo buttons) targets the theme the user is
            # looking at, not whatever Steam last-played happens to report
            try:
                held_appid = int(held)
            except ValueError:  # custom_<slug> key
                held_appid = None
            held_game = (next((g for g in games if g["appid"] == held_appid), None)
                         if held_appid is not None else None)
            game = dict(held_game or {"appid": held_appid,
                                      "name": hold.get("name") or held,
                                      "rtime_last_played": 0,
                                      "icon_url": None})
            if held_appid is None:
                game["cache_key"] = held
            appid = game.get("appid")
            cache_key = identity = held
            source = "manual-hold"
            log(f"manual theme hold: re-running held theme "
                f"'{hold.get('name') or held}' (detected game ignored)")
        else:
            # an excluded app (Wallpaper Engine and friends) is a utility,
            # not a game the user "actually played" — it must never
            # release a manual hold, even though Steam reports it as
            # last-played every time it launches
            excluded = appid in excludes
            running = (source in ("now-playing", "custom-process")
                       and not excluded)
            played_since = ((game.get("rtime_last_played") or 0) >
                           (hold.get("held_at") or 0) and not excluded)
            if running or played_since:
                log(f"manual theme hold released — {source}: {game['name']}")
                state.pop("manual_hold", None)
                save_state(cfg, state)
            else:
                log(f"manual theme hold: keeping '{hold.get('name') or held}' "
                    f"(detected {game['name']} was not played since the hold)")
                return

    key = f"{source}:{identity}"
    if game.get("rtime_last_played"):
        ts = datetime.fromtimestamp(game["rtime_last_played"], timezone.utc)
        log(f"{source}: {game['name']} ({appid or cache_key}) "
            f"at {ts:%Y-%m-%d %H:%M} UTC")
    else:
        log(f"{source}: {game['name']} ({appid or cache_key})")

    if appid in excludes:
        log(f"  appid {appid} is in the exclude list; skipping")
        return
    if not force and state.get("last_identity") == identity:
        # same game as the applied theme — just refresh bookkeeping
        if state.get("last_key") != key:
            state["last_key"] = key
            save_state(cfg, state)
        log("  unchanged since last run")
        return

    result = run_pipeline(cfg, game, log, dry_run=dry_run)
    if result and not dry_run:
        # theming caught up with detection — the hold is moot. EXCEPT for a
        # manual-hold rerun (redo buttons), which deliberately ignored the
        # detected game: keep the hold so the next poll doesn't instantly
        # revert the theme the user just chose to work on.
        if source not in ("manual-hold", "hero-pick"):
            state.pop("manual_hold", None)
        state.update({"last_key": key, "last_identity": identity,
                      "last_appid": appid, "last_cache_key": cache_key,
                      "last_name": game["name"],
                      "theme_path": result["theme_path"]})
        save_state(cfg, state)


def main():
    ap = argparse.ArgumentParser(description="Steam Theme — last-played-game wallpaper service")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--reapply", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--appid", type=int, default=None)
    ap.add_argument("--fetch-all", action="store_true",
                    help="cache artwork for the entire Steam library, then exit")
    ap.add_argument("--upscale", action="store_true",
                    help="with --fetch-all: also upscale fetched art toward "
                         "your monitors (spends Topaz credits)")
    ap.add_argument("--ui", action="store_true", help="open the browser config page")
    ap.add_argument("--port", type=int, default=8765)
    args = ap.parse_args()

    if args.ui:
        import webui
        webui.serve(port=args.port)
        return

    cfg = load_config()
    log = _log_factory(cfg)
    if not os.path.exists(os.path.join(BASE_DIR, "config.json")):
        log("config.json not found — using config.example.json defaults; "
            "run 'python main.py --ui' to set your Steam API key")

    if args.reapply:
        with pipeline_lock(cfg):
            reapply(cfg, log)
        return
    if args.fetch_all:
        with pipeline_lock(cfg):
            fetch_library(cfg, log, with_upscale=args.upscale)
        return
    if args.once or args.appid or args.dry_run:
        with pipeline_lock(cfg):
            check_once(cfg, log, force=args.force, appid_override=args.appid,
                       dry_run=args.dry_run)
        return

    log("service started (Ctrl+C to stop); config reloads every cycle")
    while True:
        cfg = load_config()  # live-reload so the web UI applies without restart
        # a hand-edited config could hold a non-numeric or absurd interval;
        # clamp it so a bad value can never crash or starve the poll loop
        try:
            interval = float(cfg.get("poll_interval_seconds", 30))
        except (TypeError, ValueError):
            interval = 30.0
        interval = max(5.0, min(interval, 24 * 3600))
        try:
            # The web UI uses this same OS lock. A forced UI regeneration and
            # this poller therefore cannot race state.json, the art cache,
            # theme application, or the deferred upscale drain.
            with pipeline_lock(cfg):
                st = load_state(cfg)
                # the config UI (a separate process) can set pause_background
                # in state.json to hold deferred upscale/video drains here
                paused = bool(st.get("pause_background"))
                # deferred Comfy upscales drain once the GPU is free; if they
                # belong to the theme on screen right now, re-apply it so the
                # crisp art replaces the fallback originals
                done = ([] if paused
                        else upscale.drain_comfy_queue(cfg, log, max_jobs=3))
                hold = st.get("manual_hold")
                current = (str(hold.get("identity"))
                           if isinstance(hold, dict) and hold.get("identity")
                           else str(st.get("last_cache_key") or ""))
                if done and current and current in done:
                    log("comfy queue: re-theming the current game with its "
                        "fresh upscales")
                    check_once(cfg, log, force=True)
                else:
                    # live-wallpaper renders run in a background worker (a
                    # clip can take an hour) so this poller stays responsive
                    if not paused:
                        livewall.start_drain(cfg, log)
                    _livewall_rotation_tick(cfg, log)
                    check_once(cfg, log)
        except Exception as e:
            log(f"poll error: {e}")
        time.sleep(interval)


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main())
