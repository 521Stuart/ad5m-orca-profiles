# Changelog

## 2026-12-22 - the purge blob was our own start gcode, not KAMP

The deposit that sits at the purge line's own Y, just after the line, is **not** KAMP's
`LINE_PURGE` - that macro retracts and does its own break-string move, both correct. It is the
tail of our start block: the purge line was followed by more extruding moves (`G1 Y0 E4` then
`G1 Y110 E5` on 0.25), and the last one stopped **mid-extrusion**, leaving a deposit exactly there.
An earlier commit ("remove the in-air prime blob") had not caught this.

Deleting the trailing moves alone only relocates the blob to the purge line's own end, because
that too ends mid-extrusion. So each block now ends with a 1 mm retract, matching the 1 mm retract
the same block already does at its start:

| nozzle | before | after |
|---|---|---|
| 0.25 | `X-110 E15` -> `Y0 E4` -> `X-109.6` -> `Y110 E5` -> `G92 E0` | `X-110 E15` -> `E-1` -> `G92 E0` |
| 0.4 / 0.6 | last purge pass -> `Y-109.6` -> `X55 E5` -> `G92 E0` | last purge pass -> `E-1` -> `G92 E0` |

Applied to `machine/` and `reference/` for all three nozzles. Verified by re-slicing
(`15-purgefix.gcode.3mf`): the emitted start block keeps the purge line and ends
`G1 X-110 E15 F2400 / G1 E-1 F2400 / G92 E0`.

**Still open:** the blob is reported as occurring "nearer Z=10". The only Z lift in our start
block is `G1 Z5` *before* the purge; nothing lifts to 10 after it. Confirm which readout that Z
comes from before treating the retract as the whole fix.

## 2026-12-20 - arc fitting reverted to OFF: a regression, not an improvement

## 2026-12-20 - arc fitting reverted to OFF: a regression, not an improvement

The v2 entry below lists `enable_arc_fitting 0 -> 1` as verified. It was wrong. Orca says so in the
key's own tooltip: *"For Klipper machines, this option is recommended to be disabled... This results in
a reduction in surface quality as line segments are converted to arcs by the slicer and then back to
line segments by the firmware."*

The original claim read Klipper's `[gcode_arcs] resolution: 1.0` as a **deviation**. It is a segment
**length**. Deviation is the sagitta, `r - sqrt(r*r - (L/2)*(L/2))`:

| | deviation |
|---|---|
| slicer chords, arcs OFF (profile resolution 0.012) | 0.012 mm |
| 11.3 mm bore (r 5.65) at Klipper's 1.0 mm segments | 0.022 mm - **1.8x worse** |
| 4.0 mm hole (r 2.00) at Klipper's 1.0 mm segments | 0.064 mm - **5.3x worse** |

Arcs make the path coarser than the chords they replace, worst on small features. A machine having
`[gcode_arcs]` configured means it can **accept** arcs - never that they help.

Reverted to 0, matching v1. Verified: the re-slice carries 0 G2/G3 moves. Recorded in the
`orca-ad5m-slice-verification` skill so it is not "improved" again.

## 2026-12-20 - hole compensation back to 0: one global value cannot fit both holes

Supersedes the 0.50 below. The pin hole measurement arrived: **11.30 bore printed 10.30** (-0.50 a
side) and **4.00 pin hole printed 3.75** (-0.125 a side). `xy_hole_compensation` is a fixed *radius*
offset, so it applies the same correction to every hole - and these two need different ones:

| `xy_hole_compensation` | 11.30 bore prints | 4.00 pin hole prints |
|---|---|---|
| 0 | 10.30 | 3.75 |
| 0.125 | 10.55 | **4.00** |
| 0.5 | **11.30** | 4.75 |

- **0.5** fixes the bore and over-opens the pin hole by 0.75 mm. A 4 mm roll pin wants a light
  press, so that is the worse error of the two.
- **0.125** is the honest machine-calibration value, but the bore loses **4x** more per side than
  the pin hole at only 2.8x the diameter, so the bore's extra loss is **geometry, not calibration**.
  A global number would be wrong for every other hole on every other part.

Reverted to **0**. Fix the bore in CAD instead - but the number is **~12.20**, not 12.30: v2 also flips
`filament_shrink` (100.5% -> 99.5%), which scales every XY dimension **1.0% larger** (measured on the
plate: 41.86 -> 42.28). On this bore that is +0.10 mm, so v2 at compensation 0 should print ~10.40,
not the 10.30 measured on the v1 slice, and the CAD figure drops to ~12.20. Leave the pin hole - 3.75
is a good hole for a 4 mm roll pin.

