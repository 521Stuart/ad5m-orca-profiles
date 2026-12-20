# AD5M Pro - OrcaSlicer profiles

Single source of truth for the FlashForge Adventurer 5M Pro profiles used with
colorFabb allPHA. Read by `slice.py` in the agent sandbox and imported by hand into
OrcaSlicer on the laptop, so both slice from identical bytes.

## Files

| File | Type | What it is |
|---|---|---|
| `process/allPHA-0.6-topsurface.json` | process | Stock 0.6 process **plus one change** |
| `filament/colorFabb-allPHA.json` | filament | Full profile - allPHA is not a stock filament |
| `reference/flat_machine_*_startprint.json` | reference | Machine profiles **with the Z-Mod start block** |
| `reference/flat_process_*.json` | reference | Fully-resolved process copies that `slice.py` feeds Orca |
| `reference/flat_filament_allpha.json` | reference | Fully-resolved filament copy |
| `printer/user.cfg` | printer | Goes on the printer at `/opt/config/mod_data/user.cfg` |
| `tools/slice.py`, `tools/send.py` | tools | The sandbox's slicer wrapper and uploader, banked here so a rebuild cannot lose them |
| `tools/phototrace.py` | tools | Traces a photographed flat part into an STL (photo -> printable part) |
| `tools/photoscan.py` | tools | Carves a solid from several turntable photos of one part |
| `machine/AD5M-Pro-<n>-zmod.json` | machine | **Importable** printer preset (Dan's) carrying the Z-Mod start block |
| `process/allPHA-0.25-large-parts.json`, `filament/colorFabb-allPHA-large-parts.json` | process+filament | **Dan's large-parts variant** for big flat footprints |
| `machine/AD5M-Pro-025-zmod.json`, `process/3DJake-ASA-0.25-largeparts.json`, `filament/3DJake-ASA-0.25.json` | machine+process+filament | **3DJake ASA on the 0.25 nozzle** - importable set, see below |
| `process/3DJake-ASA-0.25-largeparts-v2.json` | process | **ASA 0.25 v2** - 0.15 mm layers, elephant-foot compensation, scarf seams. `enable_arc_fitting` and `xy_hole_compensation` are deliberately left off - see below |
| `filament/3DJake-ASA-0.25-v2.json` | filament | **ASA v2 filament** - `filament_shrink` corrected 100.5% -> 99.5% (it was scaling every part *down* 0.5%) |

## ASA 0.25 v2 - what actually changed

Import the v2 process **and** the v2 filament alongside the existing machine preset. Against v1:

| Key | v1 -> v2 | Why |
|---|---|---|
| `layer_height` | 0.10 -> 0.15 | measured: 499 -> 333 layers, 5h45m -> 3h58m |
| `initial_layer_print_height` | 0.15 -> 0.20 | standard first layer; must be >= `layer_height` |
| `elefant_foot_compensation` | 0.05 -> 0.15 | measured: it is a per-side **radius** offset |
| `filament_shrink` | 100.5% -> 99.5% | it was scaling every part **down** 0.5% |
| `seam_slope_type` | none -> external | scarf seams; enum probed by slicing |

### Two settings deliberately left alone

**`enable_arc_fitting` stays 0.** On Klipper it is a regression, not a feature - Orca says so in the
key's own tooltip. Klipper's `[gcode_arcs] resolution` is a segment **length** (1.0 mm here), so an arc
comes back *coarser* than the chords it replaced:

    slicer chords, arcs off (profile resolution 0.012)     0.012 mm
    11.3 mm bore (r 5.65) at Klipper's 1.0 mm segments     0.022 mm    1.8x worse
     4.0 mm hole (r 2.00) at Klipper's 1.0 mm segments     0.064 mm    5.3x worse

**`xy_hole_compensation` stays 0.** Two measured holes disagree, and one global radius offset cannot
satisfy both:

    11.30 mm bore printed 10.30 mm    -0.50 a side  (8.8%)
     4.00 mm hole printed  3.75 mm    -0.125 a side (6.2%)

    compensation 0.125 -> pin hole right,   bore still 0.75 mm short
    compensation 0.50  -> bore right,       pin hole 0.75 mm too loose

The bore loses 4x more per side at only 2.8x the diameter, so its extra loss is **geometry**, not
machine calibration - the suspect is wall-loop overload (8 loops in a 4.2 mm wall). Fix the bore in
CAD instead: model it at **~12.20** for a v2 print (the shrink correction moves the whole baseline),
and leave the pin hole - 3.75 mm is a good hole for a 4 mm roll pin.

### Tuning notes

- **Both compensations are per-side RADIUS offsets, not diameters.** `xy_hole_compensation 0.05`
  grows a hole's *diameter* by 0.10 mm. Measured by slicing one bore at 0 / 0.05 / 0.10 and reading
  the inner-wall toolpath radius (5.60 / 5.65 / 5.70 mm).
- **The scarf enum is not what the wiki says.** The Orca wiki labels the options *Contour* and
  *Contour and hole*; the values Orca actually accepts are `none`, `external` and `all`. `contour` is
  silently rejected and resolves back to `none`.
- **A measurement is only valid for the settings that produced it.** The bore and pin readings above
  came off a v1 slice carrying `filament_shrink 100.5%`; v2 moves that scale by 1.0 %, which is
  +0.10 mm on this bore.

## The machine presets arm the chamber camera

All `machine/AD5M-Pro-*-zmod.json` start with `CAMERA_ON WIDTH=1920 HEIGHT=1080 FPS=5` and end with
`CAMERA_OFF`. The arm sits before `START_PRINT`, so nothing is extruding yet and the (blocking)
`RUN_SHELL_COMMAND` behind `CAMERA_ON` cannot cost a layer; the camera is then live for the whole
job and any watcher can grab a frame with a plain HTTP fetch.

Never send `CAMERA_ON`/`CAMERA_OFF` from a watcher into a running job - that stalls the motion queue
with the filament unretracted and welds an ooze nib onto the wall. Manual control lives in
`ff5/watch.py --camera on|off|status`.

## The top-surface change (0.6)

`top_surface_line_width: 0.62 -> 0.45`.

At 0.45 mm the slicer commands a bead narrower than the 0.6 mm orifice, so the
plastic emerges wider than its own line spacing and welds to its neighbour. At
0.62 mm (== orifice) the beads only just touch, and any flow variation shows as
gaps - worst where infill meets wall, and at corners. Same mechanism that made a
0.4-sliced part look clean through a 0.6 nozzle.

## Machine profiles must be the `_startprint` ones

`flat_machine_025.json`, `flat_machine.json` and `flat_machine_06.json` are the
**plain** profiles and carry no `START_PRINT`. Slicing with one produces a file with
no Z-Mod start at all - no homing, no bed mesh, no levelling. The `_startprint` twins
differ **only** in `machine_start_gcode`, and every one of them carries, in order:

    START_PRINT EXTRUDER_TEMP=... BED_TEMP=...
    SET_NOZZLE_PA NOZZLE=<n>          <- must come AFTER START_PRINT, see below

## Per-nozzle pressure advance

Klipper holds ONE `pressure_advance` per extruder and does not know which nozzle is
fitted, so `[extruder]` keeps the stock 0.4 value forever. `printer/user.cfg` carries a
per-nozzle table behind `SET_NOZZLE_PA`. It lives in `user.cfg` because that file is
`[include]`d last by `printer.cfg` and is the one file a Z-Mod update will not
regenerate. The call sits in the machine profile's start gcode because Z-Mod's
`_RESET_SPEED` re-asserts the config value on every print start and would otherwise
wipe it.

**The table ships with 0.035 in every slot** - the machine's existing number - so the
mechanism changes nothing until a per-nozzle tower measures a real value. Do not put a
guessed number in it.

## Photo to part

`tools/phototrace.py` turns a photo of a flat part into a printable STL, so a broken bracket or a
missing clip does not have to be drawn from scratch.

    python3 tools/phototrace.py bracket.jpg --long-mm 118 --thickness 4

- Shoot the part square-on, filling the frame, on a plain background of a very different colour.
- Give one real dimension in mm (the longest side, measured with calipers) - that sets the scale.
- It writes the STL, a `-preview.png` with the detected outline drawn over the photo, and prints the
  measured size, the scale and the number of holes found. Always look at the preview before printing.
- Holes that go straight through come out as holes; enclosed background regions become holes too.
  Recesses, tapers and threads will not appear - treat the STL as the starting point for a measured
  model, not a drawing.

Verified against a synthetic 118 x 60 mm bracket with a notch and two 8 mm holes
(`tools/examples/`): traced 117.8 x 59.9 mm, both holes found, watertight, face area within 1% of
the drawn geometry.

## Several photos of one part

`tools/photoscan.py` carves a solid from turntable photos: photograph the part on a turntable against
a plain background, one shot per equal step, camera fixed, then:

    python3 tools/photoscan.py shots/ --step 15 --height-mm 42 --out part.stl

- 15 degrees a shot gives 24 views and covers 360. Scale comes from the real **height** in mm, which
  does not change as the part turns, so it is the reliable dimension to measure.
- It is silhouette carving, not photogrammetry: the result is the intersection of every view's
  silhouette. Body shape, taper and steps come out right; bolt holes, recesses, undercuts and hollows
  are filled solid and have to be added afterwards.
- The hull is always at least as big as the part and bulges slightly between views. Check the extents
  it prints against calipers before printing anything.
- Verified against 24 synthetic views of a stepped cylinder (true 44 x 44 x 30 mm): carved
  43.6 x 43.4 x 29.8 mm, flange and column radii exact at 22.0 and 15.0 mm, watertight, single body,
  volume 3 percent under truth from the one-pixel mask erosion.

## Large flat parts, allPHA 0.25

An imported part with a large flat footprint warped at one corner and lifted off the plate. The
variant below is the fix; it exists because **the settings settled on a benchy defend against nothing
on a large part**.

- `brim_type: outer_only`, `brim_width: 6` - colorFabb's own guidance for allPHA is "cold bed +
  3DLac + brim". A 6 mm brim is what mechanically holds the corners down.
- `elefant_foot_compensation: 0.05` (was 0.15) - it shrinks the first two layers, which are exactly
  the layers that need to grip.
- `close_fan_the_first_x_layers: 2` (was 1) - the datasheet's "active cooling fan 100%, on the second
  or third layer".
- **The bed stays COLD at 35 C and the fan stays at 100%.** The datasheet is explicit: "Contrary to
  most 3D printing materials, allPHA is best printed on a cold plate, so no active heating is
  required. A heating plate will induce crystallization, which leads to warping of the bottom
  layers." Do not raise the bed chasing adhesion, and do not cap the fan.
- The chamber exhaust is left running at 70% for the same reason: this material wants heat out, not
  trapped. It is not the cause of one-sided lift.
- Adhesive: 3DLac, hairspray or diluted wood glue. An acetone/ASA slurry only welds at a bed around
  100 C; at 35 C it dries to a brittle film and can behave as a release agent - acetone is also hard
  on textured PEI.

Source: colorFabb allPHA technical datasheet (`TDS_E ColorFabb allPHA.pdf`) and their support article
"What other print settings are key to printing allPHA?" ("Cold bed advised + 3DLac + Brim", cooling
fan 100%).

Verified by slicing a 120x120x4 mm plate both ways: the large-parts gcode carries `brim_type
outer_only`, `brim_width 6`, `elefant_foot_compensation 0.05`, `close_fan_the_first_x_layers 2`, a
35 C bed, and layer 1 reaches 65.9 mm from the centre against 59.7 mm without - a real 6 mm brim.

    python3 slice.py part.stl --nozzle 0.25 \
        --process flat_process_025_largeparts.json \
        --filament flat_filament_allpha_largeparts.json

## The importable machine preset

`machine/AD5M-Pro-<n>-zmod.json` is the printer half to import into OrcaSlicer alongside the process
preset. It is deliberately **self-contained - no `inherits`** - because the stock FlashForge machine
presets carry no `START_PRINT` at all, and a preset that inherits from one would also depend on that
parent resolving in the target install. Carrying all 68 keys removes both problems. It holds the
Z-Mod start block (`SET_GCODE_VARIABLE ... zforce_kamp`, `START_PRINT ... FORCE_KAMP=1`,
`SET_NOZZLE_PA`) and `END_PRINT` for the end routine.

Verified by slicing with it: the gate passes and the emitted gcode carries START_PRINT, FORCE_KAMP,
SET_NOZZLE_PA and END_PRINT, with `nozzle_diameter`, `retraction_length` and `printable_area` intact.

## Every preset must carry a `version`

OrcaSlicer's importer (`PresetBundle::import_json_presets`) does this first:

    boost::optional<Semver> version = Semver::parse(key_values["version"]);
    if (!version) return false;

A preset file with no `version` field - or one that is not a plain semver - is dropped **silently**,
and the dialog blames the printer ("Make sure you have added the corresponding printer"), which
sends you chasing the wrong thing. Every preset here carries `"version": "02.05.02.00"`. It also
means `inherits`, if non-empty, must resolve to a preset that exists in the target install, or the
file is skipped the same way.

## Import on the laptop

1. OrcaSlicer -> **File -> Import -> Import Configs** (or drop the file in).
2. Select the process and filament presets.
3. Pick the process preset with the matching **FlashForge Adventurer 5M Pro <n> Nozzle**
   machine.

A user preset must be a **diff that inherits an existing system preset** - OrcaSlicer refuses a
standalone file with `inherits` blank/absent, silently reporting "0 configs imported". The 0.25
PHA preset therefore inherits `0.10mm Standard @Flashforge AD5M Pro 0.25 Nozzle`, which only
exists once the **Flashforge Adventurer 5M Pro 0.25 Nozzle** machine is installed. Add that
machine first. The fully-resolved copy for `slice.py` stays in `reference/`.

Preset names, as OrcaSlicer lists them (all Dan's, so they are easy to pick out of the dropdown):

| File | Preset name |
|---|---|
| `process/allPHA-0.25-working.json` | `Dan's allPHA 0.25 @AD5M Pro` |
| `process/allPHA-0.6-topsurface.json` | `Dan's allPHA 0.6 top-surface fix` |
| `filament/colorFabb-allPHA.json` | `Dan's colorFabb allPHA @AD5M Pro` |

The 0.25 PHA process preset is named **`Dan's allPHA 0.25 @AD5M Pro`** and is `from: User`, so it
imports as a Custom preset and cannot collide with the stock FlashForge process of the same
settings. A flattened copy keeps the vendor's own name; the importable one does not.

## 3DJake ASA on the 0.25 nozzle (large parts)

Three **importable** presets. Import all three - the process preset alone is not enough,
because the stock FlashForge machine presets carry no `START_PRINT`, and a part sliced
with one prints with no homing, no adaptive bed mesh and no pressure advance.

    machine/AD5M-Pro-025-zmod.json           printer
    process/3DJake-ASA-0.25-largeparts.json  process
    filament/3DJake-ASA-0.25.json            filament

Every `Dan's` preset carries `compatible_printers: []` so it appears whatever printer
preset is selected; a preset naming a printer the user has not selected is silently
hidden, with no error.

Values, and what carries each:

- **245 C nozzle.** Inside 3DJake's 210-250 range, below its 250 ceiling, and clear of
  the 260 C runs that have killed two hotends on this machine. (3DJake ASA TDS v2.0.)
- **Bed 100 C** on the smooth plate with the ASA/acetone slurry - the slurry only welds
  near 100 C. All four plate fields are set to 100 because Orca has no bed type declared
  for this machine and otherwise defaults to Cool Plate at 60 C.
- **Exhaust 0, fan 0-20 %, off on layer 1.** ASA wants chamber warmth, not airflow.
- **`first_layer_flow_ratio 0.97` with `set_other_flow_ratios 1`.** The first-layer
  over-extrusion fix. The master switch is mandatory - without it Orca silently reverts
  the ratio to 1, which is how the first attempt failed. It is a **process** setting,
  not a filament one.
- **No brim by default.** A 100 mm sharp-cornered square and a 100 mm disc both held flat
  at a 100 C bed with no brim, so a cylinder (no corners) is easier still. A 6 mm brim at
  a 0.15 mm object gap is staged - switch `brim_type` to `outer_only` if a first layer
  ever lifts; that gap peels off by hand.
- **`wall_loops 8`.** Set to wall thickness / 0.3 so a cylinder wall prints solid; 8
  covers up to about 2.4 mm.
- **`infill_wall_overlap 30 %`** (down from 50). The 50 % default over-packs solid infill
  against the wall.
- **Flow ceiling 2 mm3/s** is FlashForge's own 0.25 ASA figure - a speed limiter the
  slicer respects, not a quality setting.
- **Dry the spool.** 3DJake ASA is hygroscopic; 75-85 C for 8-12 h before a long print.

Thin coupons (0.5 mm) showed broad ripples on their flat solid infill; a 40 x 40 x 2 mm
block's top face came out clean at identical settings. So the ripples are a **thin-sheet
artefact, not over-extrusion**: a 0.5 mm sheet on a 100 C bed sits at or above ASA's
softening point (~95-105 C) and the 245 C nozzle drags it into waves. `filament_flow_ratio`
stays 1.0. Stiff parts and vertical walls are unaffected - the temperature tower's walls
were clean throughout, which is the geometry the cylinder actually uses.

## Known open items

- **Bed type is `Cool Plate`** in the process chain. The AD5M Pro ships a textured
  PEI plate; 35 C works and is proven, but the setting is arguably wrong. Flagged,
  not changed - changing it is a separate single-variable test.
- **Ironing** (`ironing_type: top`) is not in the preset. It masks the top-surface
  tweak's effect, so it is kept out of the baseline and added only for display pieces.
- **No pressure-advance tower has been run**, so the per-nozzle table in `printer/user.cfg` still
  carries 0.035 everywhere. Note the ASA filament profile overrides it to **0.05**, and that is what
  actually runs: the filament start gcode emits `SET_PRESSURE_ADVANCE ADVANCE=0.05` *after*
  `SET_NOZZLE_PA`, so there is no conflict - but a tower would settle which number is right.
- **The 11.3 mm bore still prints 1.0 mm small**, and hole compensation cannot fix it without
  loosening the pin hole (see above). **No supported explanation** - the wall-loop theory was tested
  and disproved (the bore's innermost wall lands at 5.75 mm radius at 4, 8 and 16 loops alike), and
  8.8 % is an order of magnitude beyond shrinkage or over-extrusion. Model 12.25 mm and measure;
  do not trust the extrapolation until a print confirms it.
- **The camera is armed by the machine preset's start gcode**, so prints sliced with any *other*
  machine preset leave it off, and watchers then skip their visual checks rather than switch it on.
  A one-shot `ff5/watch.py --camera on` against an idle printer covers that.
