# pokeContextHP

Your context window as a Pokémon's HP, right in your terminal's status line.

pokeContextHP is a status line for **Claude Code** and **GitHub Copilot CLI**. After each turn it reads how much of the context window is left and draws your chosen Pokémon as pixel art beside an HP bar. When HP runs low, it tells you to wrap up and start a fresh conversation.

```
 ▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄
 (icon)      PIKACHU
 (icon)      HP ███████████████░░░░░░░░
 (icon)      Lv33            130k/ 200k
 ▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀
 ▸ Warming up.
```

The default look is one slot from the party screen of the DS-era handheld games: a blue panel with PokeAPI's party icon of your Pokémon inside it, hopping once a second, the name, an HP tag and two-tone bar, the level, and the context left in tokens where the games show HP numbers. Underneath, the nudge sits on your terminal's own background. The panel's edge turns orange when HP is low and the whole card turns red when your Pokémon faints.

Two other styles are available: `battle` (a framed HP box with a larger sprite beside it) and `classic` (plain text beside the sprite).

- One Python file, standard library only (Python 3.8+)
- Real sprites and party icons from the [PokeAPI sprite set](https://github.com/PokeAPI/sprites), downloaded once and cached on your machine (never bundled)
- Animated Gen V sprites for #1–649, static sprites for everything after
- A terminal picker with search and Pokédex tabs by region

## Fits your terminal

The card is a bonus, so it only appears when there's room for it to look good. By default it may use up to a quarter of the terminal's height. If the full-size icon doesn't fit, it tries the medium one; if that doesn't fit either, nothing is shown and your terminal space is left alone. Resize the pane and it comes back on the next refresh.

- `set space 35` lets it use more of the height (a percentage).
- `set fallback line` shows a one-line summary instead of nothing when the card doesn't fit (`PIKACHU  HP ███████░░░ 42%  Working hard!`).
- Picking `set icon small` or `set icon tiny` yourself allows those sizes too.

The size comes from the `COLUMNS` and `LINES` that Claude Code passes, or from the terminal itself.

## Levels and evolution

Your Pokémon grows as the conversation does. Every new chat starts at **Lv5**, and the level climbs towards **Lv100** as the context window fills, while HP drains.

It also **evolves** along its real evolution line from PokeAPI. Level-up evolutions happen at their game levels: Charmander becomes Charmeleon at Lv16 and Charizard at Lv36. Evolutions that don't happen by level in the games (stones, trades, friendship) use Lv21 for the second form and Lv51 for the third. When it evolves, the message line announces it for a few seconds: `CHARMANDER evolved into CHARMELEON!`

Running `/compact` restores HP, like a visit to a Pokémon Center, but your Pokémon keeps its level and form for the rest of that session. A new chat starts again from the form you picked. Branching lines such as Eevee follow the first evolution. Turn evolution off with `set evolve off`.

## States

| Context left | State | Message |
| --- | --- | --- |
| 80–100% | Fresh | Ready for battle! |
| 50–79% | Warm | Warming up. |
| 25–49% | Busy | Working hard! |
| 10–24% | Low (edge turns orange, sprite flashes red) | HP is low! Wrap up soon. |
| under 10% | Fainted (card turns red, sprite greys out) | Fainted! Start a new chat. |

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
| `set style party\|battle\|classic` | Party card (default), battle HP box, or plain text |
| `set icon full\|medium\|small\|tiny\|sprite` | Largest party icon size to use: native (default), two-thirds, half, a third, or the full animated Gen V sprite. The card steps down to a smaller size when the largest doesn't fit the terminal; its height never changes between frames. |
| `set size 3\|4\|6\|8` | Sprite height in lines for the battle and classic styles (default 4) |
| `set size 0` | Text only, one line, no sprite |
| `set shiny on` | Use the shiny sprite |
| `set animate off` | Hold the first frame |
| `set evolve off` | Keep the Pokémon you picked; don't evolve it |
| `set space 0-100` | Most of the terminal's height the card may use, in percent (default 25) |
| `set fallback hide\|line` | When the card doesn't fit: show nothing (default) or one line |

Settings live in `~/.config/pokecontexthp/config.json`. Environment variables override them: `POKEMON`, `POKEMON_SIZE`, `POKEMON_STYLE`, `POKEMON_SHINY`, and `POKEMON_SPRITE=off`.

## Using it elsewhere

The status line reads JSON on stdin and looks for `context_window.remaining_percentage`, falling back to `100 - used_percentage`, then to Copilot CLI's own fields (`current_context_used_percentage`, or `current_context_tokens` out of `displayed_context_limit`), and then to the token counts in `context_window.current_usage` divided by `context_window_size`. Early in a session, when there's nothing yet, it shows full HP. To drive it from anything else (tmux, a shell prompt, another tool), pass the number yourself:

```sh
python3 ~/.claude/pokecontexthp.py --remaining 42
```

The last payload is always saved to `~/.cache/pokecontexthp/last-payload.json` (overwritten each run), which is handy when wiring it into a new tool or checking why HP isn't moving.

## How it works

- The CLI runs the script after each turn. The script never blocks on the network: if a sprite isn't cached yet, it prints a one-line status and downloads the sprite in the background for next time.
- PNG and GIF decoding is done in pure Python (zlib for PNG, a small LZW decoder for GIF). Each sprite is cropped, scaled to the chosen height and cached per size.
- Pixels are drawn with `▀` and `▄` half-blocks in 24-bit colour, two pixels per character cell, so your terminal needs truecolor support (most modern ones have it).
- Animation follows the clock, one step a second. `install` sets `"refreshInterval": 1` so Claude Code re-runs the script every second even when you're idle; without it the sprite only moves when the status line updates after a turn. Other CLIs may ignore `refreshInterval`; Copilot CLI's changelog doesn't mention it for custom commands, so there the sprite may only move when Copilot redraws its status line.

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