(Watch this class of error: a measurement is only valid for the settings that produced it. These two
readings came off a v1 print, and v2 moves the baseline.)

**The wall-loop explanation is dead.** Slicing the bore in a 19.65 mm bar at `wall_loops` 4, 8 and 16
puts the bore's innermost wall at the **same radius - 5.75 mm - in all three**, so the loop count does
not set the bore's size and a thinner wall would not change it either. (At 8 loops in a 4.18 mm wall
the two sets of perimeters just meet; Orca does not stack them, it lays 8 a side as asked.)

So the 1.00 mm loss has **no supported explanation**. The slicer cuts the bore only 0.05 mm small; the
other 0.95 mm is the printer, and 8.8 % is beyond every mechanism available - 0.5 % shrinkage,
over-extrusion and wall geometry all fall short by an order of magnitude. Measure it, do not model
around it blind.

## 2026-12-20 - filament_shrink was inverted; there is no percentage hole compensation

**Answer to "is there a proportional hole compensation?": no.** OrcaSlicer exposes exactly two XY
compensations, `xy_hole_compensation` and `xy_contour_compensation`, and both are absolute **mm**.
The only percentage compensations are `filament_shrink` (whole part, XY) and
`filament_shrinkage_compensation_z` (whole part, Z). A percentage hole compensation has been
requested upstream (OrcaSlicer issue #15252) and was implemented only in a fork, not in Orca.

`filament_shrink` is the nearest proportional control but it scales the **entire part**, so it moves
outside dimensions and hole positions too.

**And ours was backwards.** `filament_shrink` is the **retained size** percentage - Orca scales the
model by `100/value`. It was set to `100.5%`, i.e. "this material keeps 100.5% of its size", so Orca
was scaling every part **down** 0.5%. ASA retains ~99.5% (TDS 0.5% shrink), so an 11.3 mm bore was
being cut 0.06 mm *smaller* when it should be 0.06 mm larger. Measured on a 30x30 plate:

| `filament_shrink` | outer wall dia | 11.00 bore |
|---|---|---|
| 99.5% | 42.28 | 11.29 |
| 100% | 42.07 | 11.24 |
| 100.5% | 41.86 | 11.18 |

Fixed to `99.5%` in the new `filament/3DJake-ASA-0.25-v2.json`. v1 is left untouched so the
validated baseline still imports cleanly.

## 2026-12-20 - hole compensation 0.05 -> 0.50 (measured bore)

The Workbench handle was modelled with an **11.30 mm** bore and printed at **10.30 mm** - a
1.00 mm deficit. `xy_hole_compensation` is a **radius** offset (re-measured in the slicer, arcs
off so no point is missing):

| Setting | 11.30 bore cuts at | 4.00 pin hole cuts at |
|---|---|---|
| 0.00 | dia 11.49 | dia 4.07 |
| 0.50 | dia 12.48 | dia 5.09 |

1:1 on the radius, so **+0.50 buys +1.00 mm of diameter**. Set to `0.5` in the v2 process.

Two things this does NOT mean:

- **It is global.** Every hole gains 1.00 mm, including the 4.00 mm pin hole (-> 5.09).
- **1.00 mm is not shrinkage.** ASA shrinks ~0.5 % - 0.06 mm on this bore - and the slicer only
  cuts 0.07 mm under nominal. So ~0.9 mm is lost between slicer and part. If the pin hole printed
  near-size rather than 1 mm small, prefer fixing the bore in CAD (model 11.30 as 12.30) and leave
  compensation at 0, so only the hole that needs it moves.

## 2026-12-20 - camera armed for the whole job (the nibs were us)

Root cause of the repeated nibs on the Workbench handle: the FF5 print watchdog (cron, every
5 min) sent `CAMERA_ON ... RESTART` + `CAMERA_OFF` **into the running print**. `CAMERA_ON` is
not a query - it runs `RUN_SHELL_COMMAND CMD=zcamera ... RESTART`, a *blocking* shell command
(Z-Mod timeout 60 s). Klipper waits for it, so motion stopped dead with the filament
unretracted and the ooze welded a nib onto the wall. Every 5 minutes, for the whole job.

Fixes:

- `machine/AD5M-Pro-*-zmod.json` now **start** with `CAMERA_ON WIDTH=1920 HEIGHT=1080 FPS=5` and
  **end** with `CAMERA_OFF`. The arm happens before `START_PRINT`, so nothing is extruding and a
  stall there costs nothing; the camera is then live for the whole job.
- The watchers are now **read-only**: `ff5/watch.py snapshot()` and `nozzle/layer2_photo.py` just
  fetch a frame over HTTP and never send gcode. Verified with stubs - no gcode in any printer
  state, including unreachable.
- Manual control moved to `ff5/watch.py --camera on|off|status`, which refuses to disarm while a
  job is running.

Rule: **never inject gcode into a running job from a watcher.** Arm before the print, fetch
frames freely, disarm after.

## 2026-12-19 - ASA 0.25 v2 (verified changes only)

`process/3DJake-ASA-0.25-largeparts-v2.json` + `reference/flat_process_025_asa_v2.json`.
Six changes over v1. Each one was checked before it was written - four by slicing and
measuring the output gcode, two against published machine data.

| Change | v1 -> v2 | How it was verified |
|---|---|---|
| `layer_height` | 0.10 -> 0.15 | 0.25 nozzle practical max is 0.20. Sliced the same part both ways: 499 -> 333 layers, 5h45m -> 3h58m |
| `initial_layer_print_height` | 0.15 -> 0.20 | standard first layer, and it must be >= `layer_height` |
| `elefant_foot_compensation` | 0.05 -> 0.15 | measured in the gcode: it is a **per-side radius** offset (0.15 of setting -> 0.15 of radius). 0.15 matches the validated allPHA value |
| `xy_hole_compensation` | 0 -> 0.05 | measured: also a **radius** offset, so 0.05 grows a hole's **diameter** by 0.10 mm. A naive 0.1 would have opened the 11 mm bore by 0.2 mm |
| ~~`enable_arc_fitting` 0 -> 1~~ | **reverted, see top entry** - this was a regression, not an improvement |
| `seam_slope_type` | none -> external | enum probed by slicing: `none` / `external` / `all` accepted; `contour` and `contour_and_hole` - the wiki's UI labels - are **rejected** |

Deliberately NOT changed, with the reason:

- `filament_max_volumetric_speed` stays **2**. FlashForge's published 32 mm3/s is the **0.4 nozzle**
  figure. Independent data puts a 0.25 nozzle at 2-4 mm3/s and FlashForge's own 0.25 ASA number is 2,
  so v1 was already at the manufacturer's ceiling. Raising it needs a printed flow test, not a guess.
- `fan_max_speed` stays **20 %**. More cooling on ASA trades away layer strength and warp resistance.
- `pressure_advance` stays **0.05**. This is not a conflict with the printer's `SET_NOZZLE_PA` macro
  (0.035): the filament start gcode emits `SET_PRESSURE_ADVANCE ADVANCE=0.05` *after* it, so 0.05 is
  what actually runs.

## 2026-12-18 - 3DJake ASA on the 0.25 nozzle

Full ASA profile set for the 0.25 nozzle, banked as three importable presets:
`machine/AD5M-Pro-025-zmod.json`, `process/3DJake-ASA-0.25-largeparts.json`,
`filament/3DJake-ASA-0.25.json`. 245 C nozzle, 100 C bed, exhaust 0, fan <= 20 %.

Worth remembering:
- `first_layer_flow_ratio` is a **process** setting, not a filament one, and Orca silently
  reverts it to 1 unless `set_other_flow_ratios` is also 1. `initial_layer_flow_ratio` is
  not a key at all. Verified by slicing and comparing layer-1 extrusion: 0.90 gave 91.7 %
  of baseline.
- Broad ripples on the flat solid infill of a **thin** coupon are a thin-sheet effect, not
  over-extrusion. A 0.5 mm sheet on a 100 C bed sits at ASA's softening point (~95-105 C)
  and the nozzle drags it into waves; a 40 x 40 x 2 mm block at identical settings came out
  clean. `filament_flow_ratio` stays 1.0.
- No brim is needed: a 100 mm sharp-cornered square and a 100 mm disc both held flat at a
  100 C bed with no brim.
- A remotely-started print can be cancelled from the touchscreen (GuppyScreen); a job that
  stops seconds in with "Shutdown due to webhooks request" may be the screen, not a fault.
- On this build `print_stats` ends at **`standby`**, not `complete`. Use
  `/server/history/list` to confirm what actually ran.

## 2026-12-15 - several photos of one part

`tools/photoscan.py`: carve a printable solid from turntable photos (silhouette carving). Needs
scikit-image for marching cubes, added to `/workspace/setup/install-tooling.sh` so a rebuild keeps it.

Four bugs found by testing, all worth remembering:
- `ndarray.ptp()` was removed in numpy 2 - use `np.ptp(arr)`.
- Otsu overflowed int64 when squaring the between-class term, wrapping negative and turning every
  threshold into garbage. The earlier single-photo tool looked as though it worked because the
  background heuristic rescued the choice; cast to float64 before the square.
- Marching cubes returns vertices in array-axis order (z, x, y), so the part came out lying on its
  side; the axes are now permuted back.
- The grid has to extend past the part in every direction, including underneath, or the surface is
  left open where it meets the boundary - which is why the first meshes were not watertight.

Verified against 24 synthetic views of a stepped cylinder: extents 43.6 x 43.4 x 29.8 mm against a
true 44 x 44 x 30, radii exact, watertight, volume within 3.4 percent.


## 2026-12-15 - photo to part

`tools/phototrace.py`: trace a photographed flat part into an STL. PIL + numpy + shapely + trimesh
only, no OpenCV, because a rebuilt container tends to be missing it. Two bugs found by testing
rather than by reading: Otsu picked a threshold just below the background (the between-class ratio
blows up where one class is nearly empty), and the preview drew the outline on a resized copy of the
whole frame, putting the line in the wrong place. Both fixed; verified against
`tools/examples/bracket-photo.jpg`.


## 2026-12-13 - large-parts variant for 0.25 allPHA

A 6h54m part with a large flat footprint warped at one corner and came off the plate; the adhesive
was an acetone/ASA slurry. The datasheet says the fix is adhesion and a COLD plate, so the variant
adds a 6 mm brim, cuts elefant-foot compensation to 0.05 mm and holds the part fan back to layer 3.
The bed stays at 35 C, the fan stays at 100%, and the chamber exhaust keeps running - all three
deliberately, per colorFabb.

Correction: advice given earlier in the session to raise the bed to 45 C and cap the fan at 50% was
wrong for this material. A heated plate induces crystallisation, which is what warps the bottom
layers - the exact failure being chased.


## 2026-12-13 - importable machine presets

OrcaSlicer cannot import the `reference/flat_machine_*` dumps (they are system-marked and carry no
`version`), and the stock FlashForge machine presets have no `START_PRINT` in their start gcode - so
a part sliced on the laptop would print with no adaptive bed mesh and no per-nozzle pressure
advance. `machine/AD5M-Pro-<n>-zmod.json` fixes that: a self-contained user preset (no `inherits`)
carrying all 68 machine keys, the Z-Mod start block and `END_PRINT`. Verified by slicing with it.


## 2026-12-13 - machine and filament reference copies brought up to date

These were live in the sandbox copies but never committed, so the repo was behind what `slice.py`
actually feeds Orca - the exact byte-identity gap this repo exists to close.

- `machine_start_gcode` (all three `_startprint` profiles) now forces the adaptive bed mesh with
  `SET_GCODE_VARIABLE MACRO=_START_PRINT VARIABLE=zforce_kamp VALUE=True` and `FORCE_KAMP=1`, rather
  than leaving it to the stock macro's own decision. Every part printed on 13 Dec carried this.
- `machine_end_gcode` now calls the firmware's `END_PRINT`, so the printer parks the head and disables
  the motors properly, instead of Orca's bare `G1 E-3 / G0 X50 Y50 / M104 S0` tail.
- `flat_filament_allpha.json`: `close_fan_the_first_x_layers: 1` (part fan off for layer one) and
  `additional_cooling_fan_speed: 0` (no auxiliary fan for PHA).


## 2026-12-13 (later) - 0.25 PHA: arcs off, the quality batch, and the bridge trio

- `enable_arc_fitting`: left OFF. **This printer rejects arcs** - its own firmware carries the
  message "File {filename} contains arc commands (G2, G3). Disable them." An arcs file printed with
  a periodic stall; check `grep -c '^G[23] '` on any gcode before blaming speeds for stalling.
- Batch of switches turned on together (the fine detail and overhang levers that were sitting in the
  off position): `wall_generator arachne`, `detect_thin_wall`, `elefant_foot_compensation 0.15` over
  2 layers, `extra_perimeters_on_overhangs`, `slowdown_for_curled_perimeters`, `thick_bridges`,
  `overhang_reverse`, `reduce_crossing_wall`, `small_area_infill_flow_compensation`,
  `sparse_infill_smooth_factor 50%`, `staggered_inner_seams`, `precise_z_height`.
- Bridges settled by coupon A/B (three 22-minute parts, not benchys): `bridge_speed 50 -> 80` is the
  win - it lays the strand taut. Cutting `bridge_flow` to 0.9 and turning `thick_bridges` off was
  wrong: it flattens the top face but opens the underside into separate strands. Final:
  `bridge_speed 80`, `bridge_flow 1`, `thick_bridges 1`.
- Known and NOT fixable from the slicer: the printer stalls for a fraction of a second occasionally
  (host is a 2-core ARMv7 with 117 MB RAM). Measured overhead is ~3 % of print time whether or not
  the camera is being polled, so it is host noise, not the toolpath - but it does ooze zits.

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
