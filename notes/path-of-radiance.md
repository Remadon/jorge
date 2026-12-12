<!-- Working notes of the project, kept as they were written. Folders such as work/, realsave/, disc/, disc10/ and rd-try*/
     are the author's own local folders (game files, saves, disassembly) and are not part of this repository. -->

# Fire Emblem: Path of Radiance (USA, GFEE01) — save format notes

Source: `disc/sys/main.dol` (extracted from the author's own disc). All addresses are
GameCube virtual addresses. "Read" = read straight from the disassembly;
"Inferred" = reasoned from it, not yet confirmed against a real save.

## Tooling (this folder)
- `tools/dol.py info|dump` — section table, virtual<->file mapping.
- `tools/xref.py` — `sda`, `strings [regex]`, `str regex` (strings + code refs), `addr 0x..`, `calls 0x..`.
- `work/sections/` raw section dumps, `work/disasm/text{0,1}.s` full disassembly
  (regenerate: `objdump -D -b binary -m powerpc:750 --endian=big -M gekko --adjust-vma=<base> <section.bin>`;
  without `--endian=big` objdump decodes little-endian and silently produces nonsense).

## DOL layout (read)
- text0 0x80003100, text1 0x800056a0 (2.5 MB), data4 = rodata/strings 0x80267b60, data5 0x802832e0,
  sdata 0x80366da0 (r13 = 0x8036eda0), sdata2 0x80368b60 (r2 = 0x80370b60), bss 0x802a51c0.. .
- Dolphin SDK version strings: OS Nov 2004, **CARD "Apr 5 2004 04:15:35 (0x2301)"** (string 0x8029d9a0).

## SDK CARD functions identified (read: from argument setup at the call sites)
| Address    | Function | Evidence |
|------------|----------|----------|
| 0x80217a2c | CARDInit (or CARDInit-adjacent) | called at boot and 0x800ebf78 |
| 0x80217c34 | CARDGetResultCode-style / Probe | called with chan only |
| 0x8021bf10 | CARDOpen(chan, name, fileInfo) | result compared to -4 (NOFILE) |
| 0x8021c02c | CARDClose(fileInfo) | |
| 0x8021c1b8 | CARDCreateAsync(chan, name, size, fileInfo, cb) | |
| 0x8021c3d8 | CARDCreate(chan, name, size, fileInfo) | size 0x26000 |
| 0x8021c84c | CARDRead(fileInfo, buf, len, off) | len 0x26000, off 0, then CARDClose |
| 0x8021cbc8 | CARDWrite(fileInfo, buf, len, off) | len 0x26000, off 0 |
| 0x8021ccb4 / 0x8021cdc4 | CARDDeleteAsync / CARDDelete(chan, name) | |
| 0x8021d004 | CARDGetStatus(chan, fileNo, stat) | fileNo = fileInfo+4 |
| 0x8021d28c | CARDSetStatus(chan, fileNo, stat) | |

## Memory card file (read)
- **File name `FIREEMBLEM8J`** (string 0x80272648).
- **Size 0x26000 = 155,648 bytes = 19 blocks** (19 x 0x2000), written/read **whole** (offset 0, one buffer).
- Create/Read/Write wrapper code lives at 0x800e9a00-0x800ec200 ("E_MCMount" UI strings are used here).
- Card-manager struct at 0x8032AC20: +0 channel, +4 last CARD result, +0x1A flag byte,
  +0x1C CARDFileInfo, +0x20 fileNo, **+0x34 pointer to the 0x26000-byte save buffer** (inferred layout).
- Save flow: CARDOpen -> if NOFILE: delete/CARDCreate -> CARDWrite whole buffer -> CARDGetStatus -> modify -> CARDSetStatus -> CARDClose.

## CARDStat set by the game (read, bit decoding by hand — recheck before relying on it)
- `commentAddr = 0x2000` (comment strings start at file offset 0x2000), `iconAddr = 0`
  -> banner + icons are in the first 0x2000 bytes, comment follows, save data after.
- bannerFormat = C8 | bounce; 3 icons, all C8 (iconFormat 0x15), iconSpeed 0x3B (slow, middle, slow).
- `FM_TITLE` string (0x8027eb47) is probably the comment/title message key.

## C++ layer (read)
- `MemoryCard::Close/RawOpen/Open/Delete/Create/Exist()` debug strings at 0x8027eaa2-0x8027eb2d;
  code in 0x801df468-0x801e32c4. A debug print `CRC:0x%08X` (0x8027eb69) is used at 0x801e4150 / 0x801e423c,
  so something in this path is checksummed (the print is a %08X, but the algorithm and what it covers are unconfirmed). `GameData` (0x8027f725) is referenced 7x at 0x801f19b4-0x801f1cfc.
- Messages around saving: FM_SAVE, FM_ERR_SAVE, SFX_SYS_SAVE_OK1 (code 0x801d4688-0x801d76d8).

## Verified against a real save (`realsave/01-GFEE-FIREEMBLEM8J.gci`, Dolphin, 155,712 = 0x40 GCI header + 0x26000)
GCI directory entry matches the DOL: gamecode GFEE/01, name FIREEMBLEM8J, 19 blocks, iconfmt 0x15, speed 0x3B, banner flags 0x05.
The directory `commentAddr` is **not fixed**: it was 0x16000 here (the most recently written slot; its comment date and the GCI
modtime agree). The DOL's 0x2000 is only the initial value.

### File layout (offsets into the 0x26000 data, i.e. after the 0x40 GCI header)
| Range | Content |
|-------|---------|
| 0x0000-0x0BFF | banner pixels, 96x32 C8 (decoded and viewed OK: `tools/gcimage.py`) |
| 0x0C00-0x0DFF | banner palette, 256 x RGB5A3 |
| 0x0E00-0x19FF | 3 icon frames, 32x32 C8, 0x400 each |
| 0x1A00-0x1BFF | shared icon palette |
| 0x2000-0x19FFF | **6 slots of 0x4000** (0x2000, 0x6000, 0xA000, 0xE000, 0x12000, 0x16000) |
| 0x1A000-0x25FFF | **2 slots of 0x6000** (0x1A000, 0x20000) |
Slot table is the loop in the validate routine at 0x801dfbe4 (confirmed by the file).

### Slot header (offsets from slot start)
| Off | Size | Meaning |
|-----|------|---------|
| 0x00 | 0x40 | the card-menu comment: line 1 "Fire Emblem: Path of Radiance", line 2 = save time `%d/%02d/%02d %2d:%02d` (local time, 2-digit year) |
| 0x40 | 4 | magic `FE8J` |
| 0x44 | 4 | version stamp 0x20050201 (looks like BCD 2005-02-01); game rejects the slot if wrong |
| 0x48 | 4 | save counter (increments per write; 91..105 on 4 KB slots, 74/75 on the 6 KB pair) |
| 0x4C | 4 | slot size (0x4000 or 0x6000) |
| 0x50 | 4 | **CRC-32 (zlib/IEEE, poly 0xEDB88320, init/xorout 0xFFFFFFFF)** of `slot[0x70 : size]`, big-endian |
| 0x54 | 4 | 0 |
| 0x58 | 8 | play time as OSTime ticks (40.5 MHz): two saves 2 min apart differ by 118 s. 22h03m at the newest save |
| 0x60 | 1 | slot type: 2 = normal (6x), 3 and 1 = the 0x6000 pair. **Type 1 skips the CRC check** |
| 0x61 | 1 | 1 (all slots) |
| 0x64 / 0x65 | 1 / 1 | 0x12,0x14,0x14,0x15,0x15,0x15 and 0x0F / 07,01,02,04,01,01 and 08 — unknown (chapter / save index?) |
| 0x70 | ... | payload, sectioned: `SYSF` +0x70, `BMST` +0xB8, `MDST` +0x2D0, `UNIP` +0x2F4, `SOKO`, `FWEP`, `T  T` (tags are the strings at 0x8027eacf-0x8027eae8) |

CRC verified on 7 of 8 slots. The 8th (0x20000, type 1) has the same stored CRC as its twin at 0x1A000 but a different body
(counter 74->75 and one body byte at +0x209F changed 1->0), which is allowed because type 1 skips the check.

### What the game does on load (0x801dfbe4, read from disassembly)
For each of the 8 slots: header must be `FE8J` + 0x20050201; then the slot is accepted if stored CRC == 0x12345678 (wildcard),
or type byte == 1, or the CRC matches. Otherwise it memset()s the slot's first 0x2000 bytes and rewrites that part to the card.
CRC code: table builder 0x800ec1f8, update loop 0x800ec0a4 (called from 6 places: 0x801dfbe4, 0x801e0154, 0x801e047c, 0x801e2620, 0x801e4194, 0x801e4268).

## Payload (slot +0x70 onward) — decoded 2026-12-01
Written by one function (0x801e047c) into a plain byte stream, **big-endian, no alignment, no compression/encryption**.
Stream primitives (all append at stream+4): 0x8017a38c tag4, 0x8017a5ec u8, 0x8017a5c4 u16, 0x8017a574 u32, 0x8017a4cc u64,
0x8017a430 memcpy, 0x8017a3e0 fill. Each section = 4-byte tag string + body. Tool: `tools/trace_writer.py ADDR` lists a writer's
write calls with the instruction that loaded each value.

| Section | Writer | Body size | Content |
|---------|--------|-----------|---------|
| `SYSF` +0x70 | 0x801e03xx | 0x44 | system flags / options (bit-packed, not decoded) |
| `BMST` +0xB8 | 0x8014c39c | 0x214 | campaign state: body+0..15 16 B (unknown), **+16 u8 chapter** (== slot header +0x64; 18, 20, 21, 15 in this file; 21 is the author's "Chapter 20 Base" save, 20 while in chapter 20, so probably the chapter being played / next chapter on the base screen, unconfirmed), +17 u8, +18 u16 (1, 1, 1, 0x18, 1, 1, 4, 4: unknown), +20..23 (01 02 02 02), **+24 u32 gold** (the author: 123491 = 0x0001E263, found at slot +0xD4; 45041 -> 53491 -> 123491 over the saves), +28 u32 (24; 0 in the 0x6000 pair, unknown), +32.. 48 B of map-name strings (`MW_...` Shift-JIS title, `B_20`, `ML_`, `bmap20`, next map `..._21`), then more fields (U8s +80/81/84..87, two u64 at +88/+96, u32 +104/+108, two skill-style structs at +116/+132, ...), a 320-byte block at +964 and 24 bytes at +1284 |
| `MDST` +0x2D0 | 0x80048c5c | 0x20 | game mode state: 17 global bytes + u8 + 2 x u16 + zero padding, not decoded |
| `UNIP` +0x2F4 | 0x80016a3c -> 0x8003ca94 | variable | 159 unit slots: `00 00` if empty, else a 143-byte record |
| `SOKO` | 0x800c33c0 -> 0x8001c21c | 0x320 | convoy: 200 x 4 bytes `u16 item id, u8 uses, u8 flags` (empty = 4 zero bytes) |
| `FWEP` | 0x800c2980 | 0x480 | forged-weapon table, 48 x 24 bytes (name text at +2, trailer `80 80 80 FF`) |
| `T  T` | 0x8010fba8 | 0x204 | 516-byte block, not decoded |
After `T  T` the rest of the slot is zero. Size check: UNIP body = 318 + 141 x n units (n=33 -> 0x136B, n=29 -> 0x113B), matching the file exactly.

### Unit record (143 bytes) — verified against FE8Data.bin names and 8 saves
| Off | Size | Field | Confidence |
|-----|------|-------|------------|
| 0 | u16 | **person id, 1-based index into the person table** (FE8Data.bin: 340 records of 84 B from 0x2C, id string at +4) | verified (Ike, Oscar, Boyd, Titania...) |
| 2 | u16 | **class id, 1-based index into the class table** (115 records of 100 B from 0x6FC4) | verified: unpromoted units match their default class, Ike changed Ranger->Hero between saves |
| 4 | u8 | 0 early, 5 later in the run (affinity/army byte?) | unknown |
| 5,6,7 | u8 | roster indices of 3 other units (via their +408 byte); purpose unknown (support partners?) | unknown |
| 8 | u8 | 10 -> 1 between two saves for several units | unknown |
| 9 | u8 | **level** (Ike 20 -> 1 on promotion -> 2) | high |
| 10 | u8 | **experience** (0xFF at the level cap; rolls over on level-up: 98 -> 22) | high |
| 11-14 | u8 x4 | unit+411..415, unknown | unknown |
| 15-18, 19-22 | 4 B, 4 B | unknown | unknown |
| 23 | u8 | **current HP** (Ike 35, matches the status screen); 24, 25 are the next bytes (code clamps +425 <= 99, +426 <= 20), unknown | high |
| 26-33 | 8 x **signed** B | **stat gains**, order HP, Str, Mag, Skl, Spd, Lck, Def, Res (unit+427..434). Level-up adds +1 where the roll hit (Ike's 1->2: HP, Str, Def) | verified |
| 34-41 | 8 x u8 | unit+436..443: **per-unit growth-style accumulator** = the person record's *second* array (rec+77..84) for unpromoted units, **exactly halved after promotion**; code at 0x80034bf0 subtracts 100 (90 on a flag) from each and bumps a counter at unit+727+i, 0x80034ff0 adds float deltas, clamped 0..255. NOT the personal growth rates | structure verified, purpose partly |
| **42-57** | 16 B | **skill bitfield**: 4 big-endian u32 words, skill `i` is set when `(word[i>>5] >> (i&31)) & 1`, 98 skills; test routine 0x80105bc0, capacity-cost sum 0x80105a60 (cost = skill record +26) | verified on Ike's screen: capacity 20/25 = sum of costs (Aether 20) / Lord class byte +64 (25); the screen lists only Aether, so `hero` (protagonist), `higher` (promoted) and `Shove` are hidden bits that the status screen does not show. Shove is clear on mounted/flying units (Oscar, Titania, Kieran, Jill, Makalov), set on foot units. Other names fit: Nephenee Wrath, Rhys Serenity, Soren Miracle, Sothe Steal |
| **58-89** | 8 x 4 B | **inventory: 8 slots of `u16 item id (1-based index into the item table), u8 uses, u8 flags`**; flag 0x80 = equipped; empty = zeros | verified: every unit holds a Vulnerary(3), the author's count of 8 Coins in the convoy + 2 on Jill matches |
| **90-97** | 8 x u8 | **weapon experience**, order Sword, Lance, Axe, Bow, Fire, Thunder, Wind, Staff (unit+524..531). Rank letter from exp: E>=1, D>=31, C>=71, B>=121, A>=181, S>=251 (Calill BBB = exactly 121, Tanith A = 181, Stefan S = 251). Matches each person's 9-char rank string in FE8Data (person +28 pointer, e.g. `-CA------` Titania) | high |
| 98-111 | 14 B | 6 x u16 + 2 x u8 (0x800174a8) | unknown |
| **112-121** | 10 x u8 | unit+532..541: **support points**, one counter per partner slot k of the person's support table (partner order = table order). Level reached when counter > threshold: A if > A, B if > B, C if > C (code 0x80036998 caps the counter at A+1). Table = FE8Data.bin ~0x12000: owner header `PID_x 00 00 00 n` then 8-byte entries `PID_partner, C, B, A, 0` (Ike: Titania 8/12/28, Soren 5/13/21, Oscar 5/9/13, Lethe 4/10/16, Elincia 1/2/4, Reyson 5/9/13, Lay 1/3/5) | verified: Ike's screen shows Titania C, Soren C, Oscar A, and the save has 9/11/14 (Lethe 4 is not > 4, so correctly absent); both directions agree (Oscar's record has Ike 14) |
| 122-136 | 15 B | 4 indices + 2 u8 + u32 + 2 x u16 + u8 (0x8003c3cc) | unknown |
| 137-140 | 4 B | u16 + 2 x u8 (0x8004bccc) | unknown |
| 141-142 | u16 | 0 | |
Item table: 189 records of 96 B from 0x9CB4 (+0 `IID_` id string, +4 `MIID_` message id, +8 `MH_I_` help id). **All three id kinds
(person, class, item) are 1-based; 0 = none.** (I first read item ids as 0-based; the author's "8 coins in the convoy, 2 on Jill" proved
id 187 = table index 186 = `IID_COIN`, and it fixed every other item name.)
Display names: `MPID_`/`MJID_`/`MIID_` ids resolve through `disc/files/Mess/common.m` (same archive format as FE8Data.bin: sorted symbol
names start at the string `BMI_EX`, the 8-byte (value, name-offset) table ends right before it, text is at value + 0x20), e.g. `MIID_LIVE` = "Heal".
The FE8Data.bin pointers are file offsets minus 0x20. Class record +12 holds the promoted/base-class link (Ranger <-> Hero), not used yet.

### Stat formula — verified on Ike's status screen and on all 259 unit records in the 8 slots
Found in the game's stat routine at 0x8003712c (adds a gain array to unit+427.., clamps against the class cap):
**displayed stat[i] = person base[i] + class base[i] + unit gain[i]**, i = HP, Str, Mag, Skl, Spd, Lck, Def, Res; every term is a **signed** byte
(Rhys' and Mist's personal bases are negative; read unsigned, they came out as 260 and 258).
Ike (lvl 2 Lord): 1+22+12 = 35 HP, 2+6+12 = 20 Str, 0+3+6 = 9 Mag, 3+5+12 = 20 Skl, 3+6+9 = 18 Spd, 6+0+6 = 12 Lck, 0+8+11 = 19 Def, 0+2+6 = 8 Res;
Mv 7 and Wt 11 come from the class. All of it matches the in-game screenshot. No computed stat falls outside 0..class cap in any of the 259 records.
FE8Data.bin layout used (record starts: person 0x2C stride 84, class 0x6FC4 stride 100):
person +61..68 base stats, **+69..76 personal growth rates** (Ike 75/50/20/50/55/35/40/40 = Serenes Forest's table exactly), +77..84 second array (see unit bytes 34-41);
class +61 weight, +62 move, +68..75 base stats, +76..83 stat caps (Lord 60/26/20/27/28/40/24/22).
The save stores no growth rates: a unit's growths live only in the person record. Level-up rolls use them at runtime.
Status screen extras: class bytes +60 Build, +61 weight, +62 movement, +64 skill capacity max (Lord 25). The shown Build/Wt/Mv also add the character's own modifiers and gains (corrected 2026-12-02, see "Jorge 0.6.2"). **Attribute (Earth/Light/Dark/...) is a fixed per-person string at FE8Data person +24** (`telius` = Earth, `light`, `dark`, `fire`, `wind`, `thunder`, `water`, `heaven`; 8 values, 202 of 340 persons have none). Not a 1-12 birthday value (the author's guess from FE7's tactician) and not in the save; matches Ike/Oscar Earth, Titania Light, Soren Dark.
Not covered yet: Atk/Hit/Avoid/Crit (derived from stats + weapon data) (derived from the above plus weapon data).

### Tools
- `tools/gci.py` — `info`, `fix IN OUT` (only slots the game would reject; healthy save -> byte-identical), `sections`, `units FILE [SLOT] [growth,ranks,skills,supports]` (stats, Mv, Wt, Cn always; `growth` personal growths, `ranks` weapon ranks, `skills` skill names + capacity used/max, `supports` partners with level, points and the unit's attribute). `info` also prints chapter and gold per slot, `convoy`.
  Names are read from `disc/files/FE8Data.bin` automatically.
- `tools/gcimage.py FILE OUT.png` — banner + icons.
- `tools/trace_writer.py ADDR` — static trace of a save-stream writer in the DOL disassembly.

## Not yet known
- Unit record fields marked unknown above (bytes 4-8, 11-22, 24-25, 98-111, 122-140). Plan: ground truth from the in-game status screen vs these bytes, or read the display code.
- `SYSF`, `BMST`, `MDST`, `T  T` contents; meaning of slot type byte (+0x60) and of +0x64/+0x65 (answered, see "Which slots the game reads" below).
- Whether player gold, chapter and difficulty live in `SYSF`/`MDST`/`BMST` (they must live somewhere; not found yet).
- Dolphin savestates GFEE01.s01-s03 under `<your Dolphin folder>/Sys/StateSaves/` are RAM images that could hold the live buffer.

## Supports: how they work, and the editor (`tools/supports.py`)
Decoded from the DOL (0x80036998 add point, 0x80036984 add 1 after a conversation, 0x80036b20 "conversation available?") and checked
on the real save (336 support pairs mirrored exactly, no unit above 5 levels):
- Counters: unit record bytes 112..121, slot k = entry k of that person's support table (FE8Data.bin ~0x12000: owner header, then
  `partner, C, B, A` thresholds; 41 owners, 2 to 8 entries, **null-partner placeholders included**, see the correction below). Rank earned when counter > threshold; the counter is capped at A+1.
- **A conversation is waiting when counter == C, B or A threshold exactly.** Viewing it adds 1 to both units' counters (so it becomes threshold+1 = rank earned).
- **The game offers a waiting conversation only if both units' rank totals (C=1, B=2, A=3) are < 5 and the partner is in the army.**
  The cap of 5 levels per unit is real: no unit in any of the 8 slots exceeds it.
- Counters are mirrored: both units hold the same number for each other (688 pair checks over the 8 slots, 0 unequal, **0 one-sided**; the one-sided pairs I reported earlier were a parser bug, see the correction below).
- In the author's newest save Ike's total is already 5 (Titania C, Soren C, Oscar A), so his Lethe C conversation (counter 4 = C threshold) is waiting but should NOT be offered. Prediction, not yet checked in the game.
- No separate "conversation seen" flag was found in the unit record; story-event flags for particular conversations (if any) are not decoded.

Editor: `supports.py list IN [SLOT] [--all]` shows every pair with rank, points, thresholds, waiting/AVAILABLE/blocked.
`supports.py set IN OUT SLOT UNIT PARTNER STATE [--force]`, STATE = none | C | B | A | pending-C | pending-B | pending-A
(C/B/A set counter = threshold+1; pending-X sets counter = threshold X). Updates both units, recomputes the slot CRC (leaves type-1 slots'
CRC alone), refuses to overwrite its input, refuses to exceed 5 levels or to flag an unofferable conversation unless `--force`, then re-reads OUT and checks that only the two counters + 4 CRC bytes changed.
**Where points come from (deployment rule):** the only caller of the point-add routine is a battle-map callback (table entry next to `E_BMapMain`,
0x8002e93c -> pair loop 0x80015234). It walks the *deployed* unit list and, for every pair listed in each other's support tables that share an
army (unit+400) and whose rank totals are both < 5, adds +1 (unless a conversation is waiting). It is skipped on chapter id 29 and for part of
chapter 18. So **points = number of chapters both units were deployed together**, and the C/B/A thresholds ARE the deployment requirements
(Ike-Titania needs 9 / 13 / 29, Ike-Lay 2 / 4 / 6, ...). Consequence enforced by the editor: a counter can never exceed the chapters already
completed (slot chapter byte - 1). Evidence: across 58 save-to-save transitions no pair gained more than the chapters elapsed, and Ike-Oscar
sat at exactly 14 in the chapter-15 save. Not checked: individual join chapters (the editor only knows the upper bound), the exact moment
within a chapter, and chapter 18's special case.
Launcher: `./fe9 supports list|set ...`, `./fe9 info|units|convoy|sections|fix|image ...` (run `./fe9` for usage). Python 3 only, no packages.
Tested offline only (work/edit_tests/): NOT yet tried in the game.

## Jorge: the window (v0.1.0, `./jorge`)
Name: **Jorge** (the author's choice; the game's English text spells the blacksmith that way). Desktop window in Tkinter/ttk (standard library only,
so it packages cleanly later: AppImage on Linux, PyInstaller .exe on Windows built on a Windows runner).
- Run: `./jorge` (first run asks for the disc/folder and a save; remembered in `~/.config/jorge/settings.json`, `%APPDATA%\Jorge` on Windows),
  or `./jorge --game DISC.iso --save FILE.gci`. `./jorge supports ...`, `./jorge info ...` etc. are the command-line tools.
- Layout: `jorge_app/discfs.py` reads files straight from a GameCube .iso (or an extracted folder), verified byte-identical to Dolphin's extractor
  for all 4077 files; compressed RVZ/WIA/GCZ/CISO are detected and refused with a message. `jorge_app/model.py` = settings, game tables, read-only row
  builders. `jorge_app/ui.py` = the window. `tools/supports.py` holds the shared rules (plan_change / apply_change / Session) used by both the
  window and the CLI. `tools/gci.py` reads game data through `set_game_data(provider)`; no game data is shipped or cached.
- Window: welcome page (step 1 game data, step 2 save), then tabs **Supports** (unit list, partner table with rank/points/deployments needed/status,
  green = conversation offered, amber = waiting but blocked, editor "Set to ... Apply to both units", change log), **Units**, **Convoy**, **Save**
  (all slots; double-click to pick). Units/Convoy are read-only for now. Rule-breaking edits ask before applying ("This goes against the game's
  rules"); "Save as new file" suggests `<save folder>/Jorge edited saves/<same name>.gci`, refuses to overwrite the opened file, and re-reads the
  written file (only counters + CRC may differ).
- Tests: `tests/gui_smoke.py` drives the real UI code on a virtual display against the real ISO and save (selection, refused edit, legal edit,
  save-as, CLI cross-check, revert), screenshots to `work/shots/`. Run: `Xvfb :99 -screen 0 1400x900x24 &` then `DISPLAY=:99 python3 -I tests/gui_smoke.py`.
  Never run the GUI without DISPLAY set to the virtual display when testing (it would open on the real desktop).
- Not yet done: seen on the real desktop (HiDPI/Wayland), edited saves tried in the game, gold/items/stats editing, version checks for non-US discs
  (the window warns if the disc id is not GFEE01), packaging.

## Gold and convoy editing (Jorge v0.2.0)
Core: `tools/economy.py` (plan_gold, plan_convoy_add/uses/remove, find_item, read_gold, read_convoy; CLI `./jorge gold ...`, `./jorge convoy ...`),
committed through `Session.commit` in `tools/supports.py`, the same verified write path as supports (new file only, slot CRC fixed, re-read check
that only the intended bytes changed).
- **Gold**: BE u32 at BMST body +24 (slot +0xD4). Soft limit 999,999: the editor asks/refuses above it, but this limit is NOT verified from the code
  (I could not locate the game's gold writer; the event names are `BMGetMoney`/`BMSetMoney`). Treat it as the known in-game maximum.
- **Convoy**: SOKO, 200 x `u16 item id (1-based), u8 uses, u8 flags`. The game leaves gaps, so Jorge adds to the first free slot and a removal
  leaves a gap. Item data from FE8Data.bin item records (96 B from 0x9CB4): +12 kind string (sword, lance, axe, bow, flame, thunder, wind, knife, rod,
  acc, item, fang), **+66 maximum uses** (Iron Sword 46, Killing Edge 20, Elfire 30, Elixir 3, Coin 1; no saved item exceeds it).
  Rules: uses 1..max, no equipped flag (0x80) in the convoy, laguz weapons (kind `fang`) flagged because no convoy contains one, convoy full at 200.
  Item flag bits seen on units' inventory items other than 0x80 (0x02, 0x40, 0x83, 0xC0, 6 of 610 items) are not decoded; edits keep a convoy
  item's existing flag byte and new items get 0.
- Window: tab **Gold & Convoy** (gold field + Set gold; convoy table with filter, Add item... picker with search and default uses, Change uses..., Remove),
  new **Changes** tab holds the session log (moved out of Supports). Rule-breaking requests ask first. The Save tab shows "edited: checksum recalculated
  when you save" for touched slots.
- CLI: `./jorge gold IN [SLOT]`, `./jorge gold IN OUT SLOT VALUE [--force]`, `./jorge convoy IN [SLOT]`, `./jorge convoy add|uses|remove IN OUT SLOT ...`.
- Tests: `tests/gui_smoke.py` now also covers gold (declined and applied), convoy add/uses/remove/laguz-weapon refusal, save and CLI read-back.

### Correction (2026-12-01, found by the author's in-game test of Jill - Mist): support tables have placeholder entries
**Bug:** I parsed each support table until the first null partner pointer and dropped everything after it. In FE8Data.bin a table is a header
(owner PID_ pointer, `00 00 00 n`, n = number of entries) followed by exactly n 8-byte entries, tables back to back. An entry with a **null
partner pointer (thresholds 0/1/2) is an empty placeholder that still owns counter slot k**. 35 of the 41 tables contain placeholders.
Mist: Titania, Boyd, Rolf, -, Jill, Mordecai, -, -. Jill: Mist, -, Haar, Lethe, -. Ike: Tiamat, Soren, Oscar, Lethe, Elincia, Reyson, Lay, -.
`gci.load_supports()` now follows the header counts; `supports.partner_rows` hides placeholders but keeps their slot numbers.
**Effect on the author's test:** Jill's side was edited (Mist is Jill's slot 0) but Mist's side was not, because the old parser never saw Jill in Mist's
table (Jill is Mist's slot 4). In game Jill's list showed "Mist A" in green (waiting conversation, offered) while Mist's list still showed Jill B.
The file also contained the author's own resets of Mist-Titania and Mist-Boyd to 0 (that is why Titania and Boyd showed "-" on Mist's screen).
**Corrected facts (re-verified on all 8 slots):** every pair is mirrored (688 checks, 0 unequal, 0 one-sided); no unit exceeds 5 levels.
**Deployment rule refined:** a pair's counter = chapters both were deployed + one point per conversation seen (levels reached). Across 263 save-to-save
transitions no pair rose by more than chapters elapsed + levels gained; the single case that exceeded chapters alone (Stefan-Mordecai 2 -> 3 in
zero chapters) is a conversation seen at the Base. So the chapters needed for rank C / B / A are **(c, b-1, a-2)**, not (c+1, b+1, a+1).
`supports.chapter_points(n, c, b, a) = n - level` is what the editor compares with the chapters completed.
**What the Base support screen shows (code + the author's screenshots):** partners sorted by rank level descending, then by points descending (comparator
0x80181ef0, helpers 0x80036f5c level / 0x80036fc4 points); no rank shows "-"; unrecruited partners "???". The letter is drawn from the same level
(counter > threshold): C, B, A, and **only rank A is drawn in colour 19 (green)**. A waiting conversation is NOT marked in that list.
(An earlier note here said green meant "conversation waiting and offered"; that was wrong. Jill's green "Mist A" in the author's screenshot means counter > 7,
i.e. the conversation had already been had: the game then raised Jill's counter 7 -> 8 and Mist's 5 -> 6, leaving Mist's side at B because the old
tool had not set it. the author to confirm they watched it.)
**"Conv left" = 5 - (sum of earned levels)**, from the code: 0x80181810 calls 0x80036a24 (level sum) and `subfic r0,r3,5` feeds the label
`MESS_YELL_NOKORI` ("Conv left"). The sum counts only earned levels (counter > C, > B, > A = 1, 2, 3; placeholders skipped), so **a waiting
conversation (counter == threshold) does NOT count against the cap**. The same sum gates (a) offering a conversation (0x80036b20: both units < 5) and
(b) point gain at chapter end (0x80015234: both units < 5). Consequences: a unit at 4 can have several conversations waiting and offered at once, viewing
one brings it to 5 and the rest become blocked (counters stuck at their thresholds); the cap is on total levels (C=1, B=2, A=3), not on the number of
supports. the author's screens fit: Mist 5-4 = 1; Jill (Mist A 3 + Lethe B 2) 5-5 = 0. The earlier guess "5 - levels - waiting" was wrong.
Other messages in the support flow (for reference): MH_YELL_NOYELL_NG "no units with whom you can have a support conversation", MH_YELL_NOREL_NG
"haven't built enough trust to move to the next support level", MH_YELL_MAXYELL_NG "already at maximum".
Regression tests: `python3 -I tests/test_core.py` (tables, mirroring, cap, Jill-Mist touching both units) and `tests/gui_smoke.py`.

### Window bug fixed (2026-12-01): wrong partner after a placeholder
`on_partner_select` used the tree row id (the partner's table slot k) as an index into the list of partner rows. Placeholders are hidden but keep
their slot number, so for Mist clicking Jill (slot 4) selected Mordecai (list position 4) and clicking Mordecai (slot 5) raised an out-of-range
error. The edit panel therefore targeted the wrong pair: the author's "Jill - Mist to a waiting A conversation" request was actually planned as
Mist - Mordecai, which correctly warned ("a waiting A conversation counts the levels below it": Mordecai C -> B would take Mist to 5). Rows are now
looked up by slot number. Regression test in `tests/gui_smoke.py` clicks Rolf/Jill/Mordecai and replays Mist-Titania waiting C then Jill-Mist
waiting A (passes with no warning, both units' counters set). Edits do count immediately: `Session.view` shares the working bytes, so a second plan
sees the first edit (Mist showed 4/5 right after the Titania change).
Retest file from the original save with exactly those two edits: `work/edit_tests/retest/two-step/01-GFEE-FIREEMBLEM8J.gci`.

### Full units are called out (2026-12-01, the author's suggestion)
A unit at 5 of 5 rank levels gains no points at chapter end and is offered no conversations (0x80015234 / 0x80036b20 both need < 5 for both
units), so every pair involving it cannot grow unless the pair is already rank A. `partner_rows` now sets `row["full"]` (names of full units) and
`why` = "cannot grow: Mist has 5 of 5 rank levels" for such rows (waiting conversations keep their own "blocked" message). The window shows it in the
partner table status (brown), marks full units "full" in the unit list, and the CLI `supports list` appends the same note. Test: `tests/test_core.py` step 5.

## Conversation versions and the event scripts (2026-12-01, the author's question about Jill - Mist A)
**Format** (`tools/cmb.py`, based on StanHash's FE9 notes): `disc/files/Scripts/*.cmb` are little-endian: `+0x24` string pool (Shift-JIS), `+0x28`
zero-terminated array of SceneInfo offsets (ident string, code, kind, args, vars). Code is a big-endian-operand stack machine; only `call.ext`
(pool offset of a function name + arg count) reaches the game. `./tools/cmb.py list|dis|find FILE`. 107 scenes in startup.cmb; the support events are
anonymous scenes of kind 13.
**Which version of a support conversation plays** (scenes 66-70 of startup.cmb; every other support conversation has a single text key `MYELL_<A>_<B>_<rank>` in `Mess/yell.m`):
| Conversation | Rule (from the bytecode) | Messages |
|---|---|---|
| Jill - Mist A | `BMGetChapter() <= 21` -> version a, else b | `..._A_a_1`, FadeWait, `..._A_a_2`; or `..._A_b_1`, FadeWait, `..._A_b_2` |
| Mist - Titania C | `BMGetChapter() <= 18` -> a, else b | `MYELL_MIST_TIAMAT_C_a / _b` |
| Makarov - Stella C and A | Marcia alive (`UnitCheckLiveByPID(PID_MARCIA)`) -> a, else b | `..._C_a/_b`, `..._A_a/_b` |
| Sothe - Topuck A | Muarim alive (`PID_MWARIM`) -> a, else b | `MYELL_SOTHE_TOPUCK_A_a / _b` |
`BMGetChapter` (0x800BCAFC) reads BM+16, the same byte as Jorge's "chapter" (BMST body +16 / slot header +0x64), so in the author's save (chapter 21,
"Chapter 20 Base") Jill - Mist A plays version a and Mist - Titania C plays version b. Jill - Mist A is ONE conversation in two scenes (part 1, fade, part 2):
`a_1` and `b_1` are near-identical text, `a_2` and `b_2` differ, so "seeing both" is the two parts, not two conversations. After the conversation the counter
is above the A threshold, so it cannot trigger again. Nothing in the script checks flags beyond chapter / unit-alive. The version is NOT stored in the save;
changing the chapter byte would change it, but that also changes story state, so Jorge does not offer it.
Jorge shows "version a/b" in the partner status, in the edit hint (with the rule), and in `supports list` (`[plays version a]`). Tests: `tests/test_core.py` step 6.

## Bonus EXP (Jorge v0.3.0, 2026-12-01)
The army-wide **Bonus EXP pool = BM+28 = BMST body +28, a big-endian u32** (right after gold at +24). Evidence: the Base's Bonus EXP award routine
(0x801bcd04..0x801bcd2c) does `lwz r28,28(BM)`, subtracts the points handed out, `stw r0,28(BM)`; the "not enough Bonus Exp remaining" check
(0x801bd6dc) compares BM+28 with the requested amount; the UI reads it at 15 sites. Game texts: `MH_BEXP` "Distribute bonus experience points",
`MESS_EDU_EXP_HELP01` "Add up to 100 experience points at a time", `MESS_REPO_SCORE` "Bonus Exp" on the chapter report. the author's saves hold 24 in chapters
18-21 and 0 at chapter 15 (to be confirmed against the Base menu). I did not find the code that adds to the pool at chapter end, and no limit:
Jorge warns above 99,999 (UNVERIFIED, display assumption). Tools: window row under Gold, `./jorge bonus IN [SLOT]`, `./jorge bonus IN OUT SLOT VALUE [--force]`.

## Classes: what a save edit can and cannot do (findings; built in Jorge v0.4.0, see the next section)
- The save stores only a class id (u16 at unit record +2, 1-based into the 115 class records of FE8Data.bin). Class *definitions* (base stats, caps, skills,
  weapon ranks, promotion links, animation ids) live in FE8Data.bin on the disc. So any of the 115 EXISTING classes can be assigned by a save edit with no ROM
  patch; NEW or changed classes need a modified FE8Data.bin (patched disc image).
- A real class change touches more than the id. Ike's promotion (slot 0x2000 vs 0xA000): class id, level 20 -> 1, exp 255 -> 98, current HP, growth-carry
  array halved, skill bits (`eventcc` removed; `higher` and Aether added), inventory, weapon exp, a few bytes of the 98-111 struct. His stat gains (bytes 26-33)
  were untouched: displayed stats follow from person base + NEW class base + gains.
- Class skills are stored per unit: in 245 of 245 records every skill the class record lists is present in the unit's own skill bits (person skills: 240 of 245).
  So a naive id swap leaves stale class skills; an editor must emulate the game's change-class routine (promotion code around 0x8003d3ac, weapon-exp minimums
  per class, skills). Gender variants exist as separate classes (names ending /F), and animation ids (AID_) come from class and person records, so some
  combinations may lack models; untested.

## Stats, class change, growth rates (Jorge v0.4.0, 2026-12-01; the growth EDITING and the patched-disc writer were dropped again in v0.5.0, growth rates are only displayed)
Code: `tools/units.py` (stats + class change + CLI `jorge stats|class`), `tools/growths.py` (growth rates + patched disc copy, CLI `jorge growths`),
window: Units tab ("Edit stats and class", "Growth rates"), class picker dialog. Tests: `tests/test_units.py` (28,175 unit x class combinations,
Ike's real promotion replayed, patched-disc round trip), plus the window flows in `tests/gui_smoke.py`.

**Stats.** Displayed = person base + class base + gain, gains = unit record bytes 26..33 as SIGNED bytes, HP current = byte 23. Jorge asks for the eight
displayed totals, stores `gain = target - person base - class base` (must fit -128..127), warns above the class cap (class record +76..83; the game
clamps totals to it, routine 0x8003712c) and refuses totals below 0. A changed maximum HP moves current HP (full-health unit: follows the maximum, else min).
Class caps and bases differ between male and female records: 16 of 34 pairs differ. So gender IS a mechanic, through separate `/F` class records
(e.g. PALADIN_S 60/26/20/26/27/40/27/25 vs PALADIN_S/F 60/25/20/26/27/40/27/26) and 7 female-only classes (Pegasus Knight, Falcon Knight, ...).
Skill 1 `female` is set exactly on the units whose class is a `/F` record (32/32 in the test save).

**Class change** (any of the 115 existing classes, no ROM patch). Modelled on the promotion routine 0x8003d2c4: skills = (skills & ~old class skills)
| new class skills; no Shove -> Smite cleared; weapon exp[i] = max(exp[i], class minimum from the class rank string: E 1, D 31, C 71, B 121, A 181,
S 251, `*`/`-` 0); promotion flavour (optional): level 1, exp 0, growth-carry bytes 34..41 halved, flag 0x40000 in the word at bytes 15..18 cleared.
Verified by replaying Ike's real Ranger lv 20 -> Lord promotion (slot 0x2000 -> 0xA000): class id, level, current HP, halved carry array, stat gains
and the skill change (+higher, -eventcc) all match byte for byte. His real record also gained Aether, which a story event grants, not the class.
Jorge then clamps every total into the NEW class's 0..cap by adjusting the stored gains (what the game's stat routine does when it displays them).
New finding: **Shove is not a class skill.** Unit-creation code 0x8001a964 sets skill 68 (Shove) exactly when the unit lacks skill 3 `twice`
(mounted/flying); 245 of 245 records obey "twice <=> no Shove", and Smite (69) never appears without Shove (0x8003d388). The game's own change-class
only ORs class skills, so Jorge re-applies the rule (Cleric -> Pegasus Knight: -Shove +twice +fly). A skill it clears (Smite) is not restored if the unit
later gets Shove back (we do not know which persons own Smite).
Class table facts: records 100 B from 0x6FC4; many display names repeat (10 "Paladin" records = S/L/A/B starting-rank sets, x male/female, plus
TIAMAT/F and UNUSED0/F), so the picker shows the game id and starting ranks; the game's own text is shortened ("Pegasus Kn"); some classes are
story-only (King Daein, Princess Crimea).
**Looks/models (UNVERIFIED in game).** Model and animation folders are per class (`zu/`, `ymu/`; class record +44 race string, +48 body string, +56 AID_
animation id). Some PERSON records also carry their own animation ids (+44 AID_, +48 AID_ promoted: Ike AID_LORD/AID_LORD2, Jill AID_DRAGON_JI; Mist,
Titania have none), so a story character probably keeps a personal battle animation under any class, while a generic-body character takes the new class's
body. I did not find the code that picks between the two. Portraits stay the character's. Races (human vs laguz) do not mix: Jorge warns.

**Growth rates** are NOT in the save. Level-up (0x80034130) reads the person record's rates (+69..76 of the 84-byte record at 0x2C + 84 k): for each
stat, while g >= 100 (at most twice) subtract 100 and award a certain +1, then roll the remainder as a percentage (skill 75 = roll twice, either hit counts);
the counters go to unit+727..734. So 0..99 is a chance, each full 100 a guaranteed point, byte range 0..255. Jorge edits them in the game's data: it writes a
patched COPY of the user's own disc image (same size; `growths.write_patched_game` copies, patches FE8Data.bin in place at its FST offset, then
re-reads and proves that only the intended bytes differ; a test changing two persons differed in exactly the 10 growth bytes and nothing else).
Folder sources get a folder holding only the patched FE8Data.bin. The original disc and the save are never touched; saves work with either disc.
UNTESTED in game: that the patched disc boots in Dolphin and that the new rates show up in level-ups.

Bonus EXP check pending from the author (expects 24 in the Base menu of the top save). Still untested in game: gold/Bonus limits, class change, stat edits,
growth patch, support edits beyond Jill-Mist A.

## Level-up simulation, skills, items, pictures (Jorge v0.5.0, 2026-12-01)
Code: `tools/levelup.py`, `tools/units.py` (skills + inventory + level), `tools/tpl.py` + `tools/assets.py` (pictures), `jorge_app/unitview.py` (Units tab), `jorge_app/pics.py`.
Tests: `tests/test_units.py`, `tests/test_assets.py`, `tests/gui_smoke.py`, `tests/test_core.py`; they use fixed copies of the author's saves in `tests/fixtures/`
(`save-2026-12-01-old.gci` = the original, `...-new.gci` = the later one with real in-game promotions), so the live `realsave/` file may change freely.

**Level-up (0x80034130, called from AddExp 0x800351fc).** A unit gains a level at 100 exp. The roll per stat: growth g = person record +69..76; while g >= 100 (at most
twice) subtract 100 and award +1 for certain; then roll the remainder (+1 when RN(100) < g); a unit with skill 75 Blossom rolls again if the first roll failed. The
class cap rule (0x80034644..): gain = cap - current total when gain + current >= cap (negative when the stat is above its cap: the game pulls it down). Level 21 (units that
may promote reach it) only sets flag 0x40000 at unit+416 and rolls nothing, so stat gains stop at level 20. Promotion is allowed from level 10 (cap check 0x8003d13c:
exp cap 1900, or 2000 when the class has a promotion link and level >= 10; `higher`, `animalize`, `eventcc` units never get the extra level). The generator RN(100) is
0x8000ce68: three u16 words s0 s1 s2, `new0 = (((s1<<11)+(s0>>5)) & 0xFFFF) ^ s2'` with `s2' = ((s2<<1)&0xFFFE) | (s1>>15)`, state = (new0, s0, s1), result = new0*100>>16;
the hit test is result < n (checked against the instruction sequence for n in 0..255). The other RNG 0x8000cee4 belongs to enemy auto-levelling (class +84..91 per level). CORRECTION 2026-12-02: the extra growth read at level up is NOT an item with inventory flag 0x40 (misread rotate/mask). 0x80037c20 returns the EQUIPPED ACCESSORY (flag 0x80 in the item group), whose growth modifiers (item record +85..92, the Bands, Knight Ward Spd +30) are added to the growths. Simulated since Jorge 0.6.1.
Evidence it matches: Tormod's gains between the two saves (Mage level 7 -> 20 = 13 level-ups, done in the game through Bonus EXP) are (7,3,5,6,7,5,4,7) against averages
(6.5,2.6,5.9,5.2,5.9,4.6,3.3,5.9); Rhys's (3,0,2,3,0,2,1,1) over 4 levels. The old belief that a promotion adds stat gains was wrong: those were ordinary level-ups.
The promotion row lists the promoted class's stats minus the old ones (the class base change), as the game's promotion screen does (0x80034864 shows the same differences).
Jorge: Units > Simulate level-up (promote at level N, stop at level M, optional seed, "Apply this result to the unit" = class change + stats + level).

**Promotion weapon choice.** A '*' in a class's 9-character rank string (sword lance axe bow fire thunder wind staff KNIFE) is an extra weapon type the PLAYER picks on the promotion
screen (state machine at 0x801edd54, jump table 0x802aa7ac): it sets one skill, sword 36 eqsw, lance 37 eqla, axe 38 eqax, bow 39 eqbw, staff 40 eqrd, knife 34 Knife, and the
type gets weapon exp >= 1. Paladin classes star three of sword/lance/axe/bow (the fourth is the main type), Sage and Sage/F star Staff and Knife. Real choices in the saves:
Oscar Bow, Soren Staff, Tormod Knife. **That is why Tormod's Knife is in his list: it is not a Sage skill, it is his promotion choice** (Calill is a Sage_S, the variant that
has Knife in the class itself). Replaying Tormod's and Rhys's real promotions with `plan_class_change(promote=True, star=...)` gives the same skill bytes, weapon exp and carry.

**Skills.** Record 40 B at 0xE398: +0 SID_, +8 MSID_ (name), +12 help key `Mess_Help_skill_*`, +16 `Mess_Help2_skill_*`, +20 EID_ (only Aether), +24 index, +25 icon number
(0 = none), +26 capacity cost, +27/+28 flags. 98 skills: 39 equippable (cost and icon: Paragon .. Flare, the scroll skills), 7 abilities (icon, cost 0: Discipline, Knife, Lumina,
Steal, Insight, Vigilance, Mantle), 52 internal (no icon: hero, female, higher, twice, fly, boss, eventcc ...). Where a unit's skills come from: the class record's SID list
(Thief/Assassin Knife+Steal, Bishop Lumina), the person record (Wrath, Celerity, hero), the rules (female <=> /F class, Shove <=> no twice), and "added" (scroll skills equipped
at the Base, promotion weapon choices, story events like Aether). Capacity = sum of costs <= class record +64. Skill icons: window/icon.tpl second sheet (1024x96, 32x32), index = +25.
Jorge: Units > Skills (give/remove, capacity, warnings for over capacity, Smite without Shove, class-granted skills, internal flags; `./jorge skills`).

**Inventory.** 8 slots of (u16 item, u8 uses, u8 flags) at record bytes 58..89, but slots 0-3 hold weapons/staves (kinds sword..rod, fang, knife) and 4-7 items and accessories
(kinds item, acc); each group is gap-free in all 491 records. Flags seen: 0x80 equipped, 0x40 (Red Gem; with 0x80 on Killer Axe/Laguz Bow), 0x02, 0x83 (unknown). Jorge adds to the
right group, removes by moving the group up, and keeps flags; new items get flag 0.

**Pictures (all decoded at run time from the user's disc, never stored).** `.cms`/`.cmp` = LZ10-compressed TPL; textures use all GC formats (I4/I8/IA4/IA8/RGB565/RGB5A3/RGBA32/C4/C8/C14X2/CMPR;
the game's files only use C8 here). `window/icon.tpl`: sheet 0 = 768x216 of 24x24 icons, an item's icon is slot 96 + byte +73 of its item record (= its index for items 1..187);
sheet 1 = skill emblems. `Face/<FID>.cms`, FID from person record +16: image 0 bust 192x128 with blank eye/mouth holes, last image 64x64 finished portrait (332 of 340 persons have
one). `Face/L_<FID>.cms` (128 persons): 232x296 large portrait, 6 mouth pieces 24x32 then 6 eye pieces 16x16; `Face/facedata.bin` has a 32-byte record per file: u32 pointer-0x20
to the file name at +0x10, then left eye, right eye, mouth positions as u16 pairs (Jorge: 87,96 / 108,96 / 96,119; right eye = mirrored piece). **Jorge the blacksmith is the `ANTIQUE`
face** (blond ponytail, green vest; "The name's Jorge. I buy things" in Mess/c09.m, speaker `$FCL_ANTIQUE`). `WEAPON` is Daniel the craftsman.

## Forge (Jorge v0.6.0, 2026-12-02)
Code: `tools/forge.py` (rules, price, FWEP table, CLI `./jorge forge list|price|show`), `jorge_app/forgeview.py` (Forge tab), tests `tests/test_forge.py` + window flows.

**Offer.** `shop/shopitem_{n,h,m}.bin`, symbols `FSHOP_ITEMS_C00..C31` (also ISHOP_/WSHOP_ per chapter): 5 weapon types (sword, lance, axe, bow, magic) x 9 variants
(MDV_IRN SLM STL SLV HND FI TH WD LIT = Iron Slim Steel Silver Throw Fire Thunder Wind Light), each (IID pointer, MDV pointer), empty = no pointer. Union = 20
weapons: 4 swords, 5 lances (Javelin), 4 axes (Hand Axe), 3 bows, Fire/Thunder/Wind/Light. The master table is also in the DOL at 0x80276354. The file is chosen
by BM+166 (0 or 3 -> n, 1 -> h, 2 -> m, 0x8016a048); which US difficulty name is which value is NOT confirmed.

**Strength.** Four signed levels; the forge screen sets limits at 0x80134024: max (+5, +5, +3, +5), min (-5, -5, -3, -5) for Might, Hit, Crit, Weight. Item
getters (item flag low 6 bits -> FWEP entry): Might = base + n (min 1, 0x8001d500), Hit = base + 5n (min 1, 0x8001d47c), Crit = base + 3n (min 0, 0x8001d3fc),
Weight = base - n (min 1, 0x8001d37c). Item record fields: price per use u16 +64, uses +66, Might +67, Hit +68, Weight +69, Crit +70.

**Price.** price per use x uses, plus (0x8001c284, single precision, constants 0.0 / 2.5) 2.5 x sum over changed values of uses x price per use x |(B+d)^2 - B^2| / B^2
with (B, d) = (Might, n), (Hit, 5n), (Crit+10, 3n), (23-Weight, n). Negative levels also cost (absolute value). Caller 0x801b15f4 adds it to the item price.
NOT compared with a price shown in game yet: maximum Iron Lance should read 5,804.

**Storage.** FWEP section body: 48 x 24 bytes: +0 u8 in use, +1 name (NUL terminated, Jorge allows 14 ASCII), +16 s8 x4 levels, +20 RGBA. An item uses entry
(flag & 0x3F) - 1; 0x80 stays "equipped". Real example in the 2026-12-01 saves: Jill's Iron Lance -> 'Harbinger', +5/+5/+3/+5, colour #606060 (all at maximum,
which fits the limits). Unused entries keep stale text ("arbinger") after the first two bytes. Jorge's "Add to convoy" writes a free entry, a convoy item
(full uses, flags = entry + 1) and optionally subtracts the gold; the game's own "one forge per Base visit" flag is not touched. UNTESTED in game.
The forged name is shown in the convoy and unit item lists.

Update 2026-12-02: the author's newer save holds a second forged weapon, 'Northwind' (Jill's Steel Lance), again +5/+5/+3/+5, and the forge FWEP/flag layout reads it
cleanly. Jorge's formula predicts 8,892 gold for it; asked the author what the forge charged. The same save has a suspend slot (0x20000, type 1, no SOKO where a normal
slot has it) that Jorge reports as "suspend data, not editable".
the author, 2026-12-02: the forge gold "seems right"; no exact figure to reproduce, so 5,804 / 8,892 are not confirmed to the coin.

## Item, skill and flag reference (2026-12-02, the author's request) — `docs/`
`docs/{README,items,skills,flags}.md`, generated by `tools/gendocs.py` (disc data + hand-written behaviour text with code addresses).
Reference for people only; Jorge does not read it; holds disc data, so never ship it. Nothing in it is confirmed in game.
Facts learned on the way that matter for Jorge later:
- Item record: +12 kind, +16 attack type (magic vs physical), +20 rank, +24..44 tags -> 64 flag bits (parser 0x8001de1c), +48/52 effectiveness,
  +74 weapon exp per use, +75..82 stat bonus while equipped, +83 Mov, +84 Build, +85..92 growth modifiers, +93 colour index.
- Unit record bytes: 4 army, 8 squad number, 19..22 status timers, 24 permanent Build bonus (Statue Frag), 25 permanent Move bonus (Boots).
- Skill record +27/+28 and pointers +32/+36: required scroll items / allowed persons or classes (0x801058c4) -> Jorge's skills editor could
  enforce these.
- Fixed growth mode (0x8014da68) accumulates fractions from unit growths + enemy class + weapon used + accessory (0x800351fc).

## Jorge 0.6.1 (2026-12-02)
- Level-up roll adds the worn accessory's growth modifiers (`units.accessory_of` = first of item slots 5-8 with flag 0x80, as 0x80037c20);
  shown under the growth rates ("worn +30") and named on the level-up page. Random growth mode only; fixed mode still not simulated.
  Test case: Astrid's Knight Ward (Spd +30) in fixture slot 0x1a000. Items Jorge adds are unequipped, so they count only once equipped in game.
- the author's bug: a quick double click on a skill-table heading toggled the selected skill (`<Double-1>` bound to the whole table). Same flaw
  in convoy (opened uses dialog), save slots (switched slot), item picker and class picker (confirmed the dialog). Fix in
  `jorge_app/tables.py`: `on_row_double_click` (rows only) and `sortable` (every table sorts from its headings: ascending, descending, back
  to the original order; blanks last; forge list sorts inside its groups). New tables must use both and call `tree.sorter.refilled()` after
  refilling.
- Stats page buttons moved under the numbers (they ran off a 1220 px window).

## Moving between chapters (2026-12-02, the author's question: rewind with Jill recruited)
Tools: `tools/chapter.py list|show|set`, `tools/joins.py` (per-chapter joins from scripts + map lists), `tools/dispos.py` (zmap/*/dispos.cmp:
'pack' -> per-difficulty archives; entry = 16 string ptrs, 12 B, 4 ptrs, 16 B, aligned; tail[2:4] x,y, tail[5] force, tail[6] flags,
flag 0x8 = may create). Doc: docs/chapters.md. Tests: tests/test_chapter.py. First worked in game 2026-12-04 (see "Resume types").
- Chapter table: FE8Data symbol ChapterData, count 44, 96 B records from +4: +4 map folder, +8 script, +60 byte chapter number. Story
  entries 1..31 = Prologue..Endgame (MCT01..31). The save's BM+16 is this entry (displayed chapter = entry - 1 up to 27).
- Slot header +0x65 is the RESUME TYPE (switch at 0x80005f2c). +0x64 = chapter. CORRECTED 2026-12-04, see "Resume types" below: type 1 is
  the Base save, not "the start of a chapter".
- Unit record: byte 4 = force (0 deployed, 1 enemy, 2/3 other, 4 free, 5 reserve, 6 dead, 7 set aside), byte 5 = previous, 6 = next in that
  force's linked list (writer 0x8003ca94), 7 = rescue partner (inferred).
- Placement (0x80107468): existing unit reused when placed on the player side; NEW copy when placed on another side; force 6 never;
  `_mikata_` lists (0x8010764c): Ike's own spot, all others filled from the reserve list in order, regardless of the named PID.
  Join (0x80107294) skips existing. Only tutorial scripts call UnitsInitialize.
- Global script flags (G_...) survive; chapter-local ones are cleared on chapter init (0x800bded8, inferred).
- Join list from disc matches all 16 parsed fixture slots (except Leanne guest and mid-chapter arrivals).
- Test copies made from realsave slot 0xe000: work/chapter_tests/to-chapter-1 and to-chapter-12 (realsave untouched).

## Resume types, and why the first chapter move went black (Jorge 0.13.1, 2026-12-04, the author's report from the game)
the author moved a Ch.23 Base save to Ch.4 with the Chapter tab: it loaded, showed a convoy / preparations menu at once, and went black on
leaving. Their file differed from the original only in the two chapter bytes and the checksum, resume type still 1.
- Resume type = BM+84, written to slot header +0x65 by the save writer (0x801e1e9c) and stored in the BMST body at +84. Set by: chapter
  clear 4 (0x8002e244, 0x8002e3d0; the unit loop there also benches the army, 0x80016c58), Base menu save 1 (0x80169d3c), preparations
  screen 2 (0x801183e8), special story point 7 (0x800b6e54), new game 3 (0x801e1a18), suspend 8 (0x801e047c).
- Load: jump table 0x80283748 -> label in the GameController script at 0x802832fc. Type 4 -> label 10: chapter init, script Opening0, then
  Opening1 (if any), preparations / battle. Type 1 -> init, apply save again, labels 14 / 21: Opening1 (if BM+85 = 0), BM+85 := 1,
  BMapSallyProc (0x8028f814), Opening2. Opening0 never runs.
- Opening0 of C02..C31 calls MapLoad and AllUnitEscape (and, in several, Join). Opening1 exists in C09..C28, C30, C31 only (the Base,
  Ch.8 onward except Ch.27-2). So a type-1 save moved to Ch.1..Ch.7 or Ch.27-2 had no map at all; moved to a Base chapter it would have
  skipped that chapter's opening and its Joins.
- BM+85 = "map is set up" (set 0x801694a4, cleared 0x8014d68c). Label 14 skips Opening1 when it is set, and the save writers differ by it
  only in which armies they write.
- Fix (`chapter.plan`): chapter (BMST +16, header +0x64), resume 4 (BMST +84, header +0x65), BMST +85 = 0, checksum. Sources: type 1 or 4.
  `chapter.stranded` spots the broken saves; moving one to its own chapter repairs it. Test copy for the author:
  work/chapter_tests/ch4-start/ (from realsave/01-GFEE-FIREEMBLEM8J-2.gci slot 0x2000; differs from their black-screen file in the resume
  type only). Older copies in work/chapter_tests/to-chapter-{1,12} were made the old way: do not use them.
- CONFIRMED IN GAME 2026-12-04 (the author): the ch4-start copy "played through chapter 4 and 5 on that edited save just fine". So: Base save
  (Ch.23) -> resume type 4 -> Ch.4 starts, and the story carries on into Ch.5. NOT yet tried: a target with a Base (Ch.8+), moving
  forward, a type-4 source, the Repair button itself (it writes the same bytes). No export of the card after the run yet.

- OBSERVED IN GAME 2026-12-04 (the author, moved save, Ch.7): talking to the green Mia does not recruit her; she stays green. They said it is an
  observation, not something to fix. Likely cause, from code: the army already holds a Mia, so the map made a second one (placement
  0x80107468, other side); the talk script (C08 scene 22) calls UnitTransferToForceByPID("PID_WAYU", 0), and the lookup 0x80016bdc
  returns the first roster slot with that person, presumably the original. The forecast only looks for doubles in the target chapter, so
  it listed her as "early", not doubled. Seen while reading: a placement REUSES an own unit that is set aside (force 7, 0x80107538),
  whatever side the list is for (AllUnitEscape and Join handling of force 7 not checked).

- Follow-up sighting 2026-12-04 (the author): their own Mia (Swordmaster) appears in the unit list, and Next Unit flies the cursor far off the
  map (lower right) before snapping to the bottom-right valid tile. Fits the explanation: the talk moved the ORIGINAL from the bench into
  army 0 without placing her. Benched units are stored at parking positions below any map, y = 65, 69, 73 (Mia 9,65 in the ch4-start
  save; the Ch.7 map bmap08 is 26 x 22). Chapter clear benches army 0 again (0x80016c58), so it should not outlast the chapter.

- PROVED by the author's suspend of that battle (fixture save-2026-12-04-offmap.gci, Ch.7, turn 4): original Mia (roster 75) army 0 at 25,65,
  the same tile she had on the bench in the chapter-entry save; flags 0x20. The green copy is roster 159, army 2, at 20,13. Across 10
  suspends no other unit of a map army is outside its map.
- Jorge 0.13.3: such units are named on the Map tab ("Outside the map, so not drawn") with "Put on a tile..."; `units.off_map`, and
  `plan_move` from outside adds the deployed mark 0x400 to a unit of yours. Before this the Map tab silently left them out (the Units tab
  always listed them). CONFIRMED IN GAME 2026-12-04: the author put Mia back with it (tile 13,12, flags 0x420; they also changed the green copy's HP in the
  same edit) and reports "It worked".

- IN GAME 2026-12-04 (the author, Ch.8, own Ilyana deployed plus an enemy copy): Ike can start the talk with either. Talking to their own, with
  the prediction from C09 scene 21 (UnitTransferToForceByPID on PID_ELAICE; first roster match = theirs) given beforehand, the author: "Your
  predictions were correct" (scene plays, copy stays hostile, nobody stranded, second talk possibly gone). They then KILLED the enemy
  copy: their own Ilyana was unaffected after the battle.

- IN GAME 2026-12-04 (the author, Ch.12): an extra Jill; "She talked to me and turned blue, and I now have 2 Jill's". C13 scene 13 (turn event,
  flag G_ジル仲間条件) places a green Jill from bmap13_jill_c; scene 14 (talk, initiator PID_JILL, target PID_IKE) calls
  UnitTransferToForceByPID(PID_JILL, 0). The lookup takes the FIRST record of the person, and here the newcomer's (roster 19) lies
  before the author's own (23), so the newcomer turned blue: the opposite outcome to Mia and Ilyana, whose own records came first. Their saves:
  both Jills on the bench after Ch.12, both in the army in the Ch.13 suspend (Wyvern Rider 8, Wyvern Lord 19). Not to be fixed.
- Same Ch.13 suspend (turn 1): the author's own Astrid (roster 42) is in army 0 at the parking position 37,69, and a green Astrid (46) stands
  at 35,29 beside Ike, who has moved. Looks like the Mia case through C14 scene 36 (Ike talks to PID_STELLA); the author has not said.
  Jorge names her on the Map tab ("Put on a tile...").

## Jorge 0.6.2: Build, Weight and Move (2026-12-02, the author's screenshot of Kieran's promotion)
In-game screen: Paladin Lv 1, HP 36 +3, Str 17 +2, Mag 4 +2, Skill 15 +2, Cn 11 +1, Sp 17 +2, Lck 9, Def 16 +2, Res 8 +3, Mv 9 +1.
- Every change equals PALADIN_A minus SOCIALKNIGHT_A class base / build / move: the first in-game confirmation of Jorge's promotion row.
  (The saves hold Kieran at Axe Knight level 12; the screen is a later point of play: +23 stat points since, in line with his growths.)
- Getters: Move 0x8003a398 = class +62 + unit+426 (record byte 25) + 2 with Celerity (skill 14) + equipped weapon/accessory move, 0..20
  (0 under a stopping status, unit+420 bits). Weight 0x8003a1e0 = person modifier + class +61 + unit+425 (byte 24) + equipped build, <= 99.
  Build ("Cn") 0x8003a5b4 = person modifier + class +60 + unit+425 + equipped build, 0..99.
- Person modifiers: the parser 0x8001ac18 copies file bytes +59 / +60 (signed, record at 0x2C + 84 k) to runtime +27 / +28. Nonzero for many
  characters (Rolf -5, Mordecai +6, Janaff -4, Boyd -2, Stefan +2). Item record +83 move / +84 build: only Boots (move 2) and Statue Frag
  (build 2), which are used up (permanent gain in bytes 25 / 24); no equipment carries either.
- Fix: Jorge showed Mv and Wt straight from the class (Rolf's Wt read 11 instead of 6) and no Cn. `gci.body_stats` now mirrors the three
  getters; unit list and details show Cn / Mv / Wt, the class picker previews them, the level-up table has Cn and Mv columns with the
  change on the promotion row. Tests: test_units.py section 14, gui_smoke.py (Kieran).

## Which slots the game reads, and battle suspends (Jorge 0.7.0, 2026-12-02, the author: edit inventories mid-battle, enemies too)
Read from the code, not yet tried in game.
- **Card load (0x801e2620) keeps only some slots.** 4 KB slots: header byte +0x62 = save file (0..4); only the highest counter of each
  file survives, older copies get their magic zeroed in memory. 6 KB slots: only the higher counter of the two counts; if it is type 1
  there is no suspend. Selector 0x801e09b4 also needs a save file matching the suspend's +0x63. `gci.slot_roles` mirrors this;
  Jorge and `gci.py info` label every slot. **Editing an older copy has no effect in game.** Check against the load menu: the
  2026-12-02-suspend fixture should list exactly the saves stamped 23:27, 22:07, 20:54 (ch.27 entry) and 20:54 (ch.26 entry).
- **Suspend writer 0x801e047c** writes the same sections as a normal save (BMST, MDST, UNIP, SOKO, FWEP, T  T) into the older 6 KB slot:
  type 3, resume type 8, +0x62 = 0, +0x63 = owning file. Only the checksum guards it. Resuming then runs 0x801e0154: copy to the other
  slot, counter + 1, type 1, write the first 0x2000 bytes: the "used up" marker. So a suspend can be resumed once.
- UNIP in a suspend holds enemies and others too (49 units in the Endgame one). Generic units share a person id, so `supports.Save.rec`
  is now keyed by unit key (person id + n * 0x10000); `sv.person(key)`; look-alike names are numbered ("Soldier #3").
- Unit record bytes 13 / 14 = map x / y (Ike's chapter save matches bmap31_mikata's tile). In a suspend byte 23 is current HP.
- **Equip rules (0x800940b0, `units.wield_problem`)**: tag restrictions (staffs skip them), knife needs `Knife`, light magic `Lumina`,
  laguz weapons need a laguz (the code asks `lycanthrope` = transformed; untransformed laguz keep the flag), then weapon exp >= item
  rank, type listed by the class or opened by the eq-skill, capped at A unless promoted. All 600+ equipped items in the saves pass.
- The equipped weapon is always in slot 1 (438 of 438); staffs are never flagged. Jorge: Equip moves to slot 1; removing the weapon
  in hand takes up the next usable one; adding to an empty hand equips. Accessories are flagged in place. Other flag bits travel with
  the entry (0x40, seen on some enemy items, still undecoded).
- NOT traced: which weapon the enemy AI picks when it attacks.
- Join list gaps found by the new saves: Geoffrey joins during chapter-table entry 25 (Ch.24) through an unnamed UnitTransferToForce
  (in `joins.UNNAMED_JOINS`, which `chapter_events` appends, so every join list has it; until 0.14.2 only `expected_army` did, see
  "Chapter forecast failed from Ch.25 on"); Ena is placed by the Ch.28 map but absent from Endgame saves.
- Fixtures tests/fixtures/save-2026-12-02-suspend.gci (realsave 23:25, sha 7674095cd408b588) and save-2026-12-02-ch23.gci (the older
  chapter 23 suspend, with the chapter-moved slot 0xe000 blanked). Test: tests/test_suspend.py.

## Map tab, Unequip, turn state (Jorge 0.8.0, 2026-12-03, the author: top-down battle view; unequip an enemy)
Not yet tried in game.
- **Maps** (`tools/maps.py`): zmap/<map>/map.cmp -> pack -> map.bin (symbol archive): mapcapacity u16 w, h; panelindex w*h u16 row by row
  (x + w*y); uniquepanel 12 B = 4 x s16 corner heights (more negative = higher) + pointer to a Japanese terrain key; FE8Data
  `TerrainData`+4: 77 x (key, MT_ message id, movement data; data[8] = 0xFF blocks walking). All 58 maps on the disc load.
- A save names its map in BMST body +500; BMST +18 u16 = turn, +17 = army whose phase it is.
- **Unit flag word record bytes 15..18 (unit+416): low bit 0x01 = has acted** (selection test 0x8004dfd4, cleared by the "move again"
  routine 0x800281d8), 0x02 = carrying, 0x04 = being carried (rescue 0x8003ea84 / drop 0x8003ea24). Seen in a real suspend: the
  chapter 23 one (fixture save-2026-12-02-ch23.gci, turn 1) has exactly Boyd, Rolf and Lethe set.
- **End of every phase refreshes all armies** (0x8002e780, mode 3, in the E_TurnAToken step of E_BMapMain), so greying an enemy during
  the player phase would be undone before they act; Jorge offers the toggle only for the player's units.
- **Unarmed is a real state for a fight**: battle set-up 0x801a981c takes the flagged weapon slot or none; the after-battle re-equip
  (0x801a9af8) only runs if the unit had a weapon; the suspend load (0x801e379c) does not call the equip routines (static call graph).
  Auto-equip on gaining an item (0x80094c10) does. Which weapon the enemy AI picks on its turn is still not traced.
- UI: `jorge_app/mapview.py` (canvas, portraits, grey = moved, side panel), `jorge_app/inventory.py` (item list shared with the Units
  tab; Equip button turns into Unequip). Tile colours are Jorge's own, shaded by height (textures and moving units came in 0.9.0).

## Textured maps, moving and adding units, title-screen extras (Jorge 0.9.0, 2026-12-03)
Nothing here is tried in game yet.
### Map models (`tools/mapart.py`, needs numpy; format in its docstring)
All 58 maps' render lists parse (1,502 meshes, 0 failures); the final map's picture lines up with the tile grid (stairs, water,
fence, fountain, roofs). Tile = 5 world units. Object positions in `mapbuildinst` are signed tiles; the ground is just the first
object. Skeletons (.g) and animations (.ga) not applied; second texture coordinate set ignored (bmap15 shows a few pale patches
in the river that are probably two-texture water). Thin upright cards (trees, hedges) look sparse from straight above. Rendering
the 59 x 58 map at 32 px/tile takes about 5 s, on a second thread; nothing is written to disk.
### Moving and adding units (`units.plan_move / plan_deploy / plan_new_unit`)
- Positions live only in unit record bytes 13/14 (a carried unit shares its carrier's; moved with it).
- Class record +66 = movement type; terrain data[8 + type] = cost, 0xFF = cannot enter. Every unit of both saved battles stands on a
  legal tile. Wrong terrain asks first; occupied / outside tiles are refused.
- Loader (0x80016628): armies are rebuilt from record bytes 5/6 (roster number before / after, slot + 1); a unit with both 0 is
  appended to its army (and the army routine 0x80015718 fixes its bench flags). So a deployed or new unit needs no list head.
- Armies on the map: 0 blue, 1 red, 2 green ("Other"), 3 yellow ("Partner"; tutorial _G / _Y units, help text). No grey army.
- Unit record: 8 affiliation (GroupData; 1 yours, 2 Daein), 98..111 battle record, 122..136 AI (4 sequences + params), 137..140
  facing (hundredths of a degree) etc.
- A new unit = copy of any unit in the save: own roster slot after the last used one (UNIP grows by 141 bytes; later sections move
  down), links / battle record / supports cleared, HP full, AI and facing from a unit of the target army (else an enemy), `hero`
  skill removed outside the blue army, named characters ask first. Class changes use the normal class picker afterwards.
- Risk not checked: whether the game loads the model of any class on resume; scripts that look a character up by person.
### Title-screen extras (`tools/extras.py`, Extras tab)
SYSF block: slot +0x80 u16 flags, merged at card load from the newest slot. 0x01/02/04 finishing the game (0x801e3400; 0x01 shows
"Extras", 0x801d52d0); GBA link (0x801f5544) 0x08 Binding Blade code path (no US message), 0x10 Fire Emblem, 0x20 Sacred Stones;
bit n also opens trial map n+1 (0x801f7880); "Trial Maps" needs a chapter-32 save file (0x801dc070). "Unlock the GBA content" sets
0x31 in every slot. Debug menu "Turn on all Extra flags" (0x80132a64) sets 0x3F plus a 128-bit characters-met field at SYSF +48.
the author's saves: flags 0 (game not yet finished).

### The pictures were wrong on most maps (fixed in Jorge 0.13.4, 2026-12-04)
the author, on the Ch.13 suspend (bmap14, three ships): "in the map view, the texture view is off". The 0.9.0 check above (final map only)
missed all of this:
- **Turning.** The first two bytes of a `mapbuildinst` entry are the anchor tile: the model's own 0..5 square goes there and the model
  turns about the middle of that tile, 64 taking +x to south. Jorge had turned about the middle of the covered rectangle and the other
  way round: square objects at 64/192 came out half a turn wrong (wall runs broken on many maps), long ones tiles away (ships). Proof:
  all 1,393 quarter-turned objects wider than a tile both ways anchor on exactly the rectangle corner this rule predicts.
- **The ground buried scenery.** Ground models often lie above the tile heights in the files (bmap02 29 units: no house, fence or tree
  showed on Ch.1; bmap19 6; bmap06 about 5). Ground and water (`mapbuilddesc` flags 0xC0000000, plus waves) are now drawn first and
  never hide scenery. Why the game's heights differ is not understood. bmap31 (Endgame) has no ground flag and draws as before.
- **Ships.** Deck models lie 7.5 above the tile heights, over the chests: chests and objective squares are drawn on top. Masts and sails
  (`ship_p_*`) are drawn last at 18 % so the decks show.
Checked: before/after pictures of the most changed maps, the window on the author's suspend (every unit but two flyers on a ship tile),
`tests/test_mapart.py` (the old renderer shows only 121 of 167 ship tiles). Not compared with game screenshots. Chests and doors are drawn
from the map files, so ones already opened in a battle presumably still look closed.

## Health in the map view; first evidence from the game itself (Jorge 0.9.1, 2026-12-03)
- `units.plan_hp` / Map tab "Health" (Set, Full, Enter): record byte 23, 1..maximum, any unit on the map. No saved unit is ever above
  base + class + gain (1,680 records) and no equipment carries an HP bonus.
- **the author's card written 2026-12-03 01:33** (fixture save-2026-12-03-after-clear.gci, sha 063cd1c078e6c926):
  - slot 0x20000 is a type-1 marker (counter 155) with CRC 858f75a8 = the suspend of the file Jorge wrote at 23:58 (Bishop item edit):
    **the game accepted and resumed an edited suspend**, and consumption works as read from 0x801e0154.
  - They then finished the game: a chapter byte 32 save in 0xe000, and the system flags at slot +0x80 are 0x07, the three
    finish-the-game bits predicted from 0x801e3400. GBA bits (0x30) not set.
  - Live suspend: trial map 3 "Strange Turn" (chapter byte 93; map trial_03, turn 13). Trial maps use chapter bytes 91..96.
- Not confirmed from this: what they saw on screen (whether the changed items appeared).

## Fallen units brought back were invisible (Jorge 0.9.2, 2026-12-03, the author's report from the game)
- Symptom (in game): the revived units were in the unit list and X cycled to them, but no figure on the map and nothing to interact with.
- Cause: `plan_deploy` cleared the army and bench bits but left **0x01000000 (defeated, set at 0 HP by 0x801a9af8)** and 0x8000 (died,
  0x8003e8dc). The battle builds an invisible figure for any unit with a bit of **0x010000DC** (0x80183b5c / 0x80183be4); the unit list
  and X walk the army list and ignore it. A fallen unit's flag word was 0x01008408 (3 of 3), a deployed one's is 0x400.
- Fix: bringing a unit in clears all of 0x010000DC and 0x8000. `plan_unhide` repairs a unit already brought back; the Map tab names
  them, draws them dashed with "!", and the wide button reads "Make visible in game". Byte 110 of the record (unit+564, 93 for these
  three) is left alone.
- Bit 0x40 alone also hides: some enemies in the chapter 15 suspend carry it (drawn dashed, not treated as a fault).
- Fixture tests/fixtures/save-2026-12-03-fallen-brought-back.gci (the file the author wrote at 01:37; also has all six extras flags).
- Card written 2026-12-03 01:47 (fixture save-2026-12-03-brought-back-turn17.gci): the game had resumed the 01:37 edited file (marker
  CRC a868c709) and been played from turn 13 to 17. **Characters brought in from the bench with Jorge worked in game** (acted, took
  damage; two of them later fell); only the three revived fallen stayed invisible. Invisible units block nobody, so `plan_unhide`
  moves one to the nearest free tile if its own has been taken.

## Chapter tab, chapter names, army limits (Jorge 0.10.0, 2026-12-03)
- Chapter tab (`jorge_app/chapterview.py` over `tools/chapter.py`): says whether the open slot can be moved (slot role "save", type 2,
  resume byte 1 or, since 0.13.1, 4), offers to open one that can, shows the forecast (second copies, missing, early,
  starting places, army) and asks before moving. First worked in game with 0.13.1 (see "Resume types"). Slot list uses the game's chapter names; `./jorge chapter` CLI.
- How many units fit (from code, untried): 159 roster places shared by all armies (dead computer units free theirs, your fallen keep
  theirs); a 0x4000 between-chapters slot holds 90 unit records, a 0x6000 suspend 149. The save writer has no bounds check (0x8017a5c4
  etc.), so more would likely spoil the save; unit creation (0x80107294, 0x80107468, 0x8010764c) takes the free-list head without a
  null test, so running out would likely crash. Chapter 17 hard places about 132 computer units over all waves (upper bound). the author's
  finished army: 43. Jorge refuses a 91st character, warns below 30 free places, and the Add unit dialog shows the counts.

## The laguz transformation gauge (Jorge 0.11.0, 2026-12-03, the author's request)
- Record byte 11 (unit +412), 0..20; non-zero only on laguz. Skill 8 animalize = has a gauge, 9 lycanthrope = in beast form (carried
  by the beast-form classes), 10 fixedbeast = always beast, gauge ignored (getter 0x8003c114 returns 20).
- Turn start of the unit's side (E_TurnToken step 0x800ae0d4 -> 0x8003bf5c): +4 human form, -3 beast form. After a fight the unit
  survives (0x8003c038): +2 / -1. A move ending at <=0 or >=20 clamps and changes the form (0x8003be50: class <-> counterpart, class
  skills swapped, gauge 20 on becoming beast, 0 on reverting). Carried units are skipped.
- A worn Demi Band (item 185 CHANGERING, only item tagged JH) stops both moves (0x80091d74); flag word bit 0x00800000 is the game's
  note of it (0x80091cd8), and events compare it with the worn item to revert a unit that lost the band (0x80072624).
- Chapter set-up (0x8002df8c) reverts your units and sets the gauge anew, so Jorge edits it in battle suspends only.
- **In-game evidence**: Nasir 12 (beast) at turn 13 -> 0 (human) at turn 17 (the brought-back fixtures). the author's Ch.1 cards of
  2026-12-03: (02:13/02:17, not kept) Ike made BLACKDRAGON with gauge 0 was DRAGON_B with gauge 8 by turn 3; (02:26,
  fixture save-2026-12-03-dragon-ike-turn5.gci) DRAGON_B gauge 8 at turn 3 (slot 0x20000) was BLACKDRAGON gauge 19 at turn 5, i.e.
  filled to 20, transformed by itself, one fight. 02:29 (fixture -dragon-ike-red.gci, written by Jorge) has Ike as DRAGON_R with
  gauge 0, which is the new class-change rule at work; not yet seen resumed. Not yet tried in game: a gauge value set to 20.
- Jorge: Map tab "Gauge" row for laguz (Set, Full, Empty, Enter; a line saying when the form will change). `units.plan_gauge`.
  `plan_class_change` now writes the gauge like the game (20 into a beast-form class, 0 out of one or to a beorc class): without that
  Ike's Black Dragon turned back. `plan_new_unit` copies the gauge (and the band flag) instead of zeroing it.

## Which model a unit gets (2026-12-03, the author: Ike as a Dragon Tribe transforms but never looks like a red dragon)
- Map figure (eleven constructors, 0x8004eb14 and following): character slot [runtime +92 / +96 = FE8Data person +44 / +48]; slot 1
  if the unit has `animalize` and the class has `lycanthrope`, or has no animalize and the class has `higher`; else slot 0. The class AID
  (class record +56) is used only when that slot is empty. Weapon suffix (_N, _SW...) is appended; FE8Anim.bin maps it to ymu/<dir>/.
- IKE has AID_LORD / AID_LORD2, so Ike never takes a class model: transforming swaps Ranger Ike for Lord Ike. DRAGON_R's own AID is
  AID_DRAGONRE (dra/), REDDRAGON's AID_RDRAGON (dragon_re/). BLACKDRAGON and DRAGON_B: no black dragon map model exists.
- Battle scene differs: zdbx.cmp zdbx/jobList.dbx (lookup 0x800cb65c: AID exception, then "JID PID=..", then JID). No Ike exception
  for the dragon classes: JID_REDDRAGON -> red1, JID_DRAGON_R -> dra1, JID_BLACKDRAGON / JID_DRAGON_B -> "no". Untried in game.
- No save-only fix: the choice uses character and class tables on the disc (the person id could be changed, but that is another
  character). Smallest disc patch (not built, not tried): copy REDDRAGON's relocated pointer (FE8Data class +56) over IKE's person +48;
  side effect: a promoted (beorc) Lord Ike would look like a red dragon too, and any other beast class of Ike's as well.

## Removing units (Jorge 0.14.0, 2026-12-05, the author: remove duplicates, or recruit a fresh copy)
NOT yet tried in game.
- **References by list place.** Of the section writers (BMST 0x8014c39c, MDST 0x80048c5c, UNIP 0x80016a3c, SOKO 0x800c33c0, FWEP
  0x800c2980, T T 0x8010fba8) only the unit record writer 0x8003ca94 stores unit numbers: byte 5 previous in army (unit+384), byte 6
  next (+388), byte 7 rescue partner (+404; both halves point at each other, rescue 0x8003ea84 sets flags 0x02 / 0x04, drop 0x8003ea24
  clears them). No save we hold has a rescue going on, so that half is tested on a made-up pair.
- **Loading** (0x80016628): every record goes into its army byte's list; head / tail are taken from the first unit with previous == 0 /
  next == 0 that has any link (0x800158a0); units with no links are appended afterwards. `tests/test_remove.py armies()` mirrors this.
- **`units.plan_remove`**: neighbours take over the links; a rescue partner is freed (a carried one set on the carrier's tile); the record
  becomes the 2-byte empty place and the later sections move up 141 bytes; nobody else changes place. Optional: items to the convoy
  (equip / drop bits cleared, forge link kept; laguz weapons never), otherwise a forged weapon nobody else holds frees its FWEP entry;
  optional: zero the support points other persons hold with this one. Refuses the only Ike of yours. Warns for the last of a name,
  the last enemy, a set-aside (7) unit.
- **Missing persons**: the lookup 0x80016bdc returns null; 21 of its 27 callers test for it at once, the other 6 are not traced.
- **Fresh copy**: with no record of the person, map placement 0x80107468 should create one (from the code); `chapter.join_chapter` names
  the first chapter that brings someone in, and the Chapter tab can move a Base save back to it.
- Window: "Remove unit…" under the portrait in the Units tab and in the Map tab's side panel; CLI `./jorge remove`. Not for FE10 yet.
- **0.14.0 shipped with both buttons broken** (the author, 2026-12-05: "remove_clicked() takes 1 positional argument but 2 were given"): the new
  UnitViewMixin method had the name of App's convoy "Remove" handler, which hid it. The window test had called `remove_unit` and built
  the dialog directly. 0.14.1 renames it (`remove_unit_clicked`); the window test now refuses any name defined twice among the window's
  classes and presses the real buttons through the dialog.

## Chapter forecast failed from Ch.25 on (fixed in Jorge 0.14.2, 2026-12-05, the author's report)
For a save without Geoffrey, every target from Ch.25 (entry 26) to Endgame showed "The chapter's files could not be read: 'GEOFFRAY'",
and moving there raised the same error. No file was at fault: `expected_army` knew the unnamed join, the {person: joining chapter}
table did not (KeyError). The bug was in the code since before 0.14.0; the tests only forecast chapters 13 and 21. Now the unnamed
joins are part of `chapter_events`; test_chapter forecasts every chapter from every fixture slot and the window test walks the whole
chapter list and presses "Move this save" for Ch.25. This also lets a move back before Ch.24 list Geoffrey as "already with you early".
The error text no longer claims a file problem when it cannot know that.
**Forward moves confirmed in game (the author, 2026-12-05): "moving forward to Ch.19 played fine"** (a chapter with a Base).

## For a later romhack (the author, 2026-12-03: no disc patching now; maybe a romhack later)
Things found that a save edit cannot do:
- Unit models follow the character (see "Which model a unit gets"): Ike in a Dragon Tribe class keeps Ike's map figures.
- New or changed class definitions, and growth rates, live in FE8Data.bin (Jorge's growth editing and disc patcher were removed in
  0.5.0). There is no black dragon model on the disc at all.

## Radiant Dawn (2026-12-03)
the author made FE10 a target for Jorge too. Findings, including what it imports from a finished Path of Radiance save, are in NOTES-FE10.md.
