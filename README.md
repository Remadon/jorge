# Jorge

A fan-made save editor for **Fire Emblem: Path of Radiance** (GameCube, USA) and **Fire Emblem: Radiant Dawn** (Wii, USA).
Named after the blacksmith, because it also forges.

Jorge contains **no game data**. It reads the tables, names, pictures and rules from *your own* copy of the game when you start it, and
it edits copies of *your own* save files. It is a hobby project for the community; do what you like with it (see [License](#license)).

> Not affiliated with or endorsed by Nintendo or Intelligent Systems. *Fire Emblem* and the game titles are trademarks of Nintendo.
> This project does not distribute games, discs, save files or anything extracted from them, and it will not help you find any.

## What it does

**Path of Radiance** (the more complete side)
- Units: stats (with class caps), class change and promotion, skills (with capacity), items and equip rules, weapon ranks, laguz gauge,
  growth rates, a level-up simulator, remove a unit (for a duplicate, or to get a fresh copy recruited again)
- Supports: see and edit every pair, including waiting conversations
- Gold, Bonus EXP, convoy, the Base forge
- Battle suspends: a top-down map with the game's own textures; move, add and heal units, change who has acted, repair invisible or
  off-map units
- Chapter tab: move a save to another chapter, with a forecast of who you would be missing or get twice
- Extras: unlock the GBA link content; portraits, item and skill icons shown from your disc

**Radiant Dawn** (new, see the status below)
- Characters: level, experience, HP, stats, weapon ranks, laguz gauge, items, skills, class change and the game's own promotion,
  a level-up simulator (battle and Bonus EXP rules), remove a character; portraits and icons from your disc
- The three armies' gold, Bonus EXP and convoys
- A preview of what Radiant Dawn would take from a finished Path of Radiance save (`jorge rd-import`)

Everything is also available on the command line; run `./jorge --help`.

## What you need

- Python 3.9 or newer with Tk (`tkinter`). Linux: usually `python3-tk`. Windows and macOS: the installer from python.org includes it.
  `numpy` is optional (it only makes the textured map picture possible). Developed on Python 3.13; the command-line tools were also
  run on 3.11. No other packages.
- **Path of Radiance (USA, GFEE01)**: your own uncompressed `.iso`, or the extracted `files` folder.
- **Radiant Dawn (USA, RFEE01, revision 1)**: your own disc image or the extracted `files` folder. Wii images need Dolphin's
  command-line tool to be read; Jorge looks for it, and offers to fetch Dolphin (asking first) if it is missing.
- Your saves: a `.gci` for Path of Radiance, `FE10_US.dat` for Radiant Dawn.

Other regions and versions are not supported; the tables and offsets were checked against these discs only.

### Getting your saves out of Dolphin
- **Path of Radiance:** use a *GCI Folder* memory card (Config > GameCube), then the save is a plain `.gci` file such as
  `01-GFEE-FIREEMBLEM8J.gci`. With a normal card file, export the save from *Tools > Memory Card Manager*. A battle suspend is part of
  the same file.
- **Radiant Dawn:** the Wii save is `FE10_US.dat` in Dolphin's user folder, under `Wii/title/00010000/52464545/data/`.

## Running it

```
./jorge                                   # the window; the first run asks for the disc and a save and remembers them
./jorge --game DISC.iso --save FILE.gci   # or give them now (FE10_US.dat works the same way)
```

On Windows run `python jorge_app\main.py` (the window works without the shell launcher; this has not been tried on a real Windows PC).

The window opens the disc image directly. The command-line tools that need game tables (class, stats, forge and so on) read an
extracted copy instead: put the `files` folder of Path of Radiance at `disc/files` next to `jorge`, and Radiant Dawn's extracted
game at `disc10/DATA` (Dolphin can extract a disc: right-click the game > Properties > Filesystem). Both folders are in `.gitignore`.

## Keeping your saves safe

Jorge **never writes to the file you opened.** *Save as new file* writes a copy (by default into a folder called `Jorge edited saves`
beside the original; for a Radiant Dawn save inside Dolphin's own folders, in your home folder instead) after recomputing the checksums, then reads it back to check it. Close Dolphin, keep a backup of your card, put
the edited file in place yourself, and try it on a copy first. There is no warranty: an edit that the game does not like can cost you
a save.

## How far to trust it

Everything is read from the game's own code and data and checked against saves, but only some of it has been *played*.

| | Status |
|---|---|
| Path of Radiance: editing and resuming battle suspends, bringing units in from the bench, repairing invisible or off-map units, moving a save to another chapter (back to Ch.4, forward to Ch.19) | played in the game |
| Path of Radiance: everything else (class change, skills, forge, supports, remove unit, textured map, ...) | checked against the game's code and real saves, with tests; not each one played |
| Radiant Dawn: all of it | **not yet loaded in the game.** Read from the game's code and checked against one real save; treat every edit as an experiment, on a copy |

The level-up simulators use Python's dice, not the console's, so they show what the game *could* roll, not what it will.

## Project layout

| Folder | What is in it |
|---|---|
| `jorge`, `jorge_app/` | the launcher and the Tk window (`fe9` is a smaller launcher with only the Path of Radiance command-line tools) |
| `tools/` | the save readers and editors (also usable on their own), the disc readers, picture decoders, the Dolphin helper |
| `tests/` | the checks used while building it. They were written against the author's own discs and saves, which cannot be shared (a save carries the game's banner picture), so they do not run as they are; see `tests/README.md` |
| `notes/` | the working notes: byte layouts, what each part of the game's code does (with addresses in `main.dol`), how things were checked |

`tools/gendocs.py` writes a set of reference tables (items, skills, flags) from *your* disc into `docs/`, which is not part of the
repository because it holds the game's data.

## Contributing

Bug reports, fixes and new ideas are welcome. Please keep game data out of anything you share:
**no discs, game files, extracted tables, saves or screenshots that show the game's art.** Describe what you saw instead, or paste
Jorge's text output. Code uses only the Python standard library (plus optional numpy); please keep it that way.

A good bug report says which game, which version of Jorge (it is in *Help > About* and in `jorge_app/__init__.py`), what you did,
and what the game did afterwards.

## License

[WTFPL](LICENSE): do what the fuck you want to. Forks, improvements and reuse are all fine, no credit needed.
