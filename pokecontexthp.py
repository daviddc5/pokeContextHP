#!/usr/bin/env python3
"""pokeContextHP: your context window as a Pokémon's HP.

A status line for Claude Code and GitHub Copilot CLI (or anything that can
run a command). It reads the session JSON on stdin, works out how much of the
context window is left, and prints a pixel sprite of your chosen Pokémon next
to an HP bar and a nudge to start a fresh conversation when HP runs low.

Standard library only. Sprites come from the PokeAPI sprite set, downloaded
once on your machine and cached; nothing is bundled.

Usage:
  pokecontexthp.py                  status line mode (JSON on stdin)
  pokecontexthp.py --remaining 42   status line for a given percentage
  pokecontexthp.py pick             interactive picker (search, regions)
  pokecontexthp.py set KEY VALUE    pokemon | style | icon | size | space | fallback | shiny | animate | evolve
  pokecontexthp.py preview          show all five states
  pokecontexthp.py install          register in ~/.claude/settings.json
  pokecontexthp.py uninstall        remove it again
  pokecontexthp.py fetch NAME       download and cache a sprite
"""
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import time
import urllib.request
import zlib
from pathlib import Path

VERSION = "0.1.0"

HOME = Path.home()
CFG_DIR = Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config") / "pokecontexthp"
CACHE_DIR = Path(os.environ.get("XDG_CACHE_HOME") or HOME / ".cache") / "pokecontexthp"
CFG_FILE = CFG_DIR / "config.json"

SPRITES = "https://raw.githubusercontent.com/PokeAPI/sprites/master/sprites/pokemon"
SPECIES_URL = "https://pokeapi.co/api/v2/pokemon-species?limit=2000"
ANIMATED_MAX_ID = 649  # Gen V animated sprites cover Kanto to Unova
ICON_URL = SPRITES + "/versions/generation-vii/icons/%d.png"  # party-menu icons, 40x30

REGIONS = [
    ("Kanto", 1, 151), ("Johto", 152, 251), ("Hoenn", 252, 386),
    ("Sinnoh", 387, 493), ("Unova", 494, 649), ("Kalos", 650, 721),
    ("Alola", 722, 809), ("Galar", 810, 905), ("Paldea", 906, 1025),
]

DEFAULTS = {"pokemon": "pikachu", "size": 4, "shiny": False, "animate": True, "style": "party",
            "icon": "full", "evolve": True, "space": 25, "fallback": "hide"}
FALLBACKS = ("hide", "line")
ICON_SIZES = ("full", "medium", "small", "tiny", "sprite")
ICON_FACTOR = {"full": 1, "medium": 1.5, "small": 2, "tiny": 3}
SIZES = (3, 4, 6, 8)
STYLES = ("party", "battle", "classic")

# (minimum remaining %, label, classic message, battle-box message)
TIERS = [
    (80, "fresh", "Fresh & ready", "Ready for battle!"),
    (50, "warm", "Warming up", "Warming up."),
    (25, "busy", "Heavy lifting", "Working hard!"),
    (10, "low", "Context getting tight! Wrap up and start a new chat soon", "HP is low! Wrap up soon."),
    (0, "fainted", "Fainted! Start a new conversation", "Fainted! Start a new chat."),
]

RESET = "\x1b[0m"
BOLD = "\x1b[1m"


def fg(rgb):
    return "\x1b[38;2;%d;%d;%dm" % tuple(int(c) for c in rgb)


def bg(rgb):
    return "\x1b[48;2;%d;%d;%dm" % tuple(int(c) for c in rgb)


GREEN, YELLOW, RED = (74, 222, 128), (250, 204, 21), (248, 113, 113)
GREY, DIM, WHITE = (123, 127, 136), (58, 61, 69), (241, 241, 239)
SOFT, PINK = (169, 174, 184), (252, 165, 165)


# --------------------------------------------------------------------------
# Config and payload
# --------------------------------------------------------------------------

def load_config():
    cfg = dict(DEFAULTS)
    try:
        cfg.update(json.loads(CFG_FILE.read_text()))
    except (OSError, ValueError):
        pass
    env = os.environ
    if env.get("POKEMON"):
        cfg["pokemon"] = env["POKEMON"]
    if env.get("POKEMON_SIZE", "").isdigit():
        cfg["size"] = int(env["POKEMON_SIZE"])
    if env.get("POKEMON_SHINY"):
        cfg["shiny"] = env["POKEMON_SHINY"].lower() in ("1", "true", "yes", "on")
    if env.get("POKEMON_SPRITE", "").lower() in ("0", "off", "false", "no"):
        cfg["size"] = 0
    if env.get("POKEMON_STYLE", "").lower() in STYLES:
        cfg["style"] = env["POKEMON_STYLE"].lower()
    if cfg.get("style") not in STYLES:
        cfg["style"] = DEFAULTS["style"]
    if env.get("POKEMON_SPACE", "").isdigit():
        cfg["space"] = int(env["POKEMON_SPACE"])
    try:
        cfg["space"] = max(0, min(100, int(cfg.get("space", DEFAULTS["space"]))))
    except (TypeError, ValueError):
        cfg["space"] = DEFAULTS["space"]
    if env.get("POKEMON_FALLBACK", "").lower() in FALLBACKS:
        cfg["fallback"] = env["POKEMON_FALLBACK"].lower()
    if cfg.get("fallback") not in FALLBACKS:
        cfg["fallback"] = DEFAULTS["fallback"]
    if env.get("POKEMON_ICON", "").lower() in ICON_SIZES:
        cfg["icon"] = env["POKEMON_ICON"].lower()
    if cfg.get("icon") not in ICON_SIZES:
        cfg["icon"] = DEFAULTS["icon"]
    cfg["pokemon"] = slug(str(cfg["pokemon"]))
    try:
        cfg["size"] = int(cfg["size"])
    except (TypeError, ValueError):
        cfg["size"] = DEFAULTS["size"]
    return cfg


def save_config(cfg):
    CFG_DIR.mkdir(parents=True, exist_ok=True)
    keep = {k: cfg[k] for k in DEFAULTS if k in cfg}
    CFG_FILE.write_text(json.dumps(keep, indent=2) + "\n")


def slug(name):
    return re.sub(r"[^a-z0-9-]+", "-", name.strip().lower()).strip("-") or DEFAULTS["pokemon"]


def _find(obj, key):
    """Find a numeric value for key anywhere in a nested payload."""
    if isinstance(obj, dict):
        v = obj.get(key)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return v
        for child in obj.values():
            v = _find(child, key)
            if v is not None:
                return v
    elif isinstance(obj, list):
        for child in obj:
            v = _find(child, key)
            if v is not None:
                return v
    return None


def remaining_from(payload):
    """Remaining context %, preferring context_window, tolerant of other shapes."""
    if not isinstance(payload, dict):
        return 100.0
    scopes = [payload.get("context_window"), payload]
    for scope in scopes:
        if scope is None:
            continue
        r = _find(scope, "remaining_percentage")
        if r is not None:
            return clamp(r)
        u = _find(scope, "used_percentage")
        if u is not None and scope is not payload:
            return clamp(100 - u)
    # A bare used_percentage elsewhere could be a rate limit, so only trust
    # it inside context_window (handled above).
    # No percentages: work it out from the live token counts, which some CLIs
    # send as context_window.current_usage (Copilot CLI does).
    cw = payload.get("context_window")
    if isinstance(cw, dict):
        # Copilot CLI (1.0.128) leaves the fields above null and sends these.
        if _num(cw.get("current_context_used_percentage")) is not None:
            return clamp(100 - cw["current_context_used_percentage"])
        size = (_num(cw.get("context_window_size")) or _num(cw.get("displayed_context_limit"))
                or _num(cw.get("max_tokens")) or _num(cw.get("limit")))
        if _num(cw.get("remaining_tokens")) is not None and size:
            return clamp(cw["remaining_tokens"] * 100.0 / size)
        used = None
        cu = cw.get("current_usage")
        if isinstance(cu, dict):
            parts = [_num(v) for k, v in cu.items() if "input" in k and _num(v) is not None]
            used = sum(parts) if parts else None
        elif _num(cu) is not None:
            used = _num(cu)
        for k in ("current_context_tokens", "used_tokens", "tokens_used", "current_tokens"):
            if used is None and _num(cw.get(k)) is not None:
                used = _num(cw.get(k))
        if used is not None and size:
            return clamp(100 - used * 100.0 / size)
    # Early in a session there may be nothing yet: show full HP.
    return 100.0


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def window_size_from(payload):
    """Context window size in tokens, if the payload says."""
    if not isinstance(payload, dict):
        return None
    cw = payload.get("context_window") or {}
    v = _find(cw, "context_window_size") or _num(cw.get("displayed_context_limit") if isinstance(cw, dict) else None)
    return int(v) if v and v > 0 else None


