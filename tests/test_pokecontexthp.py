"""Tests for pokeContextHP. Run with: python3 -m unittest discover tests"""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import pokecontexthp as p  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures"
EXPECTED = json.loads((FIX / "expected.json").read_text())


def same(a, b):
    if a is None or b is None:
        return a is None and b is None
    return all(abs(x - y) <= 1 for x, y in zip(a, b))


class Decoders(unittest.TestCase):
    def check(self, name):
        exp = EXPECTED[name]
        data = (FIX / name).read_bytes()
        if name.endswith(".png"):
            w, h, frames = p.decode_png(data)
        else:
            w, h, frames, _ = p.decode_gif(data)
        self.assertEqual((w, h), (exp["w"], exp["h"]))
        self.assertEqual(len(frames), len(exp["frames"]))
        for got, want in zip(frames, exp["frames"]):
            bad = [i for i, (a, b) in enumerate(zip(got, want)) if not same(a, b)]
            self.assertEqual(bad[:5], [], "%s differs at pixels %s" % (name, bad[:5]))

    def test_png_rgba(self):
        self.check("blob_rgba.png")

    def test_png_rgb(self):
        self.check("blob_rgb.png")

    def test_png_palette_with_transparency(self):
        self.check("blob_palette.png")

    def test_png_palette_trns_table(self):
        self.check("blob_quant.png")

    def test_png_gray(self):
        self.check("gray.png")

    def test_png_1bit(self):
        self.check("mono.png")

    def test_gif_animated_with_disposal(self):
        self.check("bounce.gif")

    def test_gif_interlaced(self):
        self.check("interlaced.gif")

    def test_rejects_other_formats(self):
        with self.assertRaises(ValueError):
            p.decode_image(b"not an image at all")


class Payload(unittest.TestCase):
    def test_remaining(self):
        self.assertEqual(p.remaining_from({"context_window": {"remaining_percentage": 42}}), 42)

    COPILOT = {"context_window": {
        "total_input_tokens": 523543, "total_output_tokens": 5741, "total_tokens": 529284,
        "context_window_size": None, "used_percentage": None, "remaining_percentage": None,
        "remaining_tokens": None, "last_call_input_tokens": 24477,
        "current_context_tokens": 26450, "displayed_context_limit": 272000,
        "current_context_used_percentage": 10}}

    def test_copilot_cli_payload(self):
        self.assertEqual(p.remaining_from(self.COPILOT), 90)
        self.assertEqual(p.window_size_from(self.COPILOT), 272000)

    def test_copilot_tokens_without_percentage(self):
        cw = dict(self.COPILOT["context_window"], current_context_used_percentage=None)
        self.assertAlmostEqual(p.remaining_from({"context_window": cw}), 100 - 26450 * 100 / 272000)

    def test_tokens_fallback(self):
        cw = {"context_window_size": 200000,
              "current_usage": {"input_tokens": 30000, "cache_read_input_tokens": 20000,
                                "cache_creation_input_tokens": 10000, "output_tokens": 5000}}
        self.assertEqual(p.remaining_from({"context_window": cw}), 70)

    def test_used_fallback(self):
        self.assertEqual(p.remaining_from({"context_window": {"used_percentage": 30}}), 70)

    def test_nulls_mean_full_hp(self):
        cw = {"remaining_percentage": None, "used_percentage": None}
        self.assertEqual(p.remaining_from({"context_window": cw}), 100)

    def test_empty(self):
        self.assertEqual(p.remaining_from({}), 100)
        self.assertEqual(p.remaining_from(None), 100)

    def test_rate_limit_used_is_ignored(self):
        payload = {"rate_limits": {"five_hour": {"used_percentage": 90}}}
        self.assertEqual(p.remaining_from(payload), 100)

    def test_remaining_elsewhere_is_found(self):
        self.assertEqual(p.remaining_from({"session": {"context": {"remaining_percentage": 12}}}), 12)

    def test_clamped(self):
        self.assertEqual(p.remaining_from({"context_window": {"remaining_percentage": 140}}), 100)
        self.assertEqual(p.remaining_from({"context_window": {"used_percentage": 120}}), 0)


