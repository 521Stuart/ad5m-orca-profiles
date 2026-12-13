# Changelog

## 2026-12-13 - 0.25 PHA: kill the bottom-centimetre wobble
- `overhang_1_4_speed`: 0 -> 60. The 0-25% overhang band had NO slowdown, so the hull's mild
  overhangs (most of the wobbly bottom centimetre) printed at the full 30 mm/s outer-wall speed.
- `small_perimeter_threshold`: 0 -> 10 mm. `small_perimeter_speed` was already 50%, but with a
  zero threshold "slow down for small radius" never fired - corners ran at full speed.
- Result: benchy visibly better (operator-verified 13 Dec). Costs ~37 min on a benchy
  (1h54m -> 2h31m). Attribute separately: revert one key to isolate which did the work.
- Also replaced `reference/flat_process_025.json` with the working profile: `slice.py`'s nozzle
  registry loads that file for 0.25, and it still carried the old fast defaults
  (`outer_wall_speed 60`, `initial_layer_speed 35`), so any slice without `--process` silently
  missed these settings.


## Unreleased

### Added - per-nozzle profiles and the Z-Mod start block
- `reference/flat_machine_{025,04,06}_startprint.json`: machine profiles carrying the
  Z-Mod start block (`START_PRINT` + `M190` + `M109`) and a `SET_NOZZLE_PA NOZZLE=<n>`
  call immediately after it. The plain profiles have no `START_PRINT`, so slicing with
  one produced a file with no homing, mesh or levelling - the `_startprint` twins are
  the ones `slice.py` must use, and now does.
- `reference/flat_process_025.json`: the 0.25 process (0.10 mm layers, the only layer
  height Orca publishes for this nozzle).
- `printer/user.cfg`: the per-nozzle pressure-advance table, for the printer at
  `/opt/config/mod_data/user.cfg`.

### Notes
- Klipper has one `pressure_advance` per extruder and no notion of a nozzle, so the
  stock 0.4 value (0.035) was being applied to every nozzle. The table fixes the
  mechanism; **every slot ships at 0.035**, so nothing changes until a tower measures
  a real value per nozzle.
- Input shaping was checked and is active: `mzv` at 57.9 Hz on X, `ei` at 54.7 Hz on Y.
  The live `input_shaper` status object reports empty on this klippy build - that is a
  red herring, not a fault; the loaded config carries the values.
- The hotend has failed twice (0.4 and 0.6) with "not heating as expected". Log evidence
  points at runs commanded to 260 C. allPHA prints at 195-200 C.

## Not yet banked
- A clean Benchy on the 0.25 profile. The 0.25 print completed and the top surfaces came
  out clean, but the lower hull was wobbly with banding on the bow, and the bridging
  sagged. Do not tag v1.0 until a Benchy comes off the plate clean.
