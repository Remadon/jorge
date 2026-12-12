# Tests

These are the checks used while Jorge was built. Each one compares what Jorge reads or writes with the game's own tables and with real
saves, and several replay changes the game itself made (a promotion, a chapter move) to see that Jorge arrives at the same bytes.

They **do not run on a fresh checkout**, because they need two things that cannot be shared:

- the author's discs, extracted next to `jorge` as `disc/files` and `disc10/DATA` (set `JORGE_DISCS` to the folder holding the `.iso`
  files for the tests that open a disc image), and
- `tests/fixtures/`, a set of real save files. A save embeds the game's banner picture, so they are not in the repository.

They are published so that you can see how each feature was checked, and as a pattern: run one with your own saves and adjust the
expected names and numbers. Window tests need a display (`xvfb-run` works) and do not touch your real settings.

```
python3 -I tests/test_core.py
DISPLAY=:99 python3 -I tests/gui_smoke.py
```
