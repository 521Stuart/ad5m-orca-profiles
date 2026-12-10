# AD5M Pro — OrcaSlicer profiles

Single source of truth for the FlashForge Adventurer 5M Pro profiles used with
colorFabb allPHA on the 0.6 mm nozzle. Read by `slice.py` in the agent sandbox and
imported by hand into OrcaSlicer on the laptop, so both slice from identical bytes.

## Files

| File | Type | What it is |
|---|---|---|
| `process/allPHA-0.6-topsurface.json` | process | Stock 0.6 process **plus one change** |
| `filament/colorFabb-allPHA.json` | filament | Full profile — allPHA is not a stock filament |
| `reference/flat_*.json` | reference | Fully-resolved copies that `slice.py` actually feeds Orca |

## The one change

`top_surface_line_width: 0.62 -> 0.45`.

At 0.45 mm the slicer commands a bead narrower than the 0.6 mm orifice, so the
plastic emerges wider than its own line spacing and welds to its neighbour. At
0.62 mm (== orifice) the beads only just touch, and any flow variation shows as
gaps — worst where infill meets wall, and at corners. Same mechanism that made a
0.4-sliced part look clean through a 0.6 nozzle.

## Import on the laptop

1. OrcaSlicer -> **File -> Import -> Import Configs** (or drop the file in).
2. Select `process/allPHA-0.6-topsurface.json` and `filament/colorFabb-allPHA.json`.
3. They appear as user presets: *allPHA 0.6 - top surface fix* and
   *colorFabb allPHA @AD5M Pro*.
4. Pick the process preset with the **FlashForge Adventurer 5M Pro 0.6 Nozzle** machine.

## Known open items

- **Bed type is `Cool Plate`** in the process chain. The AD5M Pro ships a textured
  PEI plate; 35 C works and is proven, but the setting is arguably wrong. Flagged,
  not changed — changing it is a separate single-variable test.
- **Ironing** (`ironing_type: top`) is not in the preset. It masks the top-surface
  tweak's effect, so it is kept out of the baseline and added only for display pieces.