def clamp(v):
    return max(0.0, min(100.0, float(v)))


def tier_for(pct):
    for t in TIERS:
        if pct >= t[0]:
            return t
    return TIERS[-1]


# Set by status() for the duration of one render: the Pokémon's level and an
# optional message (an evolution announcement) that replaces the tier message.
_RENDER = {"level": None, "msg": None}


def _level(p):
    return _RENDER["level"] if _RENDER["level"] is not None else max(1, (p + 1) // 2)


def _msg(default):
    return _RENDER["msg"] or default


def hp_colour(pct):
    return GREEN if pct > 50 else YELLOW if pct >= 20 else RED


# --------------------------------------------------------------------------
# Image decoding (PNG and GIF, stdlib only)
# --------------------------------------------------------------------------

def decode_png(data):
    """Return (w, h, [frame]) where frame is a list of (r,g,b) or None."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    pos, idat, plte, trns = 8, bytearray(), None, None
    w = h = depth = ctype = interlace = 0
    while pos < len(data):
        (ln,) = struct.unpack(">I", data[pos:pos + 4])
        typ, body = data[pos + 4:pos + 8], data[pos + 8:pos + 8 + ln]
        pos += 12 + ln
        if typ == b"IHDR":
            w, h, depth, ctype, _, _, interlace = struct.unpack(">IIBBBBB", body)
        elif typ == b"PLTE":
            plte = [tuple(body[i:i + 3]) for i in range(0, len(body), 3)]
        elif typ == b"tRNS":
            trns = body
        elif typ == b"IDAT":
            idat += body
        elif typ == b"IEND":
            break
    if interlace:
        raise ValueError("interlaced PNG not supported")
    chans = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ctype]
    bits = chans * depth
    stride = (w * bits + 7) // 8
    bpp = max(1, bits // 8)
    raw = zlib.decompress(bytes(idat))
    prev = bytearray(stride)
    rows = []
    i = 0
    for _ in range(h):
        f = raw[i]
        line = bytearray(raw[i + 1:i + 1 + stride])
        i += 1 + stride
        if f == 1:
            for x in range(bpp, stride):
                line[x] = (line[x] + line[x - bpp]) & 255
        elif f == 2:
            for x in range(stride):
                line[x] = (line[x] + prev[x]) & 255
        elif f == 3:
            for x in range(stride):
                left = line[x - bpp] if x >= bpp else 0
                line[x] = (line[x] + ((left + prev[x]) >> 1)) & 255
        elif f == 4:
            for x in range(stride):
                a = line[x - bpp] if x >= bpp else 0
                b = prev[x]
                c = prev[x - bpp] if x >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if pa <= pb and pa <= pc else b if pb <= pc else c
                line[x] = (line[x] + pr) & 255
        rows.append(line)
        prev = line

    maxv = (1 << depth) - 1
    trans_key = None
    if trns is not None and ctype == 0 and len(trns) >= 2:
        trans_key = struct.unpack(">H", trns[:2])[0]
    elif trns is not None and ctype == 2 and len(trns) >= 6:
        trans_key = struct.unpack(">HHH", trns[:6])

    px = []
    for line in rows:
        if depth == 8:
            s = line
        elif depth == 16:
            s = [(line[k] << 8) | line[k + 1] for k in range(0, len(line), 2)]
        else:
            s = []
            per = 8 // depth
            for byte in line:
                for k in range(per):
                    s.append((byte >> (8 - depth * (k + 1))) & maxv)
        scale = 255.0 / maxv
        for x in range(w):
            if ctype == 3:
                k = s[x]
                alpha = trns[k] if trns is not None and k < len(trns) else 255
                px.append(plte[k] if alpha > 127 and k < len(plte) else None)
            elif ctype == 6:
                r, g, b, a = s[4 * x:4 * x + 4]
                px.append((r * scale, g * scale, b * scale) if a * scale > 127 else None)
            elif ctype == 2:
                r, g, b = s[3 * x:3 * x + 3]
                px.append(None if trans_key == (r, g, b) else (r * scale, g * scale, b * scale))
            elif ctype == 4:
                v, a = s[2 * x:2 * x + 2]
                px.append((v * scale,) * 3 if a * scale > 127 else None)
            else:
                v = s[x]
                px.append(None if trans_key == v else (v * scale,) * 3)
    return w, h, [px]


def _lzw(data, min_size, count):
    clear, eoi = 1 << min_size, (1 << min_size) + 1
    base = [bytes([i]) for i in range(clear)] + [b"", b""]
    table = list(base)
    size = min_size + 1
    out = bytearray()
    prev = None
    acc = bits = i = 0
    n = len(data)
    while len(out) < count:
        while bits < size and i < n:
            acc |= data[i] << bits
            bits += 8
            i += 1
        if bits < size:
            break
        code = acc & ((1 << size) - 1)
        acc >>= size
        bits -= size
        if code == clear:
            table = list(base)
            size = min_size + 1
            prev = None
            continue
        if code == eoi:
            break
        if prev is None:
            entry = table[code] if code < len(table) else b"\x00"
        elif code < len(table):
            entry = table[code]
            if len(table) < 4096:
                table.append(prev + entry[:1])
        else:
            entry = prev + prev[:1]
            if len(table) < 4096:
                table.append(entry)
        out += entry
        prev = entry
        if len(table) == (1 << size) and size < 12:
            size += 1
    if len(out) < count:
        out += bytes(count - len(out))
    return out[:count]


def decode_gif(data, max_frames=48):
    """Return (w, h, frames, delays_ms), compositing frames onto a canvas."""
    if data[:6] not in (b"GIF87a", b"GIF89a"):
        raise ValueError("not a GIF")
    W, H, flags = struct.unpack("<HHB", data[6:11])
    pos = 13
    gct = None
    if flags & 0x80:
        n = 2 << (flags & 7)
        gct = [tuple(data[pos + 3 * k:pos + 3 * k + 3]) for k in range(n)]
        pos += 3 * n
    canvas = [None] * (W * H)
    frames, delays = [], []
    trans, disposal, delay = None, 0, 10
    while pos < len(data) and len(frames) < max_frames:
        b = data[pos]
        pos += 1
        if b == 0x3B:
            break
        if b == 0x21:
            label = data[pos]
            pos += 1
            if label == 0xF9:
                size = data[pos]
                packed = data[pos + 1]
                (delay,) = struct.unpack("<H", data[pos + 2:pos + 4])
                disposal = (packed >> 2) & 7
                trans = data[pos + 4] if packed & 1 else None
                pos += 1 + size
            while pos < len(data) and data[pos]:
                pos += data[pos] + 1
            pos += 1
        elif b == 0x2C:
            x0, y0, w, h, f = struct.unpack("<HHHHB", data[pos:pos + 9])
            pos += 9
            pal = gct
            if f & 0x80:
                n = 2 << (f & 7)
                pal = [tuple(data[pos + 3 * k:pos + 3 * k + 3]) for k in range(n)]
                pos += 3 * n
            min_size = data[pos]
            pos += 1
            buf = bytearray()
            while pos < len(data) and data[pos]:
                n = data[pos]
                buf += data[pos + 1:pos + 1 + n]
                pos += n + 1
            pos += 1
            idx = _lzw(bytes(buf), min_size, w * h)
            if f & 0x40:  # interlaced: reorder rows
                order = (list(range(0, h, 8)) + list(range(4, h, 8)) +
                         list(range(2, h, 4)) + list(range(1, h, 2)))
                fixed = bytearray(w * h)
                for src, dst in enumerate(order):
                    fixed[dst * w:(dst + 1) * w] = idx[src * w:(src + 1) * w]
                idx = fixed
            saved = canvas[:] if disposal == 3 else None
            pal = pal or [(0, 0, 0)] * 256
            for yy in range(h):
                Y = y0 + yy
                if Y >= H:
                    break
                row = yy * w
                for xx in range(w):
                    X = x0 + xx
                    if X >= W:
                        break
                    k = idx[row + xx]
                    if k != trans and k < len(pal):
                        canvas[Y * W + X] = pal[k]
            frames.append(canvas[:])
            delays.append(max(20, delay * 10))
            if disposal == 2:
                for yy in range(y0, min(H, y0 + h)):
                    for xx in range(x0, min(W, x0 + w)):
                        canvas[yy * W + xx] = None
            elif disposal == 3 and saved is not None:
                canvas = saved
            trans, disposal, delay = None, 0, 10
        else:
            break
    if not frames:
        raise ValueError("GIF has no frames")
    return W, H, frames, delays


def decode_image(data):
    if data[:4] == b"\x89PNG":
        w, h, frames = decode_png(data)
        return w, h, frames
    w, h, frames, _ = decode_gif(data)
    return w, h, frames


# --------------------------------------------------------------------------
# Resampling and rendering
# --------------------------------------------------------------------------

def bbox(w, h, frames):
    x0, y0, x1, y1 = w, h, -1, -1
    for f in frames:
        for y in range(h):
            row = y * w
            for x in range(w):
                if f[row + x] is not None:
                    if x < x0:
                        x0 = x
                    if x > x1:
                        x1 = x
                    if y < y0:
                        y0 = y
                    if y > y1:
                        y1 = y
    if x1 < 0:
        return 0, 0, 1, 1
    return x0, y0, x1 - x0 + 1, y1 - y0 + 1


def resample(w, frame, box, tw, th, keep_dark=False):
    """Scale pixel art down without blurring: each target pixel takes the
    most common opaque colour in its block, never an average."""
    bx, by, bw, bh = box
    out = []
    for ty in range(th):
        sy0 = by + ty * bh // th
        sy1 = max(sy0 + 1, by + (ty + 1) * bh // th)
        for tx in range(tw):
            sx0 = bx + tx * bw // tw
            sx1 = max(sx0 + 1, bx + (tx + 1) * bw // tw)
            tot = 0
            counts = {}
            for y in range(sy0, sy1):
                row = y * w
                for x in range(sx0, sx1):
                    tot += 1
                    p = frame[row + x]
                    if p is not None:
                        k = tuple(int(c) for c in p)
                        counts[k] = counts.get(k, 0) + 1
            n = sum(counts.values())
            if n and keep_dark:
                # Pixel-art outlines are one pixel wide: keep them when halving.
                dark = [k for k in counts if k[0] * 0.3 + k[1] * 0.59 + k[2] * 0.11 < 70]
                if dark:
                    out.append(max(dark, key=lambda k: counts[k]))
                    continue
            if n and n * 2 >= tot:
                out.append(max(counts.items(), key=lambda kv: kv[1])[0])
            else:
                out.append(None)
    return out


def shrink(w, h, frames, rows=None, max_px=None, factor=None):
    """Crop to the sprite and scale it down.

    rows: fit exactly `rows` terminal lines (2 px per line).
    max_px: shrink by the smallest whole-number factor that fits, which
    keeps pixel art crisp.
    """
    box = bbox(w, h, frames)
    if factor:
        tw, th = int(math.ceil(box[2] / factor)), int(math.ceil(box[3] / factor))
        return tw, th, [resample(w, fr, box, tw, th, keep_dark=factor > 1) for fr in frames]
    if max_px:
        f = max(1, -(-box[3] // max_px))
        tw, th = -(-box[2] // f), -(-box[3] // f)
    else:
        th = rows * 2
        tw = max(1, round(box[2] * th / box[3]))
    return tw, th, [resample(w, fr, box, tw, th) for fr in frames]


def apply_effect(c, effect):
    if c is None:
        return None
    if effect == "fainted":
        lum = (c[0] * 0.3 + c[1] * 0.59 + c[2] * 0.11) * 0.6
        return (lum, lum, lum)
    if effect == "flash":
        return (c[0] * 0.55 + 115, c[1] * 0.55 + 18, c[2] * 0.55 + 18)
    return c


def halfblocks(tw, th, px, effect=None):
    """Render pixels as lines of ▀/▄ with 24-bit colour."""
    lines = []
    for y in range(0, th, 2):
        parts = []
        for x in range(tw):
            t = apply_effect(px[y * tw + x], effect)
            b = apply_effect(px[(y + 1) * tw + x], effect) if y + 1 < th else None
            if t and b:
                parts.append(fg(t) + bg(b) + "▀")
            elif t:
                parts.append("\x1b[49m" + fg(t) + "▀")
            elif b:
                parts.append("\x1b[49m" + fg(b) + "▄")
            else:
                parts.append("\x1b[0m ")
        lines.append("".join(parts) + RESET)
    return lines


ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def visible_len(s):
    return len(ANSI_RE.sub("", s))


# --------------------------------------------------------------------------
# Sprite fetching and caching
# --------------------------------------------------------------------------

def http_get(url, timeout=8):
    req = urllib.request.Request(url, headers={"User-Agent": "pokeContextHP/" + VERSION})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def species_list(allow_network=True):
    """[(id, name)] for every species, cached after the first download."""
    path = CACHE_DIR / "species.json"
    try:
        return [tuple(x) for x in json.loads(path.read_text())]
    except (OSError, ValueError):
        pass
    if not allow_network:
        return []
    data = json.loads(http_get(SPECIES_URL, timeout=15))
    out = []
    for item in data.get("results", []):
        m = re.search(r"/(\d+)/?$", item.get("url", ""))
        if m:
            out.append((int(m.group(1)), item["name"]))
    out.sort()
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out))
    return out


def resolve_id(name, allow_network=True):
    name = slug(str(name))
    if name.isdigit():
        return int(name)
    for i, n in species_list(allow_network):
        if n == name:
            return i
    raise LookupError("No Pokémon called %r" % name)


def display_name(name):
    return " ".join(p.capitalize() for p in str(name).split("-"))


def sprite_path(pid, shiny, icon=False):
    d = CACHE_DIR / "sprites"
    tag = "-icon" if icon else "-shiny" if shiny else ""
    for ext in ("gif", "png"):
        p = d / ("%d%s.%s" % (pid, tag, ext))
        if p.exists():
            return p
    return None


def download_sprite(pid, shiny=False, icon=False):
    d = CACHE_DIR / "sprites"
    d.mkdir(parents=True, exist_ok=True)
    if icon:
        data = http_get(ICON_URL % pid)
        decode_image(data)
        p = d / ("%d-icon.png" % pid)
        p.write_bytes(data)
        return p
    tag = "/shiny" if shiny else ""
    urls = []
    if pid <= ANIMATED_MAX_ID:
        urls.append(("gif", "%s/versions/generation-v/black-white/animated%s/%d.gif" % (SPRITES, tag, pid)))
    urls.append(("png", "%s%s/%d.png" % (SPRITES, tag, pid)))
    last = None
    for ext, url in urls:
        try:
            data = http_get(url)
            decode_image(data)  # make sure it is usable before caching
        except Exception as e:  # noqa: BLE001 - try the next source
            last = e
            continue
        p = d / ("%d%s.%s" % (pid, "-shiny" if shiny else "", ext))
        p.write_bytes(data)
        return p
    raise RuntimeError("Couldn't download a sprite for #%d (%s)" % (pid, last))


def frames_for(pid, shiny, rows, icon=False, native=False):
    """Pre-scaled frames for a sprite, cached per size. native=True keeps
    the full sprite at its original pixel size (cropped, never scaled)."""
    tag = "-icon" if icon else "-shiny" if shiny else ""
    if native and not icon:
        tag += "-native"
    key = CACHE_DIR / "frames" / ("v2-%d%s-%s.json" % (pid, tag, ("%g" % rows)))
    try:
        d = json.loads(key.read_text())
        return d["w"], d["h"], [[tuple(p) if p else None for p in f] for f in d["frames"]]
    except (OSError, ValueError, KeyError):
        pass
    src = sprite_path(pid, shiny, icon)
    if src is None:
        return None
    w, h, frames = decode_image(src.read_bytes())
    if icon:  # party icons: native size (rows=1) or halved (rows=2)
        tw, th, small = shrink(w, h, frames, factor=max(1, rows))
    elif native:
        tw, th, small = shrink(w, h, frames, factor=1)
    else:
        tw, th, small = shrink(w, h, frames, rows)
    key.parent.mkdir(parents=True, exist_ok=True)
    key.write_text(json.dumps({"w": tw, "h": th, "frames": small}))
    return tw, th, small


def spawn_fetch(name, shiny, icon=False):
    """Download in the background so the status line never blocks."""
    lock = CACHE_DIR / "fetch.lock"
    try:
        if lock.exists() and time.time() - lock.stat().st_mtime < 60:
            return
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        lock.write_text(name)
        args = [sys.executable, os.path.abspath(__file__), "fetch", name]
        if shiny:
            args.append("--shiny")
        if icon:
            args.append("--icon")
        kw = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
        if os.name == "nt":
            kw["creationflags"] = 0x00000008  # DETACHED_PROCESS
        else:
            kw["start_new_session"] = True
        subprocess.Popen(args, **kw)
    except OSError:
        pass


# --------------------------------------------------------------------------
# Levels and evolution
# --------------------------------------------------------------------------

SPECIES_ONE = "https://pokeapi.co/api/v2/pokemon-species/%d/"
# Levels for evolutions that don't happen by level in the games (stones,
# trades, friendship), by position in the chain: the second form arrives at
# Lv21 (79% context left) and the third at Lv51 (49% left).
FALLBACK_LEVELS = {1: 21, 2: 51}
EVOLVE_MESSAGE_SECONDS = 12


def level_for(pct):
    """Lv5 in a fresh chat, rising to Lv100 as the context window fills."""
    used = 100 - pct
    return max(5, min(100, 5 + int(round(used * 0.95))))


def _id_from(url):
    m = re.search(r"/(\d+)/?$", url or "")
    return int(m.group(1)) if m else None


def parse_chain(node, pid):
    """From an evolution-chain tree, the stages from `pid` onwards:
    [[id, name, evolve_level, position_in_chain], ...]. Branches (Eevee)
    follow the first listed evolution."""
    def find(n, trail):
        here = trail + [n]
        if _id_from(n["species"]["url"]) == pid:
            return here
        for child in n.get("evolves_to") or []:
            got = find(child, here)
            if got:
                return got
        return None

    path = find(node, [])
    if not path:
        return [[pid, None, None, 0]]
    pos = len(path) - 1
    cur = path[-1]
    stages = [[pid, cur["species"]["name"], None, pos]]
    while cur.get("evolves_to"):
        cur = cur["evolves_to"][0]
        pos += 1
        lvl = None
        for d in cur.get("evolution_details") or []:
            if d.get("min_level"):
                lvl = d["min_level"]
                break
        stages.append([_id_from(cur["species"]["url"]), cur["species"]["name"], lvl, pos])
    return stages


def chain_for(pid, allow_network=False):
    path = CACHE_DIR / "chains" / ("%d.json" % pid)
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        pass
    if not allow_network:
        return None
    species = json.loads(http_get(SPECIES_ONE % pid))
    chain = json.loads(http_get(species["evolution_chain"]["url"]))
    stages = parse_chain(chain["chain"], pid)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(stages))
    return stages


def evolve_levels(stages):
    """The level each stage after the first is reached at, always rising."""
    out, prev = [], 0
    for _, _, lvl, pos in stages[1:]:
        t = lvl or FALLBACK_LEVELS.get(pos, 51)
        t = max(t, prev + 1)
        out.append(t)
        prev = t
    return out


def _load_state():
    try:
        return json.loads((CACHE_DIR / "state.json").read_text())
    except (OSError, ValueError):
        return {}


def _save_state(state):
    try:
        if len(state) > 50:  # forget the oldest sessions
            keep = sorted(state.items(), key=lambda kv: kv[1].get("seen", 0))[-50:]
            state = dict(keep)
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = CACHE_DIR / "state.json.tmp"
        tmp.write_text(json.dumps(state))
        os.replace(tmp, CACHE_DIR / "state.json")
    except OSError:
        pass


def progress(cfg, pct, session=None, allow_fetch=True, now=None):
    """Level, current form and any evolution message for this render.

    Level follows context used. Within a session the highest level is kept,
    so /compact restores HP (a Pokémon Center visit) without undoing growth.
    """
    now = time.time() if now is None else now
    base = cfg["pokemon"]
    level = level_for(pct)
    state = _load_state() if session else {}
    mine = state.get(session, {}) if session else {}
    if mine.get("base") == base:
        level = max(level, mine.get("level", 0))
    else:
        mine = {"base": base}
    info = {"name": base, "level": level, "msg": None}
    stage = 0
    if cfg.get("evolve", True):
        try:
            pid = resolve_id(base, allow_network=False)
        except LookupError:
            pid = None
        stages = chain_for(pid) if pid is not None else None
        if pid is not None and stages is None and allow_fetch:
            spawn_fetch(base, cfg.get("shiny", False), icon=cfg.get("style") == "party")
        if stages:
            for k, t in enumerate(evolve_levels(stages), start=1):
                if level >= t:
                    stage = k
            info["name"] = stages[stage][1] or base
            prev = mine.get("stage")
            if prev is not None and stage > prev and prev < len(stages):
                mine["evolved"] = [stages[prev][1] or base, info["name"], now]
    if session:
        ev = mine.get("evolved")
        if ev and now - ev[2] < EVOLVE_MESSAGE_SECONDS:
            info["msg"] = "%s evolved into %s!" % (display_name(ev[0]).upper(), display_name(ev[1]).upper())
        mine.update(stage=stage, level=level, seen=now)
        state[session] = mine
        _save_state(state)
    return info


def next_frame():
    """The current animation frame: one step per second, so a status line
    re-run every second (refreshInterval: 1) animates steadily."""
    return int(time.time())


# --------------------------------------------------------------------------
# Status line
# --------------------------------------------------------------------------

FRAME = (150, 156, 168)
AMBER, AMBER_INK = (240, 164, 48), (40, 24, 0)
TRACK, TRACK_TOP = (38, 40, 46), (54, 57, 64)
BOX_W = 34  # inner width of the battle box


def fmt_tokens(n):
    return "%dk" % round(n / 1000) if n >= 1000 else "%d" % n


def lighter(c, amount=0.45):
    return tuple(v + (255 - v) * amount for v in c)


def hp_bar(pct, cells, fainted=False):
    """Two-tone bar: a light stripe on top, like the handheld games."""
    col = hp_colour(pct)
    fill = int(round(pct / 100 * cells))
    if pct > 0 and fill == 0:
        fill = 1
    if fainted:
        fill = min(fill, 1)
    on = fg(lighter(col)) + bg(col) + "▀" * fill
    off = fg(TRACK_TOP) + bg(TRACK) + "▀" * (cells - fill)
    return on + off + RESET


def battle_block(name, pct, window=None, compact=False):
    """A framed HP box modelled on the DS-era battle screens."""
    _, label, _, msg = tier_for(pct)
    msg = _msg(msg)
    if len(msg) > BOX_W - 4 and " evolved into " in msg:
        msg = "Evolved into " + msg.split(" evolved into ", 1)[1]
    msg = msg[:BOX_W - 4]
    fainted = label == "fainted"
    p = int(round(pct))
    W = BOX_W
    fr = fg(FRAME)
    nm = display_name(name).upper()[:16]
    lv = "Lv%d" % _level(p)
    dashes = W + 2 - (3 + len(nm) + 1 + 1 + len(lv) + 3)
    top = (fr + "╭─ " + RESET + fg(GREY if fainted else WHITE) + BOLD + nm + RESET +
           fr + " " + "─" * max(1, dashes) + " " + RESET + fg(SOFT) + lv + RESET + fr + " ─╮" + RESET)
    pill = (bg(GREY) + fg(TRACK) if fainted else bg(AMBER) + fg(AMBER_INK)) + BOLD + " HP " + RESET
    pct_txt = "%3d%%" % p
    cells = W - 7 - (5 if compact else 0)
    hp = fr + "│" + RESET + " " + pill + " " + hp_bar(pct, cells, fainted)
    if compact:
        hp += " " + fg(hp_colour(pct)) + pct_txt + RESET
    hp += " " + fr + "│" + RESET
    if window:
        nums = "%s / %s" % (fmt_tokens(window * pct / 100), fmt_tokens(window))
    else:
        nums = pct_txt.strip()
    mid = fr + "│" + RESET + " " * (W - 1 - len(nums)) + fg(WHITE) + BOLD + nums + RESET + " " + fr + "│" + RESET
    msg_col = (fg(RED) + BOLD) if fainted else fg(PINK) if label == "low" else fg(SOFT)
    tail = max(1, W - 3 - len(msg))
    bottom = fr + "╰─ " + RESET + msg_col + msg + RESET + fr + " " + "─" * tail + "╯" + RESET
    return [top, hp, bottom] if compact else [top, hp, mid, bottom]


PANEL, PANEL_EDGE = (44, 86, 120), (125, 205, 230)
FAINT_PANEL, FAINT_EDGE = (122, 46, 56), (232, 124, 124)
LOW_EDGE = (245, 152, 52)
DIALOG, DIALOG_INK = (244, 244, 238), (52, 52, 52)
LV_INK = (205, 226, 238)


def party_card(name, pct, window=None, sprite=None, tick=0, hop=True):
    """One slot from the DS-era party screen, with the nudge underneath.

    The Pokémon sits fully inside the panel, and the panel's height depends
    only on the sprite's size, never on the animation frame, so the status
    line keeps a constant height and nothing around it jumps.
    """
    _, label, _, msg = tier_for(pct)
    msg = _msg(msg)
    fainted, low = label == "fainted", label == "low"
    panel = FAINT_PANEL if fainted else PANEL
    edge = FAINT_EDGE if fainted else LOW_EDGE if low else PANEL_EDGE
    sw, sh, spx = sprite if sprite else (8, 0, [])
    tx = 2 + sw + 2                     # first text column
    C = max(41, tx + 2 + 24)            # card width in columns
    PH = max(10, sh + 4)                # border, sprite, one pixel to hop, border
    PH += PH % 2
    R = PH // 2                         # card height in lines
    top, bot = 0, PH - 1
    text_line = max(1, (R - 3) // 2)    # three text lines, centred

    canvas = [[None] * C for _ in range(PH)]
    for y in range(top, bot + 1):
        for x in range(C):
            if x in (0, C - 1) and y in (top, bot):
                continue                # rounded corners
            canvas[y][x] = edge if (y in (top, bot) or x in (0, C - 1)) else panel
    if spx:
        effect = "fainted" if fainted else "flash" if low and tick % 2 else None
        y0 = bot - sh - (tick % 2 if hop else 0)  # stands on the bottom edge, hops 1 px
        for y in range(sh):
            for x in range(sw):
                c = apply_effect(spx[y * sw + x], effect)
                if c is not None and 0 <= y0 + y < PH:
                    canvas[y0 + y][2 + x] = c

    area = C - 2 - tx
    p = int(round(pct))
    text = {}

    def put(row, col, s, colour, back=None, bold=False):
        for i, ch in enumerate(s):
            if col + i < area:
                text[(row, col + i)] = (ch, colour, back or panel, bold)

    put(0, 0, display_name(name).upper()[:area].ljust(area), GREY if fainted else WHITE, bold=True)
    put(1, 0, "HP", GREY if fainted else AMBER, TRACK, True)
    put(1, 2, " ", WHITE, TRACK)
    cells = area - 3
    col = hp_colour(pct)
    fill = int(round(pct / 100 * cells))
    if pct > 0 and fill == 0:
        fill = 1
    for i in range(cells):
        on = i < fill
        text[(1, 3 + i)] = ("▀", lighter(col) if on else TRACK_TOP, col if on else TRACK, False)
    nums = ("%s/ %s" % (fmt_tokens(window * pct / 100), fmt_tokens(window))) if window else "%d/ 100" % p
    lv = "Lv%d" % _level(p)
    put(2, 0, lv, LV_INK, bold=True)
    put(2, len(lv), " " * max(0, area - len(lv) - len(nums)), WHITE)
    put(2, area - len(nums), nums, WHITE, bold=True)

    lines = []
    for r in range(R):
        parts = []
        for x in range(C):
            k = (r - text_line, x - tx)
            if 0 <= k[0] <= 2 and 0 <= k[1] < area and k in text:
                ch, f, b, bold = text[k]
                parts.append(RESET + (BOLD if bold else "") + fg(f) + bg(b) + ch)
                continue
            t, b = canvas[2 * r][x], canvas[2 * r + 1][x]
            if t and b:
                parts.append(RESET + fg(t) + bg(b) + "▀")
            elif t:
                parts.append(RESET + fg(t) + "▀")
            elif b:
                parts.append(RESET + fg(b) + "▄")
            else:
                parts.append(RESET + " ")
        lines.append("".join(parts) + RESET)

    # The nudge sits on the terminal's own background, like battle text.
    ink = RED if fainted else PINK if low else SOFT
    arrow = fg(edge) + "▸" + RESET
    body = (fg(ink) + (BOLD if fainted or low else "") + msg + RESET)
    lines.append(" " + arrow + " " + body + " " * max(0, C - 3 - len(msg)))
    return lines


def battle_line(name, pct):
    _, label, _, msg = tier_for(pct)
    msg = _msg(msg)
    nm = display_name(name).upper()
    return (fg(GREY if label == "fainted" else WHITE) + BOLD + nm + RESET + " " +
            bg(AMBER) + fg(AMBER_INK) + BOLD + " HP " + RESET + " " + hp_bar(pct, 20, label == "fainted") +
            " " + fg(hp_colour(pct)) + "%d%%" % round(pct) + RESET + "  " +
            (fg(PINK) if pct < 25 else fg(SOFT)) + msg + RESET)


def text_block(name, pct, tick=0):
    _, label, msg, _ = tier_for(pct)
    msg = _msg(msg)
    p = int(round(pct))
    col = hp_colour(pct)
    cells = 20
    fill = int(round(pct / 100 * cells))
    if pct > 0 and fill == 0:
        fill = 1
    name_col = GREY if label == "fainted" else WHITE
    tag = ""
    if label == "fainted":
        tag = " " + bg((153, 27, 27)) + fg((254, 226, 226)) + " FNT " + RESET
    elif label == "low":
        tag = " " + fg(RED) + BOLD + "!!" + RESET
    line1 = (fg(name_col) + BOLD + display_name(name).upper() + RESET +
             fg(GREY) + "  Lv.%d" % _level(p) + RESET + tag)
    line2 = (fg(YELLOW) + BOLD + "HP " + RESET + fg(col) + "█" * fill + RESET +
             fg(DIM) + "░" * (cells - fill) + RESET + " " + fg(col) + "%3d%%" % p + RESET)
    line3 = fg(PINK if pct < 25 else SOFT) + msg + RESET
    return [line1, line2, line3]


def one_line(name, pct):
    a, b, c = text_block(name, pct)
    return a + "  " + b + "  " + c


def party_status(pct, cfg, tick=None, allow_fetch=True, window=None):
    """The party-screen card, using PokeAPI's party icon when there is one."""
    name = cfg["pokemon"]
    animate = cfg.get("animate", True)
    try:
        pid = resolve_id(name, allow_network=False)
    except LookupError:
        pid = None
    sprite = None
    use_full_sprite = cfg.get("icon") == "sprite"
    if pid is not None:
        for icon in ((False,) if use_full_sprite else (True, False)):
            try:
                rows = ICON_FACTOR.get(cfg.get("icon"), 1) if icon else 4
                sprite = frames_for(pid, False if icon else cfg["shiny"], rows, icon,
                                    native=use_full_sprite)
            except (OSError, ValueError):
                sprite = None
            if sprite:
                break
    if allow_fetch:
        no_icon = pid is not None and (CACHE_DIR / "sprites" / ("%d-icon.none" % pid)).exists()
        if sprite is None or (pid is not None and not no_icon and sprite_path(pid, False, True) is None):
            spawn_fetch(name, cfg["shiny"], icon=True)
    if tick is None:
        tick = next_frame()
    px = None
    if sprite:
        tw, th, frames = sprite
        px = (tw, th, frames[tick % len(frames)] if animate else frames[0])
    return "\n".join(party_card(name, pct, window, px, tick if animate else 0,
                                 hop=not (use_full_sprite and sprite and len(sprite[2]) > 1)))


def term_size():
    """(columns, lines) of the terminal the CLI runs in, or None if unknown.

    Claude Code passes COLUMNS and LINES. Otherwise ask the terminal itself,
    which works even though our stdout is a pipe.
    """
    cols, lines = os.environ.get("COLUMNS", ""), os.environ.get("LINES", "")
    if cols.isdigit() and lines.isdigit():
        return int(cols), int(lines)
    if os.name != "nt":
        try:
            fd = os.open("/dev/tty", os.O_RDONLY | getattr(os, "O_NOCTTY", 0))
            try:
                sz = os.get_terminal_size(fd)
                return sz.columns, sz.lines
            finally:
                os.close(fd)
        except OSError:
            pass
    return None


real_term_size = term_size


def truncate_visible(text, width):
    """Cut a line to `width` visible characters, keeping colour codes intact."""
    out, n = [], 0
    for part in re.split(r"(\x1b\[[0-9;]*m)", text):
        if not part:
            continue
        if part.startswith("\x1b["):
            out.append(part)
            continue
        room = width - n
        if room <= 0:
            break
        out.append(part[:room])
        n += min(len(part), room)
    return "".join(out) + RESET


def _candidates(cfg):
    """The configured look first, then smaller versions of it."""
    style = cfg.get("style", "party")
    out = [cfg]
    if style == "party":
        # Step down only to sizes that still look good; small and tiny are
        # used only if you pick them yourself.
        order = ["sprite", "full", "medium"]
        cur = cfg.get("icon", "full")
        if cur in order:
            out += [dict(cfg, icon=i) for i in order[order.index(cur) + 1:]]
    elif cfg.get("size", 4) > 0:
        out += [dict(cfg, size=r) for r in (8, 6, 4, 3) if r < cfg["size"]]
    return out


def status(pct, cfg, tick=None, allow_fetch=True, window=None, session=None, size="auto"):
    """Return the status line text for a remaining percentage.

    size: (columns, lines) of the terminal, "auto" to detect, or None to skip
    fitting. The card only appears when it fits in `space`% of the terminal's
    height (default 25) and its width, stepping down to a medium icon if
    needed. If even that doesn't fit, nothing is shown (fallback "hide") or a
    single line (fallback "line"), so it helps when there's room and stays out
    of the way when there isn't.
    """
    info = progress(cfg, pct, session, allow_fetch)
    _RENDER.update(level=info["level"], msg=info["msg"])
    cfg = dict(cfg, pokemon=info["name"])
    try:
        if size == "auto":
            size = term_size()
        if not size:
            return _status(pct, cfg, tick, allow_fetch, window)
        cols, lines = size
        budget = int(lines * cfg.get("space", 25) / 100)
        if tick is None:
            tick = next_frame()
        if cfg.get("size", 4) > 0:
            for c in _candidates(cfg):
                out = _status(pct, c, tick, allow_fetch, window)
                rows = out.splitlines()
                if len(rows) <= budget and max(visible_len(r) for r in rows) <= cols:
                    return out
        if cfg.get("fallback", "hide") == "hide":
            return ""
        one = _status(pct, dict(cfg, size=0), tick, allow_fetch, window)
        return truncate_visible(one, max(1, cols - 1))
    finally:
        _RENDER.update(level=None, msg=None)


def _status(pct, cfg, tick=None, allow_fetch=True, window=None):
    name = cfg["pokemon"]
    rows = cfg["size"]
    style = cfg.get("style", "party")
    battle = style == "battle"
    if rows <= 0:
        return one_line(name, pct) if style == "classic" else battle_line(name, pct)
    if style == "party":
        return party_status(pct, cfg, tick, allow_fetch, window)
    rows = max(3, min(12, rows))
    try:
        pid = resolve_id(name, allow_network=False)
    except LookupError:
        pid = None
    sprite = None
    if pid is not None:
        try:
            sprite = frames_for(pid, cfg["shiny"], rows)
        except (OSError, ValueError):
            sprite = None
    if sprite is None:
        if allow_fetch:
            spawn_fetch(name, cfg["shiny"])
        if battle:
            return "\n".join(battle_block(name, pct, window, compact=rows < 4))
        return one_line(name, pct)
    tw, th, frames = sprite
    if tick is None:
        tick = next_frame()
    frame = frames[tick % len(frames)] if cfg.get("animate", True) else frames[0]
    label = tier_for(pct)[1]
    effect = "fainted" if label == "fainted" else "flash" if label == "low" and tick % 2 else None
    art = halfblocks(tw, th, frame, effect)
    if battle:
        text = battle_block(name, pct, window, compact=rows < 4)
    else:
        text = text_block(name, pct, tick)
    start = max(0, (len(art) - len(text)) // 2)
    lines = []
    for i, a in enumerate(art):
        j = i - start
        lines.append(a + "  " + (text[j] if 0 <= j < len(text) else ""))
    return "\n".join(line.rstrip() if not line.endswith(RESET) else line for line in lines)


def run_status(argv):
    cfg = load_config()
    pct = None
    window = None
    session = None
    if "--remaining" in argv:
        i = argv.index("--remaining")
        try:
            pct = clamp(float(argv[i + 1]))
        except (IndexError, ValueError):
            print("--remaining needs a number from 0 to 100", file=sys.stderr)
            return 2
    else:
        raw = "" if sys.stdin.isatty() else sys.stdin.read()
        try:
            payload = json.loads(raw) if raw.strip() else {}
        except ValueError:
            payload = {}
        # Keep the latest payload (overwritten each run) so wiring problems
        # are easy to see: ~/.cache/pokecontexthp/last-payload.json
        try:
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            (CACHE_DIR / "last-payload.json").write_text(raw)
        except OSError:
            pass
        pct = remaining_from(payload)
        window = window_size_from(payload)
        session = payload.get("session_id") or payload.get("sessionId")
        # No session id? The CLI process that runs us lasts one session.
        session = str(session) if session else "ppid-%d" % os.getppid()
    out = status(pct, cfg, window=window, session=session)
    if out:  # an empty status line takes no space at all
        sys.stdout.write(out + "\n")
    return 0


# --------------------------------------------------------------------------
# Commands: fetch, set, preview, install
# --------------------------------------------------------------------------

def _fetch_one(pid, shiny, icon):
    if icon and sprite_path(pid, False, True) is None:
        try:
            download_sprite(pid, icon=True)
        except Exception:  # noqa: BLE001
            (CACHE_DIR / "sprites" / ("%d-icon.none" % pid)).write_text("")
    if sprite_path(pid, shiny) is None:
        download_sprite(pid, shiny)


def cmd_fetch(argv):
    lock = CACHE_DIR / "fetch.lock"
    try:
        if not argv:
            print("usage: fetch NAME [--shiny]", file=sys.stderr)
            return 2
        shiny = "--shiny" in argv
        name = [a for a in argv if not a.startswith("--")][0]
        pid = resolve_id(name)
        try:
            for sid, sname, _, _ in (chain_for(pid, allow_network=True) or [])[1:]:
                if sid and sid != pid:
                    _fetch_one(sid, shiny, "--icon" in argv)
        except Exception:  # noqa: BLE001 - evolutions are a bonus
            pass
        if "--icon" in argv and sprite_path(pid, False, True) is None:
            try:
                download_sprite(pid, icon=True)
            except Exception:  # noqa: BLE001 - fall back to the full sprite
                (CACHE_DIR / "sprites" / ("%d-icon.none" % pid)).write_text("")
        if sprite_path(pid, shiny) is None:
            download_sprite(pid, shiny)
        return 0
    except Exception as e:  # noqa: BLE001
        print("fetch failed: %s" % e, file=sys.stderr)
        return 1
    finally:
        try:
            lock.unlink()
        except OSError:
            pass


def ensure_sprite(cfg, quiet=False):
    """Download the configured sprite now, if needed. Returns an error or None."""
    try:
        pid = resolve_id(cfg["pokemon"])
        if sprite_path(pid, cfg["shiny"]) is None:
            if not quiet:
                print("Downloading %s's sprite from PokeAPI…" % display_name(cfg["pokemon"]))
            download_sprite(pid, cfg["shiny"])
        if cfg.get("style") == "party" and sprite_path(pid, False, True) is None:
            try:
                download_sprite(pid, icon=True)
            except Exception:  # noqa: BLE001 - the full sprite is used instead
                pass
        if cfg.get("evolve", True):
            try:
                stages = chain_for(pid, allow_network=True) or []
                later = [st for st in stages[1:] if st[0]]
                if later and not quiet:
                    print("Downloading its evolutions: %s…" % ", ".join(display_name(st[1]) for st in later))
                for st in later:
                    _fetch_one(st[0], cfg["shiny"], cfg.get("style") == "party")
            except Exception as e:  # noqa: BLE001 - evolutions are a bonus
                if not quiet:
                    print("(Couldn't download evolutions: %s)" % e)
        return None
    except Exception as e:  # noqa: BLE001
        return str(e)


def cmd_set(argv):
    if len(argv) != 2:
        print("usage: set pokemon NAME | set style party|battle|classic | set icon full|medium|small|tiny|sprite | set size 3|4|6|8|0 | set shiny on|off | set animate on|off | set evolve on|off | set space 0-100 | set fallback hide|line")
        return 2
    key, val = argv[0].lower(), argv[1]
    cfg = load_config()
    if key == "pokemon":
        cfg["pokemon"] = slug(val)
        try:
            resolve_id(cfg["pokemon"])
        except LookupError:
            print("No Pokémon called %r. Try `pick` to search." % val)
            return 1
        except Exception as e:  # noqa: BLE001
            print("Couldn't check the name online (%s). Saved anyway." % e)
    elif key == "size":
        if not val.isdigit():
            print("size must be one of 0 (text only), 3, 4, 6 or 8")
            return 2
        cfg["size"] = int(val)
    elif key == "icon":
        if val.lower() not in ICON_SIZES:
            print("icon must be full, medium, small, tiny or sprite")
            return 2
        cfg["icon"] = val.lower()
    elif key == "style":
        if val.lower() not in STYLES:
            print("style must be battle or classic")
            return 2
        cfg["style"] = val.lower()
    elif key == "fallback":
        if val.lower() not in FALLBACKS:
            print("fallback must be hide (show nothing when the card doesn't fit) or line (show one line)")
            return 2
        cfg["fallback"] = val.lower()
    elif key == "space":
        if not val.isdigit() or not 0 <= int(val) <= 100:
            print("space is a percentage of the terminal's height, 0 to 100 (0 = always one line)")
            return 2
        cfg["space"] = int(val)
    elif key in ("shiny", "animate", "evolve"):
        cfg[key] = val.lower() in ("1", "true", "yes", "on")
    else:
        print("Unknown setting %r" % key)
        return 2
    save_config(cfg)
    if key in ("pokemon", "shiny"):
        err = ensure_sprite(cfg)
        if err:
            print("Saved, but the sprite didn't download: %s" % err)
    print("Saved: %s = %s" % (key, cfg[key]))
    return 0


def cmd_preview(argv):
    cfg = load_config()
    if cfg["size"] > 0:
        err = ensure_sprite(cfg)
        if err:
            print("(No sprite yet: %s. Showing text only.)\n" % err)
    for pct in (95, 65, 35, 15, 5):
        print(fg(GREY) + "── %d%% remaining " % pct + "─" * 30 + RESET)
        print(status(pct, cfg, tick=1 if pct == 15 else 0, allow_fetch=False, window=200000, size=None))
        print()
    return 0


def merge_status_line(settings_path, command, extra=None):
    """Add statusLine to a settings file, keeping everything else. Returns
    (previous statusLine or None, backup path or None)."""
    settings_path = Path(settings_path)
    data = {}
    backup = None
    if settings_path.exists():
        text = settings_path.read_text()
        if text.strip():
            try:
                data = json.loads(text)
            except ValueError:
                raise SystemExit("%s isn't valid JSON, so I left it alone." % settings_path)
            if not isinstance(data, dict):
                raise SystemExit("%s doesn't hold a JSON object, so I left it alone." % settings_path)
        backup = settings_path.with_name(settings_path.name + ".bak-%d" % int(time.time()))
        shutil.copy2(settings_path, backup)
    previous = data.get("statusLine")
    # refreshInterval re-runs the script every second so the sprite animates
    # between turns (Claude Code supports it; other CLIs may ignore it).
    data["statusLine"] = {"type": "command", "command": command, "padding": 0, "refreshInterval": 1}
    for k, v in (extra or {}).items():
        data.setdefault(k, v)
    settings_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = settings_path.with_name(settings_path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    os.replace(tmp, settings_path)
    return previous, backup


def installed_command(dest):
    if os.name == "nt":
        return '"%s" "%s"' % (sys.executable, dest)
    return '"%s" "%s"' % (sys.executable, dest)


def cmd_install(argv):
    dest = HOME / ".claude" / "pokecontexthp.py"
    dest.parent.mkdir(parents=True, exist_ok=True)
    if Path(__file__).resolve() != dest.resolve():
        shutil.copy2(__file__, dest)
    try:
        dest.chmod(0o755)
    except OSError:
        pass
    command = installed_command(dest)
    targets = []
    if "--copilot-only" not in argv:
        targets.append(("Claude Code", HOME / ".claude" / "settings.json", None))
    if "--copilot" in argv or "--copilot-only" in argv:
        targets.append(("Copilot CLI", HOME / ".copilot" / "settings.json", {"experimental": True}))
    for label, path, extra in targets:
        prev, backup = merge_status_line(path, command, extra)
        print("✓ %s: statusLine set in %s" % (label, path))
        if backup:
            print("  backup: %s" % backup)
        if prev and prev.get("command") != command:
            print("  replaced previous command: %s" % prev.get("command"))
    if not CFG_FILE.exists():
        save_config(load_config())
    print()
    cmd_preview([])
    print("Pick a different Pokémon any time with:\n  %s pick" % dest)
    if "--copilot" not in argv and "--copilot-only" not in argv:
        print("\nTo use it in GitHub Copilot CLI too, add this to ~/.copilot/settings.json")
        print("(or rerun with --copilot):\n")
        print(json.dumps({"experimental": True, "statusLine": {"type": "command", "command": command, "padding": 0, "refreshInterval": 1}}, indent=2))
    return 0


def cmd_uninstall(argv):
    for path in (HOME / ".claude" / "settings.json", HOME / ".copilot" / "settings.json"):
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        sl = data.get("statusLine") or {}
        if "pokecontexthp" in str(sl.get("command", "")):
            backup = path.with_name(path.name + ".bak-%d" % int(time.time()))
            shutil.copy2(path, backup)
            del data["statusLine"]
            path.write_text(json.dumps(data, indent=2) + "\n")
            print("✓ Removed statusLine from %s (backup: %s)" % (path, backup))
    return 0


# --------------------------------------------------------------------------
# Interactive picker (POSIX terminals)
# --------------------------------------------------------------------------

class Picker:
    TABS = [("All", 1, 99999)] + REGIONS

    def __init__(self, species, cfg):
        self.species = species
        self.cfg = cfg
        self.query = ""
        self.tab = 0
        self.sel = 0
        self.top = 0
        self.frames = {}      # pid -> (tw, th, frames) | "loading" | "error"
        self.tick = 0
        self.message = ""
        cur = cfg["pokemon"]
        for i, (pid, n) in enumerate(species):
            if n == cur or str(pid) == cur:
                self.sel = i
                break

    def items(self):
        _, lo, hi = self.TABS[self.tab]
        q = self.query.lower().replace(" ", "-")
        out = []
        for pid, n in self.species:
            if not lo <= pid <= hi:
                continue
            if q and q not in n and q != str(pid) and q.lstrip("#0") != str(pid):
                continue
            out.append((pid, n))
        return out

    def preview_rows(self, height):
        return max(4, min(10, (height - 8) // 1))

    def draw(self, width, height):
        items = self.items()
        if items:
            self.sel = max(0, min(self.sel, len(items) - 1))
        list_h = max(3, height - 7)
        if self.sel < self.top:
            self.top = self.sel
        if self.sel >= self.top + list_h:
            self.top = self.sel - list_h + 1
        out = []
        title = fg(YELLOW) + BOLD + " pokeContextHP " + RESET + fg(SOFT) + "choose your Pokémon" + RESET
        out.append(title)
        out.append(" Search: " + BOLD + self.query + RESET + fg(YELLOW) + "▏" + RESET +
                   fg(GREY) + "   %d found" % len(items) + RESET)
        tabs = []
        for i, (label, _, _) in enumerate(self.TABS):
            if i == self.tab:
                tabs.append(bg(YELLOW) + fg((26, 20, 0)) + BOLD + " %s " % label + RESET)
            else:
                tabs.append(fg(SOFT) + " %s " % label + RESET)
        out.append(" " + "".join(tabs))
        out.append("")
        # left: list, right: preview
        list_w = 26
        rows = []
        for k in range(list_h):
            i = self.top + k
            if i < len(items):
                pid, n = items[i]
                star = "★ " if n == self.cfg["pokemon"] else "  "
                label = "%s#%04d %s" % (star, pid, display_name(n))
                label = label[:list_w - 1].ljust(list_w - 1)
                if i == self.sel:
                    rows.append(bg((58, 61, 69)) + fg(WHITE) + BOLD + label + RESET + " ")
                else:
                    rows.append(fg(SOFT) + label + RESET + " ")
            else:
                rows.append(" " * list_w)
        art = []
        info = []
        if items:
            pid, n = items[self.sel]
            got = self.frames.get(pid)
            prows = min(list_h - 4, 10)
            if got is None or got == "loading":
                art = [fg(GREY) + "loading sprite…" + RESET]
            elif got == "error":
                art = [fg(RED) + "couldn't load this sprite" + RESET]
            else:
                tw, th, frames = got
                art = halfblocks(tw, th, frames[self.tick % len(frames)])
            region = next((r for r, lo, hi in REGIONS if lo <= pid <= hi), "")
            info = ["",
                    fg(WHITE) + BOLD + display_name(n) + RESET + fg(GREY) + "  #%04d  %s" % (pid, region) + RESET,
                    fg(GREY) + ("animated" if pid <= ANIMATED_MAX_ID else "static sprite") + RESET]
            _ = prows
        right = art + info
        for k in range(list_h):
            r = right[k] if k < len(right) else ""
            out.append(" " + rows[k] + "  " + r)
        out.append("")
        help_ = "↑↓ move  ←→/Tab region  type to search  Enter choose  Esc quit"
        out.append(fg(GREY) + " " + (self.message or help_) + RESET)
        return out[:height]


def cmd_pick(argv):
    if os.name == "nt":
        print("The picker needs a Unix terminal (macOS, Linux or WSL).")
        print("On Windows use: pokecontexthp.py set pokemon pikachu")
        return 1
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print("Run `pick` in an interactive terminal.")
        return 1
    import select
    import termios
    import threading
    import tty

    cfg = load_config()
    print("Loading the Pokédex…")
    try:
        species = species_list()
    except Exception as e:  # noqa: BLE001
        print("Couldn't download the Pokédex from PokeAPI: %s" % e)
        return 1
    picker = Picker(species, cfg)
    lock = threading.Lock()
    changed = threading.Event()

    def load(pid):
        try:
            if sprite_path(pid, cfg["shiny"]) is None:
                download_sprite(pid, cfg["shiny"])
            result = frames_for(pid, cfg["shiny"], 10)
            result = result if result else "error"
        except Exception:  # noqa: BLE001
            result = "error"
        with lock:
            picker.frames[pid] = result
        changed.set()

    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    out = sys.stdout
    chosen = None
    try:
        tty.setcbreak(fd)
        out.write("\x1b[?1049h\x1b[?25l")
        last_anim = 0.0
        while True:
            size = shutil.get_terminal_size((80, 24))
            items = picker.items()
            if items:
                pid = items[min(picker.sel, len(items) - 1)][0]
                with lock:
                    if pid not in picker.frames:
                        picker.frames[pid] = "loading"
                        threading.Thread(target=load, args=(pid,), daemon=True).start()
            with lock:
                lines = picker.draw(size.columns, size.lines)
            out.write("\x1b[H\x1b[2J" + "\n".join(lines))
            out.flush()
            r, _, _ = select.select([fd], [], [], 0.12)
            now = time.time()
            if not r:
                if now - last_anim > 0.12:
                    picker.tick += 1
                    last_anim = now
                changed.clear()
                continue
            key = os.read(fd, 32).decode("utf-8", "ignore")
            picker.message = ""
            if key in ("\x1b", "\x03", "\x1bq"):
                break
            if key in ("\x1b[A", "\x1bOA"):
                picker.sel = max(0, picker.sel - 1)
            elif key in ("\x1b[B", "\x1bOB"):
                picker.sel += 1
            elif key in ("\x1b[5~",):
                picker.sel = max(0, picker.sel - 10)
            elif key in ("\x1b[6~",):
                picker.sel += 10
            elif key in ("\x1b[C", "\x1bOC", "\t"):
                picker.tab = (picker.tab + 1) % len(picker.TABS)
                picker.sel = picker.top = 0
            elif key in ("\x1b[D", "\x1bOD", "\x1b[Z"):
                picker.tab = (picker.tab - 1) % len(picker.TABS)
                picker.sel = picker.top = 0
            elif key in ("\r", "\n"):
                if items:
                    chosen = items[min(picker.sel, len(items) - 1)]
                    break
            elif key in ("\x7f", "\b"):
                picker.query = picker.query[:-1]
                picker.sel = picker.top = 0
            elif key.isprintable() and not key.startswith("\x1b"):
                picker.query += key
                picker.sel = picker.top = 0
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
        out.write("\x1b[?25h\x1b[?1049l")
        out.flush()
    if chosen:
        cfg["pokemon"] = chosen[1]
        save_config(cfg)
        print("✓ %s is now your status line Pokémon." % display_name(chosen[1]))
        err = ensure_sprite(cfg, quiet=True)
        if err:
            print("  (sprite download failed: %s)" % err)
        print()
        print(status(72, cfg, tick=0, allow_fetch=False, window=200000, size=None))
    return 0


# --------------------------------------------------------------------------

COMMANDS = {
    "fetch": cmd_fetch, "set": cmd_set, "preview": cmd_preview,
    "install": cmd_install, "uninstall": cmd_uninstall, "pick": cmd_pick,
}


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in ("-h", "--help", "help"):
        print(__doc__.strip())
        return 0
    if argv and argv[0] in ("-V", "--version"):
        print("pokeContextHP " + VERSION)
        return 0
    if argv and argv[0] in COMMANDS:
        return COMMANDS[argv[0]](argv[1:])
    try:
        return run_status(argv)
    except Exception as e:  # noqa: BLE001 - a status line must never crash loudly
        sys.stdout.write("pokeContextHP: %s\n" % e)
        return 0


if __name__ == "__main__":
    sys.exit(main())
