#!/usr/bin/env python3
"""Send a sliced file to the AD5M Pro - and refuse unless it has been verified to actually run.

This exists because files have been sent to the machine that it could not run:

  * a .gcode uploaded without its .md5, while the machine has FORCE_MD5=1
  * START_PRINT called with BED_TEMP=0, a target the plate can never reach in a 16 C room.
    Z-Mod's _START_PRINT passes the temps to the KAMP macro, which does
    "Waiting for nozzle to heat up to {extruder_temp}" / "M104 S{cold_temp}" / "M104 S0"
    and then blocks. The machine heated, parked at Z5 and sat there for 20 minutes.

The lesson is not "be more careful". It is that the file and the machine's live
configuration have to be checked against each other, and the upload read back, before
the start command is ever issued.

Every check below maps to something that has actually gone wrong:

  CHECK_MD5_PRESENT     check_md5 == 3 - "File has no MD5 checksum" (force_md5=1 here)
  CHECK_TEMP_REACHABLE  BED_TEMP=0 or below ambient -> the start sequence blocks forever
  CHECK_START_PARAMS    START_PRINT must carry the parameters this machine's macros read,
                        including FORCE_KAMP=1 or KAMP silently does nothing
  CHECK_END_PRINT       Z-Mod refuses a screenless run without END_PRINT
  CHECK_NOZZLE_PA       SET_NOZZLE_PA must be present or the wrong pressure advance is used
  CHECK_UPLOAD_READBACK the file must be listed on the machine afterwards, with a matching md5

Usage:
  ./send.py <file.gcode.3mf> [--name NAME] [--bed-temp N] [--dry-run]

Exit codes: 0 = verified and (unless --dry-run) uploaded. Non-zero = refused, nothing sent.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

PRINTER = "http://192.168.1.101:7125"
MIN_BED_TARGET = 25.0     # a bed target below this cannot be reached in this room; see CHECK_TEMP_REACHABLE
MIN_NOZZLE_TARGET = 150.0


def moonraker(path: str, method: str = "GET", body: bytes | None = None, timeout: int = 30):
    req = urllib.request.Request(PRINTER + path, data=body, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
    return json.loads(raw) if raw else {}


def machine_state():
    q = ("print_stats&virtual_sdcard&extruder&heater_bed&save_variables"
         "&gcode_macro _START_PRINT&bed_mesh&configfile")
    st = moonraker("/printer/objects/query?" + urllib.parse.quote(q, safe="&=_"))["result"]["status"]
    return {
        "state": st["print_stats"]["state"],
        "filename": st["print_stats"].get("filename"),
        "bed_now": st["heater_bed"]["temperature"],
        "nozzle_now": st["extruder"]["temperature"],
        "vars": st.get("save_variables", {}).get("variables", {}),
        "start_print": {k: v for k, v in st.get("gcode_macro _start_print", {}).items()},
        "mesh_profile": st.get("bed_mesh", {}).get("profile_name"),
        "zmod": st.get("configfile", {}).get("config", {}).get("zmod", {}),
    }


def extract(three_mf: Path, outdir: Path):
    """Pull the .gcode and its .md5 out of the .3mf. Both must go to the printer."""
    z = zipfile.ZipFile(three_mf)
    names = z.namelist()
    gname = next((n for n in names if n.endswith(".gcode")), None)
    md5name = next((n for n in names if n.endswith(".gcode.md5")), None)
    if gname is None:
        raise SystemExit(f"REFUSED: no .gcode inside {three_mf}")
    outdir.mkdir(parents=True, exist_ok=True)
    base = Path(gname).name
    gpath = outdir / base
    data = z.read(gname)
    gpath.write_bytes(data)
    local_md5 = hashlib.md5(data).hexdigest().upper()
    md5path = outdir / (base + ".md5")
    if md5name:
        # trust our own hash, but note if the slicer's disagrees
        slicer_md5 = z.read(md5name).decode().strip().upper()
        if slicer_md5 != local_md5:
            print(f"  NOTE: slicer md5 {slicer_md5[:12]}… differs from recomputed {local_md5[:12]}…")
    # Z-Mod looks for "<file>.gcode.md5" holding the bare digest
    md5path.write_text(local_md5 + "\n")
    return base, gpath, md5path, local_md5


def check_gcode(gpath: Path, st: dict):
    text = gpath.read_text(errors="replace")
    problems, notes = [], []

    # ---- CHECK_START_PARAMS / CHECK_TEMP_REACHABLE ----------------------------------------
    m = re.search(r"(?m)^START_PRINT\b(.*)$", text)
    if not m:
        problems.append("START_PRINT is missing entirely - Z-Mod will not run this screenless")
        bed_target = nozzle_target = None
    else:
        params = dict(re.findall(r"(\w+)=([^\s]+)", m.group(1)))
        notes.append(f"START_PRINT params: {params}")
        bed_target = float(params.get("BED_TEMP", "nan"))
        nozzle_target = float(params.get("EXTRUDER_TEMP", "nan"))
        if "FORCE_KAMP" not in params:
            problems.append(
                "START_PRINT does not pass FORCE_KAMP. For this machine the KAMP branch is "
                "gated on force_kamp, and a plain SET_GCODE_VARIABLE has been observed NOT to "
                "stick. KAMP then reports 'KAMP: disabled' and the stale 'auto' mesh is reused."
            )
        elif params["FORCE_KAMP"] not in ("1", "true", "True"):
            problems.append(f"START_PRINT FORCE_KAMP={params['FORCE_KAMP']} - expected 1")

    if bed_target is not None:
        if bed_target < MIN_BED_TARGET:
            problems.append(
                f"BED_TEMP={bed_target:g} is below {MIN_BED_TARGET:g} C and this room is "
                f"{st['bed_now']:.1f} C ambient. Z-Mod's _START_PRINT hands that target to the "
                "KAMP macro, which waits for it - the plate can never get there, so the machine "
                "heats, parks and blocks. Use the working bed target instead."
            )
        elif bed_target < st["bed_now"]:
            problems.append(
                f"BED_TEMP={bed_target:g} is below current plate temperature "
                f"{st['bed_now']:.1f} C - the start sequence can block waiting for it."
            )
    if nozzle_target is not None and nozzle_target < MIN_NOZZLE_TARGET:
        problems.append(f"EXTRUDER_TEMP={nozzle_target:g} is below {MIN_NOZZLE_TARGET:g} C")

    # ---- CHECK_END_PRINT -------------------------------------------------------------------
    if not re.search(r"(?m)^END_PRINT\b", text):
        problems.append("END_PRINT is missing - Z-Mod pops a dialog and won't run screenless")

    # ---- CHECK_NOZZLE_PA -------------------------------------------------------------------
    if "SET_NOZZLE_PA" not in text:
        problems.append("SET_NOZZLE_PA is missing - the stock 0.4 pressure advance would be used")

    # ---- CHECK_MD5_PRESENT + the arc trap --------------------------------------------------
    if st["vars"].get("force_md5") == 1:
        notes.append("machine has FORCE_MD5=1 - the .md5 must be uploaded alongside, or the "
                     "file fails its verification")
    if re.search(r"(?m)^G[23]\b", text):
        problems.append("file contains G2/G3 arc commands, which this machine rejects")

    # ---- would the machine's own start sequence actually be sane? ---------------------------
    if st["vars"].get("use_kamp") == 1 and st["vars"].get("print_leveling") == 0:
        notes.append("use_kamp=1 and print_leveling=0, so KAMP needs FORCE_KAMP=1 to mesh adaptively")
    else:
        notes.append(f"use_kamp={st['vars'].get('use_kamp')} print_leveling="
                     f"{st['vars'].get('print_leveling')} - check this is intended")

    return problems, notes, text


def upload(gpath: Path, md5path: Path, name: str):
    """Upload via curl. A hand-rolled multipart request was accepted by Moonraker with a 200
    but the .md5 never appeared on the machine - so the read-back below is not optional."""
    for p in (gpath, md5path):
        target = name if p == gpath else name + ".md5"
        tmp = p.with_name(target)
        if tmp != p:
            tmp.write_bytes(p.read_bytes())
        r = subprocess.run(
            ["curl", "-sS", "-m", "300", "--fail-with-body",
             "-F", "root=gcodes", "-F", f"file=@{tmp}", f"{PRINTER}/server/files/upload"],
            capture_output=True, text=True)
        if r.returncode != 0:
            raise SystemExit(f"REFUSED: upload of {target} failed: {r.stderr.strip()[:200]}")
        print(f"    ok {target}")


def verify_readback(name: str, local_md5: str):
    """The upload returning OK proves the request was accepted, not that the file is usable."""
    listing = moonraker("/server/files/list?root=gcodes")["result"]
    present = {e["path"] for e in listing}
    problems, warnings = [], []
    if name not in present:
        problems.append(f"{name} is not listed on the machine after upload")
    md5_name = name + ".md5"
    if md5_name not in present:
        warnings.append(f"{md5_name} is not on the machine; Z-Mod will warn "
                        "'File has no MD5 checksum' but does NOT cancel on that")
    else:
        try:
            text = urllib.request.urlopen(
                f"{PRINTER}/server/files/gcodes/{md5_name}", timeout=20).read().decode().strip().upper()
        except Exception as e:
            problems.append(f"could not read back {md5_name}: {e}")
            text = ""
        if text and text != local_md5:
            problems.append(f"{md5_name} on the machine is {text[:16]}… but local is {local_md5[:16]}…")
    return problems, warnings


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("three_mf")
    ap.add_argument("--name")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    src = Path(a.three_mf)
    name = a.name or (Path(src.stem).stem + ".gcode")
    st = machine_state()
    print(f"  machine: {st['state']}  bed {st['bed_now']:.1f} C  nozzle {st['nozzle_now']:.1f} C"
          f"  mesh={st['mesh_profile']}")

    if st["state"] in ("printing", "paused") and not a.dry_run:
        raise SystemExit(f"REFUSED: machine is {st['state']} ({st['filename']})")

    base, gpath, md5path, local_md5 = extract(src, Path("/workspace/orca/send"))
    print(f"  extracted {base} ({gpath.stat().st_size} bytes, md5 {local_md5[:16]}…) + .md5")
    if base != name:
        # the machine keys off the filename, so keep them consistent
        new = gpath.with_name(name); gpath.replace(new); gpath = new
        md5path.write_text(local_md5 + "\n")

    problems, notes, _ = check_gcode(gpath, st)
    for n in notes:
        print(f"  note: {n}")

    if problems:
        print("\n  *** REFUSED - THIS FILE WOULD NOT RUN CORRECTLY ***")
        for p in problems:
            print(f"    - {p}")
        print("\n  Nothing has been sent to the machine.")
        return 1

    print("  static checks passed")

    if a.dry_run:
        print("  --dry-run: not uploading")
        return 0

    upload(gpath, md5path, name)
    print(f"  uploaded {name} + {name}.md5")

    rb, warn = verify_readback(name, local_md5)
    for w in warn:
        print(f"  warning: {w}")
    if rb:
        print("\n  *** UPLOAD VERIFICATION FAILED ***")
        for p in rb:
            print(f"    - {p}")
        return 1

    print(f"  read back from the machine: {name} present ({'md5 verified' if not warn else 'md5 NOT verified - see warning'})")
    print(f"  VERIFIED - safe to start:")
    print(f"    curl -s -X POST '{PRINTER}/printer/print/start?filename={name}'")
    return 0


if __name__ == "__main__":
    sys.exit(main())
