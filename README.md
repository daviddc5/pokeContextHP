# pokeContextHP

Your context window as a Pokémon's HP, right in your terminal's status line.

pokeContextHP is a status line for **Claude Code** and **GitHub Copilot CLI**. After each turn it reads how much of the context window is left and draws your chosen Pokémon as pixel art beside an HP bar. When HP runs low, it tells you to wrap up and start a fresh conversation.

```
 (sprite)  ╭─ PIKACHU ─────────────────── Lv33 ─╮
 (sprite)  │  HP  ██████████████████░░░░░░░░░   │
 (sprite)  │                       130k / 200k │
 (sprite)  ╰─ Warming up. ─────────────────────╯
```

The default look is modelled on the HP boxes from the DS-era handheld games: a framed panel with the name and level along the top, an amber HP tag, a two-tone bar, the context left in tokens where the games show HP numbers, and the nudge written like battle text.

- One Python file, standard library only (Python 3.8+)
- Real sprites from the [PokeAPI sprite set](https://github.com/PokeAPI/sprites), downloaded once and cached on your machine (never bundled)
- Animated Gen V sprites for #1–649, static sprites for everything after
- A terminal picker with search and Pokédex tabs by region

## States

| Context left | State | Message |
| --- | --- | --- |
| 80–100% | Fresh | Ready for battle! |
| 50–79% | Warm | Warming up. |
| 25–49% | Busy | Working hard! |
| 10–24% | Low (sprite flashes red) | HP is low! Wrap up soon. |
| under 10% | Fainted (sprite and HP tag grey out) | Fainted! Start a new chat. |

The HP bar follows the games: green above half, yellow below half, red under a fifth.

## Install

```sh
git clone https://github.com/daviddc5/pokeContextHP.git
cd pokeContextHP
python3 pokecontexthp.py install            # Claude Code
python3 pokecontexthp.py install --copilot  # Claude Code and Copilot CLI
```

`install` copies the script to `~/.claude/pokecontexthp.py`, adds a `statusLine` entry to `~/.claude/settings.json` (keeping your other settings and saving a timestamped backup), downloads your Pokémon's sprite and previews all five states.

Restart Claude Code to see it.

### Copilot CLI

Copilot CLI's custom status line is experimental. `install --copilot` writes this to `~/.copilot/settings.json`, or you can add it yourself:

```json
{
  "experimental": true,
  "statusLine": {
    "type": "command",
    "command": "python3 ~/.claude/pokecontexthp.py",
    "padding": 0
  }
}
```

## Choose your Pokémon

```sh
python3 ~/.claude/pokecontexthp.py pick
```

Type to search by name or number, use ←/→ or Tab to switch between All, Kanto, Johto, Hoenn, Sinnoh, Unova, Kalos, Alola, Galar and Paldea, and press Enter to choose. The highlighted Pokémon's sprite animates in a preview.

The picker needs a Unix terminal (macOS, Linux or WSL). Anywhere else, set it directly:

```sh
python3 ~/.claude/pokecontexthp.py set pokemon gengar
```

## Settings

| Command | What it does |
| --- | --- |
| `set pokemon NAME` | Any Pokémon by name or Pokédex number |
| `set size 3\|4\|6\|8` | Sprite height in terminal lines (default 4) |
| `set size 0` | Text only, one line, no sprite |
| `set style classic` | Plain layout without the battle box (`battle` is the default) |
| `set shiny on` | Use the shiny sprite |
| `set animate off` | Hold the first frame |

Settings live in `~/.config/pokecontexthp/config.json`. Environment variables override them: `POKEMON`, `POKEMON_SIZE`, `POKEMON_STYLE`, `POKEMON_SHINY`, and `POKEMON_SPRITE=off`.

## Using it elsewhere

The status line reads JSON on stdin and looks for `context_window.remaining_percentage`, falling back to `100 - used_percentage`. Early in a session, when both are null, it shows full HP. To drive it from anything else (tmux, a shell prompt, another tool), pass the number yourself:

```sh
python3 ~/.claude/pokecontexthp.py --remaining 42
```

Set `POKECONTEXTHP_DEBUG=1` to save the last payload to `~/.cache/pokecontexthp/last-payload.json`, which is handy when wiring it into a new tool.

## How it works

- The CLI runs the script after each turn. The script never blocks on the network: if a sprite isn't cached yet, it prints a one-line status and downloads the sprite in the background for next time.
- PNG and GIF decoding is done in pure Python (zlib for PNG, a small LZW decoder for GIF). Each sprite is cropped, scaled to the chosen height and cached per size.
- Pixels are drawn with `▀` and `▄` half-blocks in 24-bit colour, two pixels per character cell, so your terminal needs truecolor support (most modern ones have it).
- The sprite advances one frame per refresh. Terminals only redraw the status line when something changes, so expect a gentle shuffle rather than smooth animation.

## Uninstall

```sh
python3 ~/.claude/pokecontexthp.py uninstall
```

This removes the `statusLine` entry it added (with a backup). Delete `~/.claude/pokecontexthp.py`, `~/.config/pokecontexthp` and `~/.cache/pokecontexthp` to remove everything.

## Development

```sh
python3 -m unittest discover tests
```

The test fixtures are original shapes, not Pokémon sprites.

## Roadmap

- Web picker: a local page with a sprite grid by region that writes your choice to the config
- Optional threshold tweaks for Claude Code's auto-compact buffer
- VS Code / Copilot Chat: investigate whether context usage is available to extensions

## Licence and disclaimer

Code is MIT licensed. pokeContextHP is an unofficial, non-commercial fan project and isn't affiliated with or endorsed by Nintendo, Game Freak, The Pokémon Company or Anthropic. Pokémon names and sprites are trademarks and property of their respective owners; sprites are fetched from PokeAPI at runtime and cached only on your own device.
