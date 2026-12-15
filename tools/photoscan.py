#!/usr/bin/env python3
"""Carve a printable solid from several photos of one part on a turntable.

This is silhouette carving (a visual hull), not photogrammetry. You photograph the part on a
turntable against a plain background, one shot per known angle step, camera fixed. Every voxel
that falls inside the part's silhouette in *every* view survives; the rest is cut away.

    python3 photoscan.py shots/ --step 15 --height-mm 42 --out part.stl

What it gets right: overall shape, length, width, height, taper, steps.
What it cannot see: anything that is not reachable by a straight line from outside - bolt holes,
recesses, undercuts, hollows. Those get filled in solid. A hole has to be added afterwards.

Scale comes from one real dimension. Height is the safe one on a turntable, because it does not
change as the part turns; give --height-mm (calipers). Everything else follows from the pixels.

Verified against synthetic views of a known shape; a real turntable run will need a first test to
check the background thresholding and the rotation centre.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import phototrace as pt   # tested Otsu + component + border heuristics


def mask_from(path: Path, invert: bool) -> np.ndarray:
    """Silhouette mask for one photo, using phototrace's tested thresholding."""
    im = Image.open(path).convert("RGB")
    if max(im.size) > pt.MAX_SIDE:
        im.thumbnail((pt.MAX_SIDE, pt.MAX_SIDE), Image.LANCZOS)
    gray = np.asarray(im.convert("L"))
    thresh = pt.otsu(gray)
    best = None
    for name, m in (("dark", gray <= thresh), ("light", gray > thresh)):
        if invert and name != "light":
            continue
        comp = pt.largest_component(m)
        if comp.sum() / comp.size < pt.MIN_AREA_FRACTION:
            continue
        key = (pt.touches_border(comp), comp.sum())
        if best is None or key < best[0]:
            best = (key, comp)
    if best is None:
        raise SystemExit(f"could not separate the part from the background in {path.name}")
    return best[1]


def carve(masks: list[np.ndarray], angles_deg: list[float], height_mm: float,
          max_width_px: int, res: int = 160, erode: int = 1):
    """Intersect the photos' silhouettes over a voxel grid; return occupancy + geometry."""
    h, w = masks[0].shape
    # scale from the object's height, which is view-invariant on a turntable
    heights = [int(np.ptp(np.nonzero(m)[0]) + 1) for m in masks]
    width_px = [int(np.ptp(np.nonzero(m)[1]) + 1) for m in masks]
    height_px = max(heights)
    px_per_mm = height_px / height_mm
    H_mm = height_mm
    W_mm = max(width_px) / px_per_mm
    print(f"  scale: {px_per_mm:.2f} px/mm  |  object {W_mm:.1f} x {W_mm:.1f} x {H_mm:.1f} mm (w x d x h)")

    # voxel centres. The grid is padded past the part so the surface closes instead of being
    # sliced open where the part touches the bounding box.
    pad = 1.12
    pad_z = H_mm * 0.08          # a margin under the base too, or the bottom stays open
    nz = res
    nx = ny = max(8, int(round(res * W_mm / H_mm)))
    W_grid = W_mm * pad
    H_grid = H_mm + 2 * pad_z
    xs = (np.arange(nx) + 0.5) * (W_grid / nx) - W_grid / 2
    zs = (np.arange(nz) + 0.5) * (H_grid / nz) - pad_z
    X, Z = np.meshgrid(xs, zs, indexing="xy")
    keys_y = np.arange(ny) * (W_grid / ny) - W_grid / 2

    if erode:
        m2 = []
        for m in masks:
            e = m.copy()
            for _ in range(erode):
                e = (e & np.roll(e, 1, 0) & np.roll(e, -1, 0)
                     & np.roll(e, 1, 1) & np.roll(e, -1, 1))
                e[:1] = e[-1:] = False
                e[:, :1] = e[:, -1:] = False
            m2.append(e)
        masks = m2

    inside = np.ones((nz, nx, ny), dtype=bool)
    for m, deg in zip(masks, angles_deg):
        ys, xs_ = np.nonzero(m)
        y0, y1 = ys.min(), ys.max()
        cx = (xs_.min() + xs_.max()) / 2.0        # turntable axis in this frame
        th = np.deg2rad(deg)
        # rotate the voxel grid by -theta, then read the mask at the projected pixel
        for j, y in enumerate(keys_y):
            u = X * np.cos(-th) - y * np.sin(-th)     # world x after un-rotation
            px = cx + u * px_per_mm
            pv = (y1 - (Z * px_per_mm))               # image row: bottom of the mask is z = 0
            pi = np.clip(px.astype(np.int32), 0, w - 1)
            pj = np.clip(pv.astype(np.int32), 0, h - 1)
            inside[:, :, j] &= m[pj, pi]
    deltas = np.array([angles_deg[i + 1] - angles_deg[i] for i in range(len(angles_deg) - 1)] or [360.0])
    if len(angles_deg) < 24:
        print(f"  warning: only {len(angles_deg)} views - expect blurred detail between them "
              f"(largest gap {max(deltas):.0f} deg)")

    from skimage import measure
    import trimesh
    vol = inside.astype(np.float32)
    vx = W_grid / nx
    dz = H_grid / nz
    verts, faces, _, _ = measure.marching_cubes(vol, level=0.5, spacing=(dz, vx, vx))
    # marching cubes works in array-axis order (z, x, y) and returns index*spacing, so shift
    # back to world mm: put the axes in x, y, z and put the base back at z = 0
    verts = np.column_stack([verts[:, 1] - W_grid / 2 + vx / 2,
                             verts[:, 2] - W_grid / 2 + vx / 2,
                             verts[:, 0] - pad_z + dz / 2])
    mesh = trimesh.Trimesh(vertices=verts, faces=faces)
    if mesh.volume < 0:            # marching cubes can wind the surface inwards
        mesh.invert()
    mesh.fill_holes()
    mesh.process(validate=True)
    return mesh, px_per_mm, (W_mm, H_mm)


