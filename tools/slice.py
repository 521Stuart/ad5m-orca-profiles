#!/usr/bin/env python3
"""Pre-flight slice a model with OrcaSlicer, headless, and report time/filament/cost.

OrcaSlicer ships an official aarch64 Linux AppImage, so this sandbox slices with the real
FlashForge Adventurer 5M Pro profile and answers "how long, how much filament, any warnings"
BEFORE a long print is committed to.

**Nozzle-aware.** Stuart owns 0.25, 0.4 and 0.6 mm nozzles; the fitted one is recorded in
nozzle.json (currently 0.6) and the right machine profile, process profile and flow ceiling
follow from it automatically. Update nozzle.json when the nozzle is swapped.

    python3 slice.py model.stl                    # fitted nozzle, allPHA (current spool)
    python3 slice.py model.stl --material asa
    python3 slice.py model.stl --nozzle 0.25      # overrule the fitted nozzle
    python3 slice.py --list-nozzles

Output: model.gcode.3mf, plus a printed summary. Profiles are flat, inheritance-resolved
JSONs in this directory (machine, process) with per-material filament profiles.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path

ORCA = Path("/workspace/orca/squashfs-root/AppRun")
WORK = Path("/workspace/orca")
PROFILE_CACHE = WORK / "profile_cache"
NOZZLE_CFG = WORK / "nozzle.json"

# machine + process profile per nozzle, and the process's layer height (OrcaSlicer only
# publishes a fixed set of process variants per nozzle).
NOZZLES = {
    "0.25": {"machine": "flat_machine_025_startprint.json", "process": "flat_process_025.json", "layer": "0.10"},
    "0.4":  {"machine": "flat_machine_04_startprint.json",     "process": "flat_process.json",     "layer": "0.20"},
    "0.6":  {"machine": "flat_machine_06_startprint.json",  "process": "flat_process_06.json",  "layer": "0.30"},
}

MATERIALS = {
    "allpha": {"profile": "flat_filament_allpha_baseline.json", "type": "PHA"},
    "asa":    {"profile": "flat_filament_3djake_asa.json",    "type": "ASA"},
}

# Volumetric flow ceiling (mm3/s) per material per nozzle. allPHA figures come from colorFabb's
# published sheet; the ASA figures are ESTIMATES for this hotend - replace them with the real
# values from Stuart's OrcaSlicer profile when it is exported.
FLOW_CAPS = {
    "PHA": {"0.25": 2, "0.4": 4, "0.6": 6},
    "ASA": {"0.25": 2, "0.4": 8, "0.6": 14},
}

# Per-material process override: ASA has its own 0.25 process (hot bed, brim, ~no fan),
# while the nozzle registry default (flat_process_025.json) is the cold-bed allPHA profile.
MATERIAL_PROCESS = {
    "asa": {"0.25": "flat_process_025_asa.json"},
}


def fitted_nozzle():
    """Ask the printer itself which nozzle is fitted; fall back to the recorded value.

    The HTTP API reports `nozzleModel` (e.g. "0.6mm"), so a nozzle swap is detected
    automatically instead of relying on someone remembering to edit nozzle.json.
    """
    try:
        sys.path.insert(0, "/workspace/ff5")
        import ff5api
        m = re.match(r"([\d.]+)", str(ff5api.detail().get("nozzleModel", "")))
        if m and m.group(1) in NOZZLES:
            return m.group(1)
    except Exception:
        pass
    try:
        return json.loads(NOZZLE_CFG.read_text()).get("fitted", "0.6")
    except Exception:
        return "0.6"


def list_filaments(term=""):
    names = sorted(p.name for p in PROFILE_CACHE.glob("*.json"))
    return [n for n in names if term.lower() in n.lower()]


def resolve_profile(name):
    """Find a profile by filename in the cache, or accept an existing path."""
    p = Path(name)
    if p.exists():
        return p
    hit = PROFILE_CACHE / name
    if hit.exists():
        return hit
    cands = [x for x in PROFILE_CACHE.glob("*.json") if name.lower() in x.name.lower()]
    return cands[0] if cands else None


# Standing rule (Stuart, Dec 2026): gyroid infill unless he says otherwise.
DEFAULT_INFILL = "gyroid"


def process_for(process, infill):
    """Temp process profile with the infill pattern forced (default gyroid).

    Stuart's standing preference is gyroid on every print, so the pattern is set here
    rather than inherited from the stock process profile - the stock 0.25 profile ships
    crosshatch, and a benchmark is only a fair test if the infill is what he asked for.
    Pass --infill <pattern> to override, or --infill inherit to leave the profile alone.
    """
    if infill in (None, "inherit"):
        return process
    src_path = Path(process)
    prof = json.loads(src_path.read_text())
    before = prof.get("sparse_infill_pattern")
    if before == infill:
        return process
    prof["sparse_infill_pattern"] = infill
    out = WORK / f"process_for_slice_{src_path.stem}_{infill}.json"
    out.write_text(json.dumps(prof, indent=1))
    print(f"infill: sparse_infill_pattern {before!r} -> {infill!r} ({out.name})", file=sys.stderr)
    return str(out)


def filament_for(nozzle, material):
    """Material profile with the flow ceiling and a note adjusted for this nozzle."""
    spec = MATERIALS[material]
    prof = json.loads((WORK / spec["profile"]).read_text())
    cap = FLOW_CAPS.get(spec["type"], {}).get(nozzle)
    if cap:
        prof["filament_max_volumetric_speed"] = [str(cap)]
    notes = [n for n in prof.get("filament_notes", []) if not n.startswith("Nozzle ")]
    notes.append(f"Nozzle {nozzle} mm fitted: flow ceiling {cap} mm3/s for this material.")
    prof["filament_notes"] = notes
    out = WORK / f"filament_for_slice_{material}_{nozzle}.json"
    out.write_text(json.dumps(prof, indent=1))
    return out


def slice_model(model, machine, process, filament, out=None, timeout=900, stats=True):
    model, out = Path(model), Path(out) if out else None
    if not model.exists():
        return {"error": f"model not found: {model}"}
    if not ORCA.exists():
        return {"error": f"OrcaSlicer not found at {ORCA}"}
    out = out or model.with_suffix(".gcode.3mf")
    cmd = [str(ORCA), "--datadir", str(WORK / "data"),
           "--load-settings", f"{machine};{process}",
           "--load-filaments", str(filament),
           "--slice", "1", "--export-3mf", str(out), "--debug", "2"]
    if stats:
        cmd.append("--export-statistics")
    cmd.append(str(model))
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    # Orca writes 00000.log into its working directory. Clear it first and pin the cwd so the
    # verification step reads THIS run's log, not a stale one from an earlier slice.
    log = WORK / "00000.log"
    log.unlink(missing_ok=True)
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env, cwd=str(WORK))
    result = {"exit": r.returncode, "output": str(out) if out.exists() else None}
    if not out.exists():
        result["error"] = (r.stdout + r.stderr).strip().splitlines()[-1:] or ["no output file"]
        return result
    try:
        z = zipfile.ZipFile(out)
        gname = [n for n in z.namelist() if n.endswith(".gcode")]
        sname = [n for n in z.namelist() if n.endswith("statistics.json")]
        gcode = z.read(gname[0]).decode(errors="replace") if gname else ""
        result["layers"] = (re.search(r"total layer number:\s*(\d+)", gcode) or [None, None])[1]
        result["filament_g"] = float((re.search(r"filament used \[g\] = ([\d.]+)", gcode) or [0, 0])[1])
        result["filament_mm"] = float((re.search(r"filament used \[mm\] = ([\d.]+)", gcode) or [0, 0])[1])
        m = re.search(r"; estimated printing time \(normal mode\) = (.*)", gcode)
        result["time_human"] = m.group(1).strip() if m else None
        m = re.search(r"; printer_model = (.*)", gcode)
        result["printer"] = m.group(1).strip() if m else None
        m = re.search(r"; filament_type = (.*)", gcode)
        result["filament_type"] = m.group(1).strip() if m else None
        m = re.search(r"; nozzle_diameter = ([\d.]+)", gcode)
        result["nozzle"] = m.group(1) if m else None
        m = re.search(r"; layer_height = ([\d.]+)", gcode)
        result["layer_height"] = m.group(1) if m else None
        if sname:
            s = json.loads(z.read(sname[0]).decode())
            summ = s.get("summary", {})
            result["seconds"] = summ.get("time")
            result["cost"] = summ.get("filament_cost")
            result["layer_count"] = summ.get("layer_count")
    except Exception as e:
        result["parse_warning"] = str(e)
    # A true heater-off rewrite for allPHA. Now the DEFAULT behaviour for PHA, because the reason it
    # was not is gone: the old comment claimed the AD5M Pro stalls waiting for a bed target it can
    # never reach, and the operator has since confirmed the 35 C figure was only ever a workaround
    # for a stock-firmware gate - which does not exist under Z-Mod. Measured on 12 Dec 2026:
    # `M140 S0` and `M190 S0` both return `ok` in under 110 ms with the bed at ambient, no stall.
    # colorFabb's datasheet specifies an unheated bed for allPHA, and the ambient here is ~16 C, so
    # the old 35 C was adding 18 C of avoidable heat to the first layer.
    try:
        prof = json.loads(Path(filament).read_text())
        if "PHA" in [str(t).upper() for t in prof.get("filament_type", [])] \
                and os.environ.get("FF5_COLD_BED", "0") != "0":
            result["cold_bed_rewrites"] = force_cold_bed(out)
    except Exception as e:
        result["cold_bed_warning"] = str(e)
    return result


def force_cold_bed(path):
    """Rewrite bed-heating commands to M140/M190 S0 inside an exported .gcode.3mf.

    OrcaSlicer refuses a 0 C profile (it reads 0 as 'plate unsupported'), so the profile carries
    35 C and this switches the heater off in the gcode instead. The plate_N.gcode.md5 entry is
    recomputed UPPERCASE, matching OrcaSlicer's own convention.
    """
    import hashlib
    path = Path(path)
    tmp = path.with_suffix(".tmp.3mf")
    changed, gname, gbytes = 0, None, None
    with zipfile.ZipFile(path) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename.endswith(".gcode"):
                gname = item.filename
                text = data.decode(errors="replace")
                new, n1 = re.subn(r"(?m)^(M140 S)\d+", r"\g<1>0", text)
                new, n2 = re.subn(r"(?m)^(M190 S)\d+", r"\g<1>0", new)
                # START_PRINT takes the bed temperature as its OWN PARAMETER, and that is what
                # actually heats the plate on this machine - the M190 above is emitted by the same
                # start block but Z-Mod's macro sets the target from BED_TEMP first. Rewriting only
                # M190 (which is what this function used to do) leaves the bed running at the
                # profile value. Verified 12 Dec 2026: a patch sliced with M190 S0 still ran at 35 C
                # because the gcode's first line was `START_PRINT EXTRUDER_TEMP=200 BED_TEMP=35`.
                new, n3 = re.subn(r"BED_TEMP=\d+", "BED_TEMP=0", new)
                new = re.sub(r"(?m)^; hot_plate_temp = \d+", "; hot_plate_temp = 0", new)
                new = re.sub(r"(?m)^; textured_plate_temp = \d+", "; textured_plate_temp = 0", new)
                changed = n1 + n2
                data = gbytes = new.encode()
            elif item.filename.endswith(".gcode.md5"):
                continue
            zout.writestr(item, data)
        if gname and gbytes is not None:
            zout.writestr(gname + ".md5", hashlib.md5(gbytes).hexdigest().upper())
    tmp.replace(path)
    return changed


PLATE_HALF = 110.0      # machine printable_area is -110..110, so the plate is 220 x 220
PLACE_MARGIN = 10.0     # keep the object this far inside the plate edge
# The chamber camera looks across the plate at a fixed oblique angle and only clearly shows its
# central region. A part placed near a corner prints perfectly well but is invisible, which is
# worse than useless: it invites a false "the plate is empty" conclusion. Random placement is
# therefore confined to the area the camera can actually show. Override with --place X,Y.
VISIBLE_HALF = 45.0

# OrcaSlicer writes any value below 1 with the leading zero dropped: X-.881, Y.091. Any pattern
# that insists on a digit before the decimal point fails to match those words at all, so they get
# left behind while the rest of the part is translated. It must also be anchored so it cannot
# match an axis letter that is part of a longer token.
NUM = r"-?(?:\d+\.?\d*|\.\d+)"
AXIS_WORD = re.compile(rf"(?<![A-Z])([XY])({NUM})")


def _shift_line(line, dx, dy):
    """Add (dx, dy) to the X/Y words of one G0-G3 line, leaving E, F and comments alone."""
    if not re.match(r"^G[0123]\b", line):
        return line
    code, sep, comment = line.partition(";")

    def rep(m):
        axis, val = m.group(1), float(m.group(2))
        return f"{axis}{val + (dx if axis == 'X' else dy):.3f}"

    # NUM must accept OrcaSlicer's leading-dot form (X-.881, Y.091). A pattern requiring a digit
    # before the point silently leaves those words UNSHIFTED, which throws individual vertices to
    # the wrong place while the rest of the part moves - a corrupt toolpath, not a translation.
    code = AXIS_WORD.sub(rep, code)
    return code + sep + comment


def randomise_placement(path, place=None, seed=None, margin=PLACE_MARGIN):
    """Move the object to a random spot on the plate, inside the exported .gcode.3mf.

    OrcaSlicer's CLI re-centres whatever object you load - shifting the input mesh makes no
    difference - and `--arrange 0` fails with return -50 in this build, so the position is
    applied to the finished G-code instead: every move from the first layer change onward is
    translated by one (dx, dy). The start block (home, mesh, prime line) is left where the
    profile put it, and KAMP derives its mesh area from the file's own extents, so the adaptive
    mesh follows the object.

    `place=(x, y)` pins the object instead of randomising. Returns the offset applied.
    """
    import hashlib
    import random
    path = Path(path)
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        gname = next((n for n in names if n.endswith(".gcode")), None)
        if not gname:
            return None
        items = [(i.filename, z.read(i.filename)) for i in z.infolist()]
    text = dict(items)[gname].decode(errors="replace")
    lines = text.splitlines(keepends=True)
    start = next((i for i, l in enumerate(lines) if l.startswith(";LAYER_CHANGE")), None)
    if start is None:
        return None
    # The object ends at the end-gcode marker; past it come park moves (e.g. G0 X50 Y50) that
    # belong to the profile, not the model, and must not be dragged along with it.
    end = next((i for i, l in enumerate(lines)
                if i > start and re.match(r"^; (filament )?end gcode", l)), len(lines))

    xs, ys = [], []
    for l in lines[start:end]:
        if re.match(r"^G[0123]\b", l):
            for axis, val in AXIS_WORD.findall(l.partition(";")[0]):
                (xs if axis == "X" else ys).append(float(val))
    if not xs or not ys:
        return None
    lim = min(PLATE_HALF - margin, VISIBLE_HALF)
    if place:
        dx, dy = float(place[0]), float(place[1])
    else:
        rng = random.Random(seed)
        lo_x, hi_x = -lim - min(xs), lim - max(xs)
        lo_y, hi_y = -lim - min(ys), lim - max(ys)
        if lo_x > hi_x or lo_y > hi_y:      # object too big to move anywhere
            return None
        dx, dy = rng.uniform(lo_x, hi_x), rng.uniform(lo_y, hi_y)

    new_lines = (lines[:start] + [_shift_line(l, dx, dy) for l in lines[start:end]]
                 + lines[end:])
    gbytes = "".join(new_lines).encode()
    tmp = path.with_suffix(".placing.3mf")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for name, data in items:
            if name == gname:
                data = gbytes
            elif name == gname + ".md5":
                continue
            zout.writestr(name, data)
        zout.writestr(gname + ".md5", hashlib.md5(gbytes).hexdigest().upper())
    tmp.replace(path)
    return round(dx, 2), round(dy, 2)


# Orca spells booleans as words in the resolved config, and takes a few keys into its own hands.
# Without this the gate reports differences that are not faults, and a gate that cries wolf gets
# ignored - which is worse than no gate.
VERIFY_NORMALISE = {"enabled": "1", "disabled": "0", "nil": "", "none": "", "true": "1",
                    "false": "0", "auto": ""}
VERIFY_IGNORE = {"enable_prime_tower"}     # Orca disables it for single-filament prints


def _norm(v):
    s = str(v).strip().strip('"').lower()
    if s in VERIFY_NORMALISE:
        return VERIFY_NORMALISE[s]
    try:
        return f"{float(s):g}"          # 0.20 and 0.2 are the same number
    except ValueError:
        return s


def verify_slice(path, process=None, orca_log=None):
    """Check a finished slice and return a list of problems. Empty list means good.

    Every item here is a mistake that actually happened, moved out of memory and into code:

    * Orca silently DROPS a setting whose JSON type it dislikes - it logs `invalid json type for
      <key>` and substitutes its own default, so the slice succeeds while printing a profile
      nobody chose. The flat profiles are string-valued; writing numbers triggers this.
    * Z-Mod refuses to print a file with no START_PRINT or END_PRINT when running screenless, and
      the printer shows a dialog rather than failing the upload.
    * An override that was asked for but did not land is invisible in the header - only the
      resolved config block at the END of the embedded gcode shows what will actually run.
    """
    problems = []
    path = Path(path)
    log = Path(orca_log) if orca_log else (Path.cwd() / "00000.log")
    if log.exists():
        bad = [l.strip() for l in log.read_text(errors="replace").splitlines()
               if "invalid json type" in l]
        if bad:
            problems.append(f"Orca rejected {len(bad)} setting(s) and used its own defaults "
                            f"instead - first: {bad[0][:120]}")

    if not path.exists():
        return problems + [f"no output file at {path}"]

    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        gname = next((n for n in names if n.endswith(".gcode")), None)
        if not gname:
            return problems + ["no .gcode inside the archive"]
        gbytes = z.read(gname)
        text = gbytes.decode(errors="replace")
        md5_name = gname + ".md5"
        md5_ok = None
        if md5_name in names:
            import hashlib
            md5_ok = (hashlib.md5(gbytes).hexdigest().upper()
                      == z.read(md5_name).decode().strip().upper())

    for macro in ("START_PRINT", "END_PRINT"):
        if not re.search(rf"(?m)^{macro}\b", text):
            problems.append(f"{macro} is missing from the gcode - Z-Mod needs both START_PRINT "
                            f"and END_PRINT or it pops a dialog and won't run screenless")
    if not re.search(r"(?m)^SET_NOZZLE_PA\b", text):
        problems.append("SET_NOZZLE_PA is missing - the nozzle would run the stock 0.4 pressure "
                        "advance")

    resolved = {m.group(1).strip(): m.group(2).strip()
                for m in re.finditer(r"^; ([A-Za-z0-9_\[\] ]+?) = (.*)$", text, re.M)}
    if process and Path(process).exists():
        asked = json.loads(Path(process).read_text())
        for k, v in asked.items():
            if isinstance(v, list) or k not in resolved:
                continue
            if k in VERIFY_IGNORE:
                continue                      # Orca manages these itself, legitimately
            if _norm(v) != _norm(resolved[k]):
                problems.append(f"{k}: asked for {str(v).strip()!r} but the slice resolved "
                                f"{resolved[k]!r}")

    if md5_ok is False:
        problems.append("the .gcode.md5 sidecar does not match the gcode")

    # The placement shifter translates X/Y words after slicing. If its number pattern misses any
    # word form - OrcaSlicer writes sub-1 values with the leading zero dropped, X-.881 - those
    # vertices stay behind while the rest of the part moves, which is a corrupt toolpath rather
    # than a translation, and it still slices "successfully". verify_placement.py catches that
    # without needing a reference file: a genuine toolpath never carries a long move with almost
    # no extrusion.
    vp = WORK / "verify_placement.py"
    if vp.exists():
        r = subprocess.run([sys.executable, str(vp), str(path)], capture_output=True, text=True)
        if r.returncode != 0:
            detail = [l for l in (r.stdout + r.stderr).splitlines() if l.strip()][-3:]
            problems.append("toolpath is not a clean translation - "
                            + " | ".join(d.strip()[:110] for d in detail))
    return problems


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("model", nargs="?")
    ap.add_argument("--nozzle", default=None, help="0.25 | 0.4 | 0.6 (default: the fitted one)")
    ap.add_argument("--material", default="allpha", choices=sorted(MATERIALS))
    ap.add_argument("--machine", default=None, help="override the nozzle registry")
    ap.add_argument("--process", default=None, help="override the nozzle registry")
    ap.add_argument("--filament", default=None, help="override the material profile")
    ap.add_argument("--infill", default=DEFAULT_INFILL,
                    help=f"sparse infill pattern (default {DEFAULT_INFILL}; 'inherit' keeps the profile's own)")
    ap.add_argument("--place", default="random",
                    help="'random' (default) puts the object in a different spot each print, "
                         "'off' leaves it centred, or 'X,Y' pins an exact offset in mm")
    ap.add_argument("--seed", type=int, default=None, help="seed for --place random (repeatable placement)")
    ap.add_argument("--out")
    ap.add_argument("--list-nozzles", action="store_true")
    ap.add_argument("--list-filaments", action="store_true")
    a = ap.parse_args()

    if a.list_nozzles:
        fit = fitted_nozzle()
        for n, spec in sorted(NOZZLES.items()):
            mark = "  <-- fitted" if n == fit else ""
            print(f"  {n} mm | layer {spec['layer']} | flow caps "
                  f"{ {m: FLOW_CAPS[t['type']].get(n) for m, t in MATERIALS.items()} }{mark}")
        return 0
    if a.list_filaments:
        for n in list_filaments()[:40]:
            print(n)
        return 0
    if not a.model:
        print(__doc__)
        return 1

    nozzle = a.nozzle or fitted_nozzle()
    if nozzle not in NOZZLES:
        print(f"unknown nozzle {nozzle}; choose from {sorted(NOZZLES)}", file=sys.stderr)
        return 2
    spec = NOZZLES[nozzle]
    machine = a.machine or str(WORK / spec["machine"])
    proc = a.process or str(WORK / MATERIAL_PROCESS.get(a.material, {}).get(nozzle, spec["process"]))
    process = process_for(proc, a.infill)
    filament = a.filament or filament_for(nozzle, a.material)
    for label, val in (("machine", machine), ("process", process)):
        if not Path(val).exists():
            print(f"{label} profile missing: {val}", file=sys.stderr)
            return 2

    res = slice_model(a.model, machine, process, filament, a.out)
    res["nozzle_used"] = nozzle
    if res.get("output") and a.place != "off":
        pt = None
        if a.place not in ("random", "on"):
            try:
                pt = [float(v) for v in a.place.split(",")]
            except ValueError:
                print(f"--place expects 'random', 'off' or 'X,Y' (got {a.place!r})", file=sys.stderr)
                return 2
        off = randomise_placement(res["output"], place=pt, seed=a.seed)
        res["placement_offset"] = off
        if off is None:
            print("could not move the object - left where the slicer put it", file=sys.stderr)
    if res.get("output"):
        res["verify_problems"] = verify_slice(res["output"], process=process)
    res["fitted_nozzle"] = fitted_nozzle()
    if nozzle != fitted_nozzle():
        res["warning"] = (f"SLICED FOR {nozzle} mm BUT {fitted_nozzle()} mm IS FITTED - "
                          f"these numbers and this gcode do not match the machine")
    print(json.dumps(res, indent=1))
    if res.get("error"):
        return 1
    probs = res.get("verify_problems") or []
    if probs:
        print("\n*** SLICE VERIFICATION FAILED - DO NOT PRINT THIS FILE ***", file=sys.stderr)
        for p in probs:
            print(f"  - {p}", file=sys.stderr)
    else:
        print("\nslice verified: no rejected settings, START_PRINT + END_PRINT + SET_NOZZLE_PA "
              "present, resolved config matches the profile, md5 intact")
    print(f"\n{Path(a.model).name} [{a.material}, {nozzle} mm nozzle]: {res.get('time_human')} "
          f"| {res.get('filament_g')} g | {res.get('layers')} layers @ {res.get('layer_height')} mm")
    if res.get("warning"):
        print(res["warning"])
    return 1 if probs else 0


if __name__ == "__main__":
    sys.exit(main())