# pokeContextHP

**Your context window as a Pokémon's HP, right in your terminal.**

pokeContextHP is a status line for **Claude Code** and **GitHub Copilot CLI**. It shows how much of the conversation's context window is left as your Pokémon's HP. As the chat grows, HP drains, your Pokémon levels up and evolves, and when it's about to faint it tells you it's time to start a fresh conversation.

<p>
  <img src="docs/copilot-charmander.png" alt="A Charmander party card under the Copilot CLI input box: full HP, Lv5, Ready for battle!" width="420">
  &nbsp;
  <img src="docs/copilot-dratini.png" alt="A Dratini party card: Lv14, 904k of 922k tokens left" width="360">
</p>

<sub>Real screenshots from GitHub Copilot CLI in a VS Code terminal.</sub>

## Why

Long conversations with coding agents get slower, more expensive and less focused as the context window fills, and the moment to start a new chat is easy to miss. pokeContextHP puts that number where you're already looking and makes it hard to ignore: nobody wants to let their Pokémon faint.

- One Python file, standard library only (Python 3.8+), nothing to install from pip or npm
- Real sprites and party icons from the [PokeAPI sprite set](https://github.com/PokeAPI/sprites), downloaded once and cached on your machine, never bundled
- Pick any Pokémon by name or number, with search and Pokédex tabs by region
- Fits your terminal: the card only appears when there's room for it

## How it looks

The card is one slot from the party screen of the DS-era handheld games: your Pokémon's party icon hopping inside a blue panel, its name, an HP tag and two-tone bar, its level, and the context left in tokens where the games show HP numbers. The nudge sits underneath, on your terminal's own background.

<img src="docs/states.png" alt="The party card at 95%, 65%, 35%, 15% and 5% context left" width="460">

<sub>Renders from `preview`, with a stand-in icon in place of your Pokémon.</sub>

| Context left | State | Message |
| --- | --- | --- |
| 80–100% | Fresh | Ready for battle! |
| 50–79% | Warm | Warming up. |
| 25–49% | Busy | Working hard! |
| 10–24% | Low: the edge turns orange and the icon flashes | HP is low! Wrap up soon. |
| under 10% | Fainted: the card turns red and the icon greys out | Fainted! Start a new chat. |

The HP bar follows the games: green above half, yellow below half, red under a fifth.

### Levels and evolution

Your Pokémon grows as the conversation does. Every new chat starts at **Lv5**, and the level climbs towards **Lv100** as the context window fills.

It also **evolves** along its real evolution line from PokeAPI. Level-up evolutions happen at their game levels: Charmander becomes Charmeleon at Lv16 and Charizard at Lv36. Evolutions that don't happen by level in the games (stones, trades, friendship) use Lv21 for the second form and Lv51 for the third, so Pikachu becomes Raichu at Lv51. When it evolves, the message line announces it for a few seconds:

```
▸ CHARMANDER evolved into CHARMELEON!
```

Running `/compact` restores HP, like a visit to a Pokémon Center, but your Pokémon keeps its level and form for the rest of that session. A new chat starts again from the form you picked. Branching lines such as Eevee follow the first listed evolution. Turn evolution off with `set evolve off`.

### Other styles

<img src="docs/styles.png" alt="The party, battle and classic styles, and the one-line fallback" width="480">

`set style battle` gives a framed HP box beside a sprite, and `set style classic` plain text beside it. When the card doesn't fit, `set fallback line` shows the single line at the bottom instead of nothing.

## Install

You need Python 3.8 or newer and a terminal with 24-bit colour (Windows Terminal, the VS Code terminal, iTerm2, most Linux terminals).

```sh
git clone https://github.com/daviddc5/pokeContextHP.git
cd pokeContextHP
python3 pokecontexthp.py preview            # look first; changes no settings
python3 pokecontexthp.py install            # Claude Code
python3 pokecontexthp.py install --copilot  # Claude Code and Copilot CLI
```

`install`:

- copies the script to `~/.claude/pokecontexthp.py`
- adds a `statusLine` entry to `~/.claude/settings.json` (and `~/.copilot/settings.json` with `--copilot`), keeping your other settings and saving a timestamped backup first
- downloads your Pokémon's icon, sprite and every form in its evolution line, then previews all five states

Restart Claude Code or Copilot CLI to see it. The default Pokémon is Pikachu.

### Copilot CLI

Copilot CLI's custom status line is experimental, so `install --copilot` also turns on `"experimental": true`. You can add the entry yourself instead:

```json
{
  "experimental": true,
  "statusLine": {
    "type": "command",
    "command": "python3 ~/.claude/pokecontexthp.py",
    "padding": 0,
    "refreshInterval": 1
  }
}
```

Copilot CLI's changelog doesn't mention `refreshInterval` for custom status lines, so in Copilot the icon may only move while Copilot is working, not while it's idle.

## Choose your Pokémon

```sh
python3 ~/.claude/pokecontexthp.py pick
```

Type to search by name or number, use ←/→ or Tab to switch between All, Kanto, Johto, Hoenn, Sinnoh, Unova, Kalos, Alola, Galar and Paldea, and press Enter to choose. The highlighted Pokémon animates in a preview.

The picker needs a Unix terminal (macOS, Linux or WSL). Anywhere else, set it directly:

```sh
python3 ~/.claude/pokecontexthp.py set pokemon charmander
```

## Fits your terminal

The card is a bonus, so it only appears when there's room for it to look good. By default it may use up to a quarter of the terminal's height. If the full-size icon doesn't fit, it tries a medium one; if that doesn't fit either, nothing is shown and your terminal space is left alone. Make the pane bigger and it comes back on the next refresh. Its height never changes from one frame to the next, so the input box above it doesn't jump.

- `set space 35` lets it use more of the height (a percentage).
- `set fallback line` shows the one-line summary instead of nothing.
- `set icon small` or `set icon tiny` allows smaller, blockier icons.

The terminal size comes from the `COLUMNS` and `LINES` that Claude Code passes, or from the terminal itself.

## Settings

All of these are `python3 ~/.claude/pokecontexthp.py set …`:

| Command | What it does |
| --- | --- |
| `set pokemon NAME` | Any Pokémon by name or Pokédex number |
| `set style party\|battle\|classic` | Party card (default), battle HP box, or plain text |
| `set icon full\|medium\|small\|tiny\|sprite` | Largest party icon size: native (default), two-thirds, half, a third, or the full animated Gen V sprite at native size |
| `set space 0-100` | Most of the terminal's height the card may use, in percent (default 25) |
| `set fallback hide\|line` | When the card doesn't fit: show nothing (default) or one line |
| `set evolve off` | Keep the Pokémon you picked; don't evolve it |
| `set shiny on` | Use the shiny sprite (battle and classic styles, and `icon sprite`) |
| `set animate off` | Hold still |
| `set size 3\|4\|6\|8` | Sprite height in lines for the battle and classic styles (default 4) |
| `set size 0` | Always one line, no sprite |

Settings live in `~/.config/pokecontexthp/config.json`. Environment variables override them: `POKEMON`, `POKEMON_STYLE`, `POKEMON_ICON`, `POKEMON_SPACE`, `POKEMON_FALLBACK`, `POKEMON_SIZE`, `POKEMON_SHINY` and `POKEMON_SPRITE=off`.

## Troubleshooting

**HP stays at 100.** The CLI isn't sending context numbers the script recognises. The latest payload is always saved to `~/.cache/pokecontexthp/last-payload.json`; open it, or attach it to an issue. The script reads, in order: `context_window.remaining_percentage`; `100 - used_percentage`; Copilot CLI's `current_context_used_percentage`, or `current_context_tokens` out of `displayed_context_limit`; then `context_window.current_usage` token counts out of `context_window_size`.

**Nothing appears.** The terminal is probably too small for the card at a quarter of its height. Make the pane taller, or use `set space 40` or `set fallback line`.

**Blocks have gaps or the colours look wrong.** Your terminal or font lacks 24-bit colour or the `▀` and `▄` block characters. Windows Terminal and the VS Code terminal both work.

## Using it elsewhere

Anything that can run a command and show its output can use it (tmux, a shell prompt, another tool). Pipe it JSON like the CLIs do, or pass the number yourself:

```sh
python3 ~/.claude/pokecontexthp.py --remaining 42
```

## How it works

- The CLI runs the script after each turn (and every second, where `refreshInterval` is supported). The script never waits on the network: if a sprite isn't cached yet, it shows the card without one and downloads it in the background for next time.
- PNG and GIF decoding is done in pure Python (zlib for PNG, a small LZW decoder for GIF). Each icon is cropped and drawn at its native pixel size, or shrunk by a fixed factor that keeps each pixel's real colour and the dark outline, and cached per size.
- Pixels are drawn with `▀` and `▄` half-blocks in 24-bit colour, two pixels per character cell.
- Level and form are tracked per session (by the CLI's session id) in `~/.cache/pokecontexthp/state.json`, which is how `/compact` keeps your Pokémon's progress.

## Uninstall

```sh
python3 ~/.claude/pokecontexthp.py uninstall
```

This removes the `statusLine` entries it added (with a backup). Delete `~/.claude/pokecontexthp.py`, `~/.config/pokecontexthp` and `~/.cache/pokecontexthp` to remove everything else.

## Development

```sh
python3 -m unittest discover tests
```

The test fixtures are original shapes, not Pokémon sprites.

## Roadmap

- A party screen: every open session as its own Pokémon, switchable from one view
- A web picker with a sprite grid by region
- VS Code / Copilot Chat: investigate whether context usage is available to extensions

## Licence and disclaimer

Code is MIT licensed. pokeContextHP is an unofficial, non-commercial fan project and isn't affiliated with or endorsed by Nintendo, Game Freak, The Pokémon Company, GitHub or Anthropic. Pokémon names and sprites are trademarks and property of their respective owners; sprites are fetched from PokeAPI at runtime and cached only on your own device. The screenshots in this README show sprites as rendered by the tool.