class Tiers(unittest.TestCase):
    def test_boundaries(self):
        cases = {100: "fresh", 80: "fresh", 79.9: "warm", 50: "warm", 49: "busy",
                 25: "busy", 24: "low", 10: "low", 9.9: "fainted", 0: "fainted"}
        for pct, label in cases.items():
            self.assertEqual(p.tier_for(pct)[1], label, pct)

    def test_hp_colours(self):
        self.assertEqual(p.hp_colour(60), p.GREEN)
        self.assertEqual(p.hp_colour(30), p.YELLOW)
        self.assertEqual(p.hp_colour(10), p.RED)


class Rendering(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cache = Path(self.tmp.name)
        sprites = self.cache / "sprites"
        sprites.mkdir()
        (sprites / "25.gif").write_bytes((FIX / "bounce.gif").read_bytes())
        (self.cache / "species.json").write_text(json.dumps([[25, "pikachu"], [133, "eevee"]]))
        self.patches = [mock.patch.object(p, "CACHE_DIR", self.cache),
                        mock.patch.object(p, "spawn_fetch", lambda *a, **k: None),
                        mock.patch.object(p, "CFG_FILE", self.cache / "config.json"),
                        mock.patch.object(p, "term_size", lambda: None)]
        for pt in self.patches:
            pt.start()

    def tearDown(self):
        for pt in self.patches:
            pt.stop()
        self.tmp.cleanup()

    def cfg(self, **kw):
        c = dict(p.DEFAULTS, style="battle")
        c.update(kw)
        return c

    def test_party_card_shape(self):
        for pct in (100, 65, 35, 15, 3):
            for window in (None, 200000):
                out = p.status(pct, self.cfg(style="party"), tick=0, allow_fetch=False, window=window)
                lines = out.splitlines()
                self.assertGreaterEqual(len(lines), 6)
                self.assertEqual(len({p.visible_len(l) for l in lines}), 1, pct)

    def test_party_card_text(self):
        out = p.ANSI_RE.sub("", p.status(65, self.cfg(style="party"), tick=0, allow_fetch=False, window=200000))
        self.assertIn("PIKACHU", out)
        self.assertIn("Lv38", out)
        self.assertIn("130k/ 200k", out)
        self.assertIn("Warming up.", out)

    def test_party_prefers_icon(self):
        (self.cache / "sprites" / "25-icon.png").write_bytes((FIX / "blob_rgba.png").read_bytes())
        p.status(50, self.cfg(style="party"), tick=0, allow_fetch=False)
        self.assertTrue((self.cache / "frames" / "v2-25-icon-1.json").exists())

    def test_full_icon_is_pixel_exact(self):
        data = (FIX / "icon_40x30.png").read_bytes()
        w, h, frames = p.decode_png(data)
        box = p.bbox(w, h, frames)
        tw, th, small = p.shrink(w, h, frames, factor=1)
        self.assertEqual((tw, th), (box[2], box[3]))
        crop = [frames[0][(box[1] + y) * w + box[0] + x] for y in range(th) for x in range(tw)]
        self.assertEqual([tuple(int(c) for c in px) if px else None for px in crop], small[0])

    def test_small_icon_keeps_outline(self):
        data = (FIX / "icon_40x30.png").read_bytes()
        w, h, frames = p.decode_png(data)
        tw, th, small = p.shrink(w, h, frames, factor=2)
        outline = (16, 32, 31)
        px = small[0]
        self.assertEqual(px[0], outline)                       # top-left corner
        self.assertEqual(px[(th - 1) * tw + tw - 1], outline)  # bottom-right corner

    def test_height_never_changes_between_frames(self):
        (self.cache / "sprites" / "25-icon.png").write_bytes((FIX / "icon_40x30.png").read_bytes())
        for icon in ("small", "tiny", "medium", "full", "sprite"):
            heights = {len(p.status(pct, self.cfg(style="party", icon=icon), tick=t, allow_fetch=False).splitlines())
                       for t in range(6) for pct in (90, 15, 3)}
            self.assertEqual(len(heights), 1, (icon, heights))

    def test_sprite_stays_inside_the_panel(self):
        (self.cache / "sprites" / "25-icon.png").write_bytes((FIX / "icon_40x30.png").read_bytes())
        for t in (0, 1):
            out = p.status(50, self.cfg(style="party"), tick=t, allow_fetch=False)
            first = out.splitlines()[0]
            # the top line is the panel's edge colour all the way across
            self.assertNotIn("16;32;31", first)

    def test_icon_sizes_order(self):
        (self.cache / "sprites" / "25-icon.png").write_bytes((FIX / "icon_40x30.png").read_bytes())
        h = {i: len(p.status(50, self.cfg(style="party", icon=i), tick=0, allow_fetch=False).splitlines())
             for i in ("tiny", "small", "medium", "full")}
        self.assertLessEqual(h["tiny"], h["small"])
        self.assertLessEqual(h["small"], h["medium"])
        self.assertLess(h["medium"], h["full"])

    def test_medium_keeps_more_detail_than_small(self):
        data = (FIX / "icon_40x30.png").read_bytes()
        w, h, frames = p.decode_png(data)
        _, mh, _ = p.shrink(w, h, frames, factor=1.5)
        _, sh, _ = p.shrink(w, h, frames, factor=2)
        self.assertEqual((mh, sh), (14, 10))

    def test_sprite_mode_uses_native_animated_frames(self):
        out0 = p.status(50, self.cfg(style="party", icon="sprite"), tick=0, allow_fetch=False)
        out1 = p.status(50, self.cfg(style="party", icon="sprite"), tick=1, allow_fetch=False)
        self.assertNotEqual(out0, out1)  # bounce.gif frames differ
        self.assertTrue((self.cache / "frames" / "v2-25-native-4.json").exists())  # rows unused when native
        w, h, frames, _ = p.decode_gif((FIX / "bounce.gif").read_bytes())
        box = p.bbox(w, h, frames)
        d = json.loads((self.cache / "frames" / "v2-25-native-4.json").read_text())
        self.assertEqual((d["w"], d["h"]), (box[2], box[3]))  # not scaled

    def test_responsive_big_terminal_shows_card(self):
        (self.cache / "sprites" / "25-icon.png").write_bytes((FIX / "icon_40x30.png").read_bytes())
        out = p.status(50, self.cfg(style="party"), tick=0, allow_fetch=False, size=(120, 60))
        self.assertGreater(len(out.splitlines()), 3)

    def test_responsive_steps_down_to_medium_only(self):
        (self.cache / "sprites" / "25-icon.png").write_bytes((FIX / "icon_40x30.png").read_bytes())
        cfg = self.cfg(style="party", icon="full")
        full = p.status(50, cfg, tick=0, allow_fetch=False, size=None)
        medium = p.status(50, dict(cfg, icon="medium"), tick=0, allow_fetch=False, size=None)
        rows = len(medium.splitlines())
        fitted = p.status(50, cfg, tick=0, allow_fetch=False, size=(120, rows * 4))
        self.assertEqual(fitted, medium)
        self.assertLess(rows, len(full.splitlines()))
        # one row short of medium: small is not used, the card is hidden
        self.assertEqual(p.status(50, cfg, tick=0, allow_fetch=False, size=(120, rows * 4 - 4)), "")

    def test_short_terminal_hides_by_default(self):
        self.assertEqual(p.status(50, self.cfg(style="party"), tick=0, allow_fetch=False, size=(120, 20)), "")

    def test_fallback_line(self):
        out = p.status(50, self.cfg(style="party", fallback="line"), tick=0, allow_fetch=False, size=(120, 20))
        self.assertEqual(len(out.splitlines()), 1)
        self.assertIn("PIKACHU", p.ANSI_RE.sub("", out))
        narrow = p.status(50, self.cfg(style="party", fallback="line"), tick=0, allow_fetch=False, size=(30, 80))
        self.assertLessEqual(p.visible_len(narrow.splitlines()[0]), 29)

    def test_picking_small_still_allows_small(self):
        (self.cache / "sprites" / "25-icon.png").write_bytes((FIX / "icon_40x30.png").read_bytes())
        small = p.status(50, self.cfg(style="party", icon="small"), tick=0, allow_fetch=False, size=None)
        rows = len(small.splitlines())
        out = p.status(50, self.cfg(style="party", icon="small"), tick=0, allow_fetch=False, size=(120, rows * 4))
        self.assertEqual(out, small)

    def test_space_zero_hides(self):
        self.assertEqual(p.status(50, self.cfg(style="party", space=0), tick=0, allow_fetch=False, size=(200, 100)), "")

    def test_hidden_card_prints_nothing(self):
        buf = io.StringIO()
        stdin = io.StringIO(json.dumps({"context_window": {"remaining_percentage": 50}}))
        with mock.patch.object(p, "term_size", lambda: (120, 10)), \
                mock.patch.object(sys, "stdin", stdin), redirect_stdout(buf):
            p.main([])
        self.assertEqual(buf.getvalue(), "")

    def test_size_detected_from_env(self):
        with mock.patch.dict(os.environ, {"COLUMNS": "100", "LINES": "40"}):
            self.assertEqual(p.real_term_size(), (100, 40))

    def test_message_has_no_box(self):
        out = p.status(50, self.cfg(style="party"), tick=0, allow_fetch=False)
        self.assertNotIn("\x1b[48;2;244;244;238m", out.splitlines()[-1])
        self.assertIn("▸ Warming up.", p.ANSI_RE.sub("", out))

    def test_icon_scaling_stays_crisp(self):
        data = (FIX / "icon_40x30.png").read_bytes()
        w, h, frames = p.decode_png(data)
        palette = {tuple(int(c) for c in px) for px in frames[0] if px}
        tw, th, small = p.shrink(w, h, frames, max_px=11)
        self.assertLessEqual(th, 11)
        self.assertEqual(th, 10)  # 20 px tall icon halves exactly
        used = {px for px in small[0] if px}
        self.assertTrue(used <= palette, used - palette)

    def test_party_icon_bobs(self):
        a = p.status(65, self.cfg(style="party"), tick=0, allow_fetch=False)
        b = p.status(65, self.cfg(style="party"), tick=1, allow_fetch=False)
        self.assertNotEqual(a, b)
        c = p.status(65, self.cfg(style="party", animate=False), tick=1, allow_fetch=False)
        self.assertEqual(a, c)

    def test_party_without_sprite(self):
        out = p.status(40, self.cfg(style="party", pokemon="eevee"), tick=0, allow_fetch=False)
        self.assertEqual(len(out.splitlines()), 6)
        self.assertIn("EEVEE", p.ANSI_RE.sub("", out))

    def test_sprite_lines_match_size(self):
        for rows in (3, 4, 6, 8):
            out = p.status(65, self.cfg(size=rows), tick=0, allow_fetch=False)
            self.assertEqual(len(out.splitlines()), rows)

    def test_text_is_on_the_lines(self):
        out = p.ANSI_RE.sub("", p.status(65, self.cfg(size=4), tick=0, allow_fetch=False))
        self.assertIn("PIKACHU", out)
        self.assertIn("65%", out)
        self.assertIn("Warming up", out)
        out = p.ANSI_RE.sub("", p.status(65, self.cfg(size=4, style="classic"), tick=0, allow_fetch=False))
        self.assertIn("Warming up", out)

    def test_width_fits_a_normal_terminal(self):
        out = p.status(5, self.cfg(size=6), tick=0, allow_fetch=False)
        self.assertLessEqual(max(p.visible_len(l) for l in out.splitlines()), 80)

    def test_fainted_message(self):
        out = p.ANSI_RE.sub("", p.status(3, self.cfg(), tick=0, allow_fetch=False))
        self.assertIn("Fainted! Start a new chat.", out)
        out = p.ANSI_RE.sub("", p.status(3, self.cfg(style="classic"), tick=0, allow_fetch=False))
        self.assertIn("FNT", out)
        self.assertIn("Start a new conversation", out)

    def test_battle_box_lines_line_up(self):
        for pct in (100, 65, 35, 15, 3, 0):
            for window in (None, 200000, 1000000):
                for compact in (False, True):
                    box = p.battle_block("pikachu", pct, window, compact)
                    widths = {p.visible_len(l) for l in box}
                    self.assertEqual(widths, {p.BOX_W + 2}, (pct, window, compact))

    def test_battle_box_long_name(self):
        box = p.battle_block("crabominable-extra-long", 50)
        self.assertEqual({p.visible_len(l) for l in box}, {p.BOX_W + 2})

    def test_battle_box_shows_tokens(self):
        out = p.ANSI_RE.sub("", "\n".join(p.battle_block("pikachu", 65, 200000)))
        self.assertIn("130k / 200k", out)
        self.assertIn("Lv33", out)

    def test_cli_uses_window_size(self):
        buf = io.StringIO()
        stdin = io.StringIO(json.dumps({"context_window": {"remaining_percentage": 50, "context_window_size": 200000}}))
        with mock.patch.object(sys, "stdin", stdin), redirect_stdout(buf):
            p.main([])
        self.assertIn("100k/ 200k", p.ANSI_RE.sub("", buf.getvalue()))

    def test_low_flashes_between_frames(self):
        a = p.status(15, self.cfg(), tick=0, allow_fetch=False)
        b = p.status(15, self.cfg(), tick=1, allow_fetch=False)
        self.assertNotEqual(a, b)

    def test_text_only_mode(self):
        out = p.status(40, self.cfg(size=0), tick=0, allow_fetch=False)
        self.assertEqual(len(out.splitlines()), 1)

    def test_missing_sprite_falls_back_to_text(self):
        out = p.status(40, self.cfg(pokemon="eevee"), tick=0, allow_fetch=False)
        self.assertEqual(len(out.splitlines()), 4)
        self.assertIn("EEVEE", p.ANSI_RE.sub("", out))
        out = p.status(40, self.cfg(pokemon="eevee", style="classic"), tick=0, allow_fetch=False)
        self.assertEqual(len(out.splitlines()), 1)

    def test_frames_are_cached(self):
        p.frames_for(25, False, 4)
        self.assertTrue((self.cache / "frames" / "v2-25-4.json").exists())

    def test_cli_with_remaining_flag(self):
        buf = io.StringIO()
        with mock.patch.dict(os.environ, {"POKEMON": "pikachu"}), redirect_stdout(buf):
            p.main(["--remaining", "12"])
        self.assertIn("12/ 100", p.ANSI_RE.sub("", buf.getvalue()))

    def test_cli_reads_stdin(self):
        buf = io.StringIO()
        stdin = io.StringIO(json.dumps({"context_window": {"used_percentage": 70}}))
        with mock.patch.object(sys, "stdin", stdin), redirect_stdout(buf):
            p.main([])
        self.assertIn("30/ 100", p.ANSI_RE.sub("", buf.getvalue()))

    def test_bad_json_never_crashes(self):
        buf = io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO("{oops")), redirect_stdout(buf):
            self.assertEqual(p.main([]), 0)
        self.assertIn("100/ 100", p.ANSI_RE.sub("", buf.getvalue()))