def main() -> int:
    ap = argparse.ArgumentParser(description="Carve a solid from turntable photos.")
    ap.add_argument("shots", help="folder of photos, in turntable order")
    ap.add_argument("--step", type=float, default=15.0, help="degrees between shots (default 15)")
    ap.add_argument("--height-mm", type=float, required=True,
                    help="real height of the part in mm (calipers) - sets the scale")
    ap.add_argument("--out", default="photoscan.stl")
    ap.add_argument("--res", type=int, default=160, help="voxels along the longest axis (default 160)")
    ap.add_argument("--invert", action="store_true", help="part is LIGHTER than the background")
    ap.add_argument("--keep-holes", action="store_true",
                    help="skip closing the mesh (leaves the marching-cubes surface open)")
    args = ap.parse_args()

    shots = sorted(p for p in Path(args.shots).iterdir()
                   if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"))
    if len(shots) < 6:
        print(f"need at least 6 photos, found {len(shots)}", file=sys.stderr)
        return 2
    print(f"  {len(shots)} views, {args.step} deg apart -> {len(shots) * args.step:.0f} deg covered")
    masks = [mask_from(p, args.invert) for p in shots]
    angles = [i * args.step for i in range(len(shots))]
    mesh, px_per_mm, dims = carve(masks, angles, args.height_mm, 0, res=args.res)
    out = Path(args.out)
    out.write_bytes(mesh.export(file_type="stl"))
    ext = mesh.extents
    print(f"  carved: {len(mesh.vertices)} verts, {len(mesh.faces)} faces, watertight {mesh.is_watertight}")
    print(f"  size {ext[0]:.1f} x {ext[1]:.1f} x {ext[2]:.1f} mm  (h should be ~{args.height_mm:.1f})")
    print(f"  volume {mesh.volume / 1000:.1f} cm3  ->  {out}")
    print("  reminder: holes, recesses and undercuts are filled solid by silhouette carving")
    return 0


if __name__ == "__main__":
    sys.exit(main())
