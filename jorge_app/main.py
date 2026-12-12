"""Entry point: `python3 jorge_app/main.py [--game ISO_OR_FOLDER] [--save FILE.gci]`."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))      # make `jorge_app` importable when run as a script


def main():
    ap = argparse.ArgumentParser(prog="jorge", description="Jorge: a save editor for Fire Emblem: Path of Radiance and Radiant Dawn")
    ap.add_argument("--game", help="game disc image (.iso) or extracted files folder (remembered for next time)")
    ap.add_argument("--save", help="a save to open: Path of Radiance .gci, or Radiant Dawn FE10_US.dat")
    args = ap.parse_args()
    from jorge_app import ui
    ui.run(game=args.game, save=args.save)


if __name__ == "__main__":
    main()