def node(sid, name, evolves=(), min_level=None):
    url = "https://pokeapi.co/api/v2/pokemon-species/%d/" % sid
    details = [{"min_level": min_level, "trigger": {"name": "level-up" if min_level else "use-item"}}]
    return {"species": {"name": name, "url": url}, "evolution_details": details,
            "evolves_to": list(evolves)}


CHARMANDER = node(4, "charmander", [node(5, "charmeleon", [node(6, "charizard", min_level=36)], min_level=16)])
PICHU = node(172, "pichu", [node(25, "pikachu", [node(26, "raichu")])])
EEVEE = node(133, "eevee", [node(134, "vaporeon"), node(135, "jolteon")])


class Evolution(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cache = Path(self.tmp.name)
        (self.cache / "species.json").write_text(json.dumps(
            [[4, "charmander"], [5, "charmeleon"], [6, "charizard"], [25, "pikachu"], [26, "raichu"]]))
        chains = self.cache / "chains"
        chains.mkdir()
        (chains / "4.json").write_text(json.dumps(p.parse_chain(CHARMANDER, 4)))
        (chains / "25.json").write_text(json.dumps(p.parse_chain(PICHU, 25)))
        self.patches = [mock.patch.object(p, "CACHE_DIR", self.cache),
                        mock.patch.object(p, "spawn_fetch", lambda *a, **k: None),
                        mock.patch.object(p, "term_size", lambda: None)]
        for pt in self.patches:
            pt.start()

    def tearDown(self):
        for pt in self.patches:
            pt.stop()
        self.tmp.cleanup()

    def cfg(self, name):
        return dict(p.DEFAULTS, pokemon=name)

    def test_parse_level_chain(self):
        self.assertEqual(p.parse_chain(CHARMANDER, 4),
                         [[4, "charmander", None, 0], [5, "charmeleon", 16, 1], [6, "charizard", 36, 2]])
        self.assertEqual(p.parse_chain(CHARMANDER, 5),
                         [[5, "charmeleon", None, 1], [6, "charizard", 36, 2]])

    def test_non_level_evolutions_use_fallbacks(self):
        stages = p.parse_chain(PICHU, 25)
        self.assertEqual([s[1] for s in stages], ["pikachu", "raichu"])
        self.assertEqual(p.evolve_levels(stages), [51])  # third form of its line
        self.assertEqual(p.evolve_levels(p.parse_chain(PICHU, 172)), [21, 51])

    def test_branching_follows_first(self):
        self.assertEqual([s[1] for s in p.parse_chain(EEVEE, 133)], ["eevee", "vaporeon"])

    def test_levels(self):
        self.assertEqual(p.level_for(100), 5)
        self.assertEqual(p.level_for(0), 100)
        self.assertLess(p.level_for(80), p.level_for(40))

    def test_evolves_with_context_used(self):
        names = {pct: p.progress(self.cfg("charmander"), pct)["name"] for pct in (100, 85, 60, 30)}
        self.assertEqual(names, {100: "charmander", 85: "charmeleon", 60: "charizard", 30: "charizard"})

    def test_evolve_off(self):
        cfg = dict(self.cfg("charmander"), evolve=False)
        self.assertEqual(p.progress(cfg, 10)["name"], "charmander")

    def test_compact_keeps_level_and_form(self):
        p.progress(self.cfg("charmander"), 40, session="s1", now=1000)
        after = p.progress(self.cfg("charmander"), 95, session="s1", now=2000)
        self.assertEqual(after["name"], "charizard")
        self.assertGreaterEqual(after["level"], p.level_for(40))
        fresh = p.progress(self.cfg("charmander"), 95, session="s2", now=2000)
        self.assertEqual(fresh["name"], "charmander")

    def test_evolution_message_then_back_to_normal(self):
        p.progress(self.cfg("charmander"), 95, session="s", now=1000)
        got = p.progress(self.cfg("charmander"), 80, session="s", now=1001)
        self.assertEqual(got["msg"], "CHARMANDER evolved into CHARMELEON!")
        later = p.progress(self.cfg("charmander"), 80, session="s", now=1001 + p.EVOLVE_MESSAGE_SECONDS + 1)
        self.assertIsNone(later["msg"])

    def test_status_shows_evolved_form_and_message(self):
        cfg = dict(self.cfg("charmander"), style="battle")
        p.status(95, cfg, tick=0, allow_fetch=False, session="x")
        out = p.ANSI_RE.sub("", p.status(60, cfg, tick=0, allow_fetch=False, session="x"))
        self.assertIn("CHARIZARD", out)
        self.assertIn("evolved into charizard", out.lower())
        self.assertIn("Lv43", out)

    def test_changing_pokemon_resets_session(self):
        p.progress(self.cfg("charmander"), 20, session="s", now=1)
        got = p.progress(self.cfg("pikachu"), 95, session="s", now=2)
        self.assertEqual(got["name"], "pikachu")
        self.assertEqual(got["level"], p.level_for(95))


class Settings(unittest.TestCase):
    def test_merge_keeps_other_keys_and_backs_up(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "settings.json"
            path.write_text(json.dumps({"model": "opus", "statusLine": {"type": "command", "command": "old"}}))
            prev, backup = p.merge_status_line(path, "new-cmd")
            data = json.loads(path.read_text())
            self.assertEqual(data["model"], "opus")
            self.assertEqual(data["statusLine"]["command"], "new-cmd")
            self.assertEqual(data["statusLine"]["refreshInterval"], 1)
            self.assertEqual(prev["command"], "old")
            self.assertTrue(backup.exists())

    def test_merge_creates_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "sub" / "settings.json"
            p.merge_status_line(path, "cmd", {"experimental": True})
            data = json.loads(path.read_text())
            self.assertTrue(data["experimental"])

    def test_merge_refuses_invalid_json(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "settings.json"
            path.write_text("{not json")
            with self.assertRaises(SystemExit):
                p.merge_status_line(path, "cmd")
            self.assertEqual(path.read_text(), "{not json")

    def test_config_env_overrides(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(p, "CFG_FILE", Path(d) / "config.json"), \
                mock.patch.dict(os.environ, {"POKEMON": "Mr Mime", "POKEMON_SIZE": "6", "POKEMON_SHINY": "on"}):
            cfg = p.load_config()
        self.assertEqual(cfg["pokemon"], "mr-mime")
        self.assertEqual(cfg["size"], 6)
        self.assertTrue(cfg["shiny"])


class Picker(unittest.TestCase):
    def setUp(self):
        species = [(1, "bulbasaur"), (4, "charmander"), (25, "pikachu"), (152, "chikorita"), (906, "sprigatito")]
        self.pk = p.Picker(species, dict(p.DEFAULTS))

    def test_starts_on_current_pokemon(self):
        self.assertEqual(self.pk.items()[self.pk.sel][1], "pikachu")

    def test_search(self):
        self.pk.query = "char"
        self.assertEqual([n for _, n in self.pk.items()], ["charmander"])
        self.pk.query = "#152"
        self.assertEqual([n for _, n in self.pk.items()], ["chikorita"])

    def test_region_tabs(self):
        self.pk.tab = 2  # Johto
        self.assertEqual([n for _, n in self.pk.items()], ["chikorita"])
        self.pk.tab = len(p.REGIONS)  # Paldea
        self.assertEqual([n for _, n in self.pk.items()], ["sprigatito"])

    def test_draw_fits_screen(self):
        lines = self.pk.draw(80, 24)
        self.assertLessEqual(len(lines), 24)


if __name__ == "__main__":
    unittest.main()
