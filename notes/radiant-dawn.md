<!-- Working notes of the project, kept as they were written. Folders such as work/, realsave/, disc/, disc10/ and rd-try*/
     are the author's own local folders (game files, saves, disassembly) and are not part of this repository. -->

# Radiant Dawn (FE10) in Jorge: findings

the author (2026-12-03): Radiant Dawn is also a target for Jorge; they want to do there what they do in Path of Radiance. A large feature is the
import of Path of Radiance data ("characters and coins"). Nothing below has been seen happening in game yet unless it says so.

## Sources
- Disc: `<your discs folder>/Fire Emblem - Radiant Dawn (USA) (Rev 1).iso` (Wii, RFEE01). Game partition unpacked to `disc10/DATA/`
  (about 2.9 GB) with Flatpak Dolphin's `dolphin-tool extract -g`. A single `-s sys/main.dol` does not work. Single files of the game's filesystem do (checked 2026-12-03: `extract -g -s FE10Data.cms`
  and `-s Mess/e_common.m`, the two the editor needs, under a second each, identical to the full extraction; Flatpak needs
  `--filesystem=` for the ISO's folder and the output folder). The window does this since 0.13.0 (below).
- Disassembly: `work10/disasm/text{0,1}.s` (objdump -M gekko, big endian). r2 = 0x804D4A60, r13 = 0x804D2040.
- Save: Flatpak Dolphin `Wii/title/00010000/52464545/data/FE10_US.dat`; copy of 2025-08-09 in `realsave10/` and `tests/fixtures/rd-save-2025-08-09.dat`.
- Radiant Dawn ships its own copy of Path of Radiance's tables (`files/FE8Data.bin`, symbols suffixed 8, e.g. PersonData8, SI8_HIGHER).
  Person bases and class bases/caps are identical to the FE9 disc's.

## The import: when it is offered
- Process "E_FmInherit" (script at 0x80388798, main routine 0x801959a0), started from the file menu (0x8019aea8) when a new file is
  started (states 4000.. -> 4060) and from the Load list for files with flag bit 2 (states 5050 -> 5055; which files have it is not known).
- It first reads the GameCube memory card in **Slot A** (file FIREEMBLEM8J, game GFEE01; 0x80079be4, 0x8007a1a4). It asks
  FM_Q_INHERIT ("Load Fire Emblem: Path of Radiance clear data...?", plus "some of your allies will grow stronger, and you'll be able to
  view support conversations ... in the library") **only if a finished-game save (chapter byte 32) is there**; with no card or no FE9
  file it says nothing. Then you pick which clear data (FM_EXP_INHERIT).

## What is taken (builder 0x8026c1d0; `tools/rd_import.py` rebuilds it)
Block (max 4096 bytes): u32 coins, u32 units, 36 bytes per unit: person, class, level (+20 if the class has `higher`), capped-stat bits,
8 stat totals, 8 weapon rank letters, 8 support partner ids, 8 support ranks 0..3.
- Coins = inventory or convoy entries exactly `00 BB 01 00` (item 187, 1 use, no flags), all units.
- Character ids map to Radiant Dawn names through main.dol 0x803922E8 (71 entries; LETHE->RETHE, BLACKKNIGHT->DARKKNIGHT, ...). LARGO
  maps to CALILL and is never found (first match wins, 0x8026d02c).

## What it gives
- New file (writer 0x80248154 -> 0x8026d0f8): `coins` Coins (IID_COIN) into container 3 (which army's convoy: not identified); for each
  support pair flags FLG_8_a_b_C/B/A (library); the pair is also noted in a list (0x80119bb4), A pairs get a further step (0x801130d4).
- Character creation (0x8011d580): level >= 40 (promoted, level 20): HP +5, +2 for every other capped stat. Weapon rank C/B/A/S:
  +40/80/120/160 weapon exp (FE9 types -> FE10 slots 0,1,2,3,6,7,8,11), clamped by 0x8012c0a8.
- Sothe is special (level >= 20: bonus = FE9 total - current FE10 stat for all eight; only an upper clamp seen, so it may lower stats).
  Not worked out fully.
- Scripts ask IsInheritFE8Data (0x8009a4dc, flag bit 0) and FE8UnitCheckExistsByPID (0x8009acc8).

## Save file (`tools/rd_save.py`, checked on the author's file: both checksums match)
- 0x124000 bytes: system block 0x4000 "FE10ASYS" 0x20061002, then 12 slots of 0x18000 "FE10ADAT" 0x20060920. CRC-32 at +0x18 over the
  block with that word zeroed.
- Slot header (0x80245e44): +0x0C 17, +0x10 u64, +0x1C counter?, +0x20 / +0x28 u64 times, +0x3C u32 flags (bit 0 imported),
  +0x60 the 4096-byte import block.
- Sections (0x8024bd18): ITBL (name table, "IKE" ... 461 entries) at 0x1060, BMST, MDST, UNIP, SOKO, FGPT, "T  T", RELD, KZND, DEBUG.
- the author's file: one used slot, flags 0x2, import block empty.

## Inside a slot (decoded 2026-12-03; `tools/rd_save.py`, `tools/rd_data.py`; `./jorge rd ...`; tests/test_rd.py)
Every section starts with its 4-byte tag; no padding. The unit and convoy sections of the author's slot parse to the exact byte, and the
stored HP of all 98 characters equals character base + class base + gain (nobody hurt in that save).
- ITBL (writer 0x80242920): u32 count + C strings, four times: characters (461), classes (171), items (296), skills (142), then the
  CP_ATKSEQ / MOVSEQ / HEALSEQ / MTYPE lists. Character, class and item ids are 1-based into these; skill ids 0-based.
- BMST (0x80062ae8): +16 chapter byte (chapter record +132; record +137 = party 0 Dawn Brigade, 1 Crimea, 2 Greil), +17 phase,
  +18 u16 turn, +24 three u32 gold (setter 0x800615dc, sum capped 9,999,999), +36 three f32 bonus EXP (0x80061808).
  +176 / +180 of the struct count gold earned / spent.
- UNIP (0x8012d38c, one record 0x80121700): 254 slots; u16 character (0 = empty slot, nothing else), u16 class, u8 army, 3 link bytes
  (previous, next, carried), 7 bytes [+1 level, +2 exp, +3 laguz gauge, +5/+6 map tile], 8 flag bytes, 4 status, u8 HP, 2 bytes,
  8 signed gains, 8 bytes, u8 n + n x (u16 skill, u8 source 0 own/1 class/2 added, u8 kind), 7 items, 12 x u16 weapon exp (Sword
  Lance Axe Bow Knife Strike Fire Thunder Wind Light Dark Staff; E 1, D 31, C 71, B 121, A 181, S 251, SS 331), 14 bytes; if the
  character has a RelianceData list (71 characters): 12 bytes, u16, u8 n + n support points, 36 bytes; then 2 + 4, 22 (orders), 4, 5.
- Item (0x80111d68): `00 00 00 00` empty, else u16 id, u8 uses, u8 flags (0x80 equipped, 0x20 forged: C string name + 8 bytes).
- SOKO: 300 items = three 100-item convoys (Dawn Brigade, Crimea, Greil by contents and the import's container 3), then 16 more.
- FGPT: six u16, raised by script in steps of 50 up to 4950 (0x8008f968); meaning not known. RELD / KZND empty in the author's slot.
- Armies seen: 0 yours on map, 1 enemy, 3 partner, 7 set aside, 8 Dawn Brigade waiting, 9 Crimea waiting (10 Greil: inferred).
- Stats: character base (FE10Data person record, bytes 9..16 of its 28-byte tail) + class base + gain, clamped 0..class cap.
- the author's slot 0: II:3 Geoffrey's Charge, turn 1; Dawn Brigade 2013 gold / 4105.5 BEXP, Crimea 20000 / 5128.0; Greil nothing.

## Editing (Jorge 0.12.0, 2026-12-03; `tools/rd_edit.py`, window `jorge_app/rdview.py`, `./jorge rd-edit`)
the author: "Yes, add editing". Editable: level, experience, current HP, laguz gauge, the eight stats, weapon ranks, each character's items
(add, uses, equip/put away, remove), the three convoys, gold and bonus EXP per army. New file only; CRC recomputed for edited slots;
the written file is read back (system block and untouched slots identical). **Nothing edited has been loaded in the game yet.**
Test copy for that: `rd-try/FE10_US.dat` (changes in `rd-try/WHAT-CHANGED.txt`), made from the save of 2025-08-09.

Mechanics:
- An edit is a splice in the slot; the slot is re-read afterwards and rolled back if it does not parse. Removing a forged item makes the
  slot shorter (everything after moves, 0xFF added at the end). Sections have no offset table: the game writes variable-length records
  itself, so this should load, but a forged-item removal is the riskiest edit.
- Class record: two 12-letter strings = starting and highest weapon rank per type ('*' = SS). Weapon type order confirmed by the clamp
  0x8012c0a8 (jump table 0x80385de8, SID_EQ* skills): 0 sword, 1 lance, 2 axe, 3 bow, 4 knife, 5 strike, 6-8 anima, 9 light, 10 dark,
  11 staff, 13 ballista. A rank's cap is exactly the floor of the class's highest letter; all 98 saved characters obey it.
- Item record: +12 kind, +20 rank letter, +44 maximum uses (178 saved items never exceed it).
- Equipped weapon: first item, flag 0x80 (90 of 90 armed characters). Inventories have no gaps; convoys do. Other item flags seen:
  0x20 forged, 0x40 (enemy drops?), 0x04 (?). Jorge keeps them.
- Gauge 0..30 (clamp 0x80128690). Level limit 20 / laguz 40 is from how the game plays, not found in code.
- Gold: armies together <= 9,999,999 (0x800615dc). Bonus EXP: together <= 999,999 (0x80061808, getter 0x80062780). Chapter army 3 =
  Crimea + Greil joined (pool in the Greil place), 4 = all three.
- Stats rule applied to luck too; classes with a non-zero luck base are only the summoned spirits.
- Tests: tests/test_rd_edit.py, tests/gui_smoke_rd.py (virtual display).

## Disc images and getting Dolphin (Jorge 0.13.0, 2026-12-03; own unpacker in 0.13.2, 2026-12-04; `tools/dolphin.py`, `tools/sevenzip.py`, `jorge_app/dolphinview.py`)
the author: "Yes, add it, and support grabbing the dolphin tool needed if the user doesn't have it."
- The window takes a Radiant Dawn .iso/.rvz/.wbfs/.wia/.gcz/.ciso (only .iso tried for real). dolphin-tool pulls FE10Data.cms and
  Mess/e_common.m into a temporary folder under ~/.cache/jorge, which is deleted at once; the image's path is remembered.
- Tool search: the user's chosen path, Jorge's fetched copy, PATH (dolphin-tool / DolphinTool), usual Windows folders, Scoop,
  /usr/games, the Flatpak. The KDE file manager is also called `dolphin`; only dolphin-tool names are looked for.
- Getting it, only after "Get Dolphin" in a dialog that spells out the action: Linux `flatpak install --user flathub` (22 MB + KDE
  runtime 413 MB); Windows the official 2609b 7z from dl.dolphin-emu.org checked against a pinned SHA-256, unpacked by
  `tools/sevenzip.py` into %LOCALAPPDATA%\Jorge\dolphin. Pins come from Calinou/scoop-games bucket/dolphin.json.
  winget only has Dolphin 5.0 (no extract). dolphin-emu.org's download page sits behind a bot check; it was not worked around.
- **Windows x64 release checked 2026-12-04** (the author: "Yes, download it"), on Linux, nothing from it executed: `dolphin.download()`
  with Python's default request got 20,028,240 bytes whose SHA-256 equals the pin. 2689 files, 121 folders, solid, two blocks
  (LZMA2:24; BCJ + LZMA2:24); Dolphin-x64/DolphinTool.exe is there. `sevenzip.py` output = 7-Zip's, file for file (1.3 s, 34 MB).
- Why Jorge has its own unpacker: Windows 10's tar.exe has no liblzma and fails on 7z with "LZMA codec is unsupported" (one
  report, qiita.com/yokra9/items/b1b2e92e534f5d39990a; Windows 11's bsdtar 3.6.2 does have it). `sevenzip.py` reads LZMA2, LZMA,
  stored, x86 BCJ, solid blocks, packed headers; checks every CRC; refuses unsafe names and links; raises Unsupported before
  writing anything else, and only then is tar.exe tried. If both fail the archive is kept and the user told to use 7-Zip.
- Runtime: DolphinTool.exe imports MSVCP140, MSVCP140_ATOMIC_WAIT, VCRUNTIME140, VCRUNTIME140_1 and the archive ships none of
  them (only Qt6 DLLs). Its build_info.txt: built with VC tools 14.51.36247, redistributable https://aka.ms/vc14/vc_redist.x64.exe
  (ARM: vc_redist.arm64.exe, as on Microsoft's page), minimum Windows 10 10.0.18362. Jorge does not install it; the offer says it
  is needed, and exit statuses 0xC0000135 / 0139 / 0005 or a hung start produce advice with the link.
- **Needs a real Windows PC:** that DolphinTool.exe runs after unpacking and reads a disc; what actually happens without or with an
  old redistributable (statuses, Windows' own error box); LOCALAPPDATA paths, antivirus. **ARM64 archive** never downloaded: hash
  and compression methods unchecked. **Linux fetch route:** still stand-ins only.
- When packaging the Windows exe: check that a frozen Jorge does not hand DolphinTool its own bundled (possibly older) runtime DLLs
  through the inherited DLL search folder.
- Updating the pinned Windows release = new address + SHA-256 + size in `WINDOWS_BUILDS`.
- Disc revision comes from the image header; an extraction's sys/boot.bin says 0 even for Rev 1.
- Tests: tests/test_dolphin.py, tests/gui_smoke_dolphin.py (both stub every download and install), tests/test_sevenzip.py
  (optional argument: a release archive, unpacked both ways and compared).

## Parity work (Jorge 0.15.0, 2026-12-05)
the author: "I think we're going to focus on FE10 features now. I'd like parity with what we do for FE9." Done in 0.15.0; **none of it,
like the 0.12.0 editing, has been loaded in the game yet.** Test files: `rd-try2/` (skill, promotion, level-ups, removal, gold) and
`rd-try3/` (a free class change), each with WHAT-TO-CHECK.txt, made from the 2025-08-09 save (still identical to Dolphin's file).

### Skills (`rd_edit.plan_skill_add/remove`, window `jorge_app/rdskills.py`)
- Unit list: 18 places of {skill, u8 source 0 own / 1 class / 2 added, u8 bits: 1 fixed, 2 free of capacity}; saved as count + entries.
- Add 0x8011b060 sets the fixed bit when the skill record has no learning conditions. Used capacity 0x8011b8a4 (free ones count 0).
- Maximum 0x80127a90: class capacity; units with Animalize +15 at level 15..29, +50 from 30. At most 6 listed skills, over-capacity
  trimmed by 0x8009167c (a script routine). All 98 units obey both.
- Skill record (44 bytes): +28 number, +29 category, +30 cost, +31 list position (0 hidden; also the emblem number), +32/+33 counts and
  +36/+40 pointers of condition lists, pairs (u8 must-not, name SID_/SFXC_/JID_/PID_). First list: all; second: any. Every learned
  skill in the save satisfies them. Own skills = person record list at +32 (after header); FEMALE is given by a flag; the loader marks
  class skills source 1 (0x8010a72c).

### Classes (`rd_data`, `rd_edit.plan_class/plan_promote`, `jorge_app/rdclass.py`)
- Class record: +16 previous, +20 promotes to, +24 other laguz form, +28 natural weapon. Block after the second rank string: byte 5
  skill count, 6 kind count, 7 promotion level (21, or 0), 10 capacity; then skills, 1 mastery pointer, kinds, caps/bases/growths/
  promotion bonus. (Before 0.15.0 skills were "every SID_ string", which counted laguz masteries; luck "base" of spirits was the
  same misreading.) All 98 units' class skills equal their class list.
- **Promotion 0x8011ffd0**: remove source-1 skills, add the new class's; gains += new bonus + old base - new base (so each stat rises by
  the bonus); weapon exp raised to the new starting ranks; Smite removed without Shove; level 1, exp 0, full HP; second flag word
  &= ~0x40000. Laguz transformation is 0x801288d4 (class = +24, natural weapon 0x80128aa0 numbered by Strike rank: S 2, SS 3, else 1;
  matches all laguz of the save; gauge 30 on turning into the Lycanthrope form).
- Free class change is Jorge's own: gains and level kept.

### Level-ups (`tools/rd_levelup.py`, `jorge_app/rdlevel.py`, `./jorge rd-levels`)
- Battle 0x8006d380: growth = person (+42 loaded; file tail +19) + unit's 8 stored additions (after the gains; all 0 in the save);
  roll 0x8006d2c8 (each full 100 sure, rest a chance; Blossom rolls twice); room 0x80122f14 = class cap - person base - class base
  (transformed laguz: the other form's cap); nothing gained -> +1 to the highest growth with room.
- Bonus EXP 0x8006d790 (chosen by 0x8006dcf0): same, then trimmed/filled to exactly three stats.
- 0x8006d19c: reaching the class's promotion level sets "promotion pending" instead of a level. Class growths are only used by the
  automatic levelling of created units (0x8011f70c, enemies; +-10 %).
- Not used: the console's generator.

### Removing characters (`rd_edit.plan_remove`, `jorge_app/rdremove.py`)
Record -> 2 zero bytes (slot shortens, 0xFF added); neighbours take over the army chain (bytes 5/6); chapter-state bytes +251 and +256 of
the BMST section name a character place (writer 0x8010e890; +256 is Micaiah in the save) and are zeroed; items optionally to a convoy.
Refused: the only Micaiah/Ike among yours, anyone in a rescue (byte 7). The suspend-style writer 0x8024c2b4 (ends in MIND) also stores
places; file slots do not have that section.

### Pictures (`tools/rd_assets.py`, `jorge_app/rdpics.py`)
`window/icon.cms` sheet 0 (24x24): item icon 128 + u16 at the item record's +36; sheet 1 (32x32): skill emblem = list position - 1.
`Face/<FID name>.cms` 64x64 image. From a disc image Jorge also pulls Face/ and window/icon.cms (0.2 s each on the real disc) and keeps
them in memory.

## Not done
- No in-game screenshot has confirmed the values yet (gold, BEXP, a status screen).
- Meaning of: record bytes after the gains, the 14-byte record, the 36 support bytes, flags/status, orders, MDST, FGPT, bonds.
- Support points are read but not matched to partner names (they follow the character's RelianceData list).
- Loading an edited save in the game. Still missing from the editor compared with Path of Radiance (after 0.15.0): supports/bonds,
  forge, map view / moving units / health on the map / moved flag, adding units, chapter movement, title-screen extras; suspend data.
- Injecting the import block into an existing file would not hand out the coins or set the library flags (done once, at file
  creation) and would not touch characters already created.
- Ground truth for the import: start a new FE10 file with a finished FE9 save in Slot A, save, and compare slot +0x60 with
  `rd_import.py`'s block. the author's Flatpak Dolphin `GC/USA/Card A` has no Path of Radiance save at present.
- Since FE9 Jorge can already edit the finished save (levels, stats, weapon ranks, supports, Coins in the convoy), it can already shape
  what Radiant Dawn imports.
