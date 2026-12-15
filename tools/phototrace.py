#!/usr/bin/env python3
"""Trace a photographed flat part into a printable STL.

Takes one photo of a part lying flat, on a contrasting background, with a known overall
length, and produces:

  * part.stl        - the traced outline, extruded to a thickness you give
  * part-preview.png - the detected outline drawn over the photo, so you can see what it caught
  * a printed summary (size in mm, holes found, scale)

Deliberately no OpenCV: it is often missing in a rebuilt container. PIL + numpy + shapely +
trimesh are enough, and they are already installed for CAD work.

    python3 phototrace.py bracket.jpg --long-mm 118 --thickness 4

The longest dimension must be given in mm (measure it with calipers). Everything else is
derived from the pixels, so accuracy is limited by the photo: shoot square-on, fill the frame,
avoid shadows and glare, and use a background of a very different colour.

A photo cannot show everything - recesses, tapers, threads and holes that do not go straight
through will not appear. Treat the STL as a starting point for a measured model, not a finished
drawing.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import deque
from pathlib import Path

import numpy as np
from PIL import Image
from shapely.geometry import Polygon

MAX_SIDE = 1400          # working resolution: bigger photos just slow it down
MIN_AREA_FRACTION = 0.02  # ignore specks smaller than this share of the frame


# --------------------------------------------------------------------- mask
def otsu(gray: np.ndarray) -> int:
    """Threshold that best separates the histogram into two groups.

    Thresholds that leave one class essentially empty are excluded: a histogram with a long
    tail makes the between-class ratio blow up at the far end, which picks a threshold just
    below the background instead of between the part and the background.
    """
    hist, _ = np.histogram(gray, bins=256, range=(0, 255))
    total = gray.size
    # float64 from the start: (sum_hist * omega) squared overflows int64 and wraps negative,
    # which silently turns every threshold into garbage.
    omega = np.cumsum(hist).astype(np.float64)
    mu = np.cumsum(hist * np.arange(256)).astype(np.float64)
    mu_t = mu[-1]
    with np.errstate(divide="ignore", invalid="ignore"):
        between = (mu_t * omega - mu) ** 2 / (omega * (total - omega))
    between = np.nan_to_num(between)
    valid = (omega >= 0.01 * total) & ((total - omega) >= 0.01 * total)
    if not valid.any():
        return int(np.median(gray))
    between[~valid] = -1.0
    return int(np.argmax(between))


def touches_border(comp: np.ndarray) -> int:
    """How many of the four frame edges this component reaches."""
    return int(comp[0].any()) + int(comp[-1].any()) + int(comp[:, 0].any()) + int(comp[:, -1].any())



def largest_component(mask: np.ndarray) -> np.ndarray:
    """Breadth-first label of the 4-connected components; keep the biggest."""
    h, w = mask.shape
    seen = np.zeros_like(mask, dtype=bool)
    best = np.zeros_like(mask, dtype=bool)
    best_area = 0
    for y0 in range(h):
        row = mask[y0]
        if not row.any():
            continue
        xs = np.flatnonzero(row & ~seen[y0])
        for x0 in xs:
            if seen[y0, x0]:
                continue
            q = deque([(y0, x0)])
            seen[y0, x0] = True
            comp = []
            while q:
                y, x = q.popleft()
                comp.append((y, x))
                for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                    if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        q.append((ny, nx))
            if len(comp) > best_area:
                best_area = len(comp)
                keep = np.array(comp)
                best = np.zeros_like(mask, dtype=bool)
                best[keep[:, 0], keep[:, 1]] = True
    return best


def trace_boundary(mask: np.ndarray) -> list[tuple[int, int]]:
    """Moore-neighbour contour trace, starting at the topmost-leftmost set pixel."""
    ys, xs = np.nonzero(mask)
    start = (int(ys.min()), int(xs[np.argmax(xs[ys == ys.min()] == xs[ys == ys.min()])]))
    start = (int(ys.min()), int(xs[ys == ys.min()].min()))
    # clockwise search order starting from the west neighbour
    nbr = [(0, -1), (-1, -1), (-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1)]
    h, w = mask.shape

    def inside(y, x):
        return 0 <= y < h and 0 <= x < w and mask[y, x]

    contour = [start]
    cur, back = start, (start[0], start[1] - 1)
    for _ in range(8 * (mask.sum() + 8)):            # hard bound, never spins forever
        di = nbr.index((back[0] - cur[0], back[1] - cur[1])) if (back[0] - cur[0], back[1] - cur[1]) in nbr else 0
        found = None
        for k in range(8):
            dy, dx = nbr[(di + 1 + k) % 8]
            ny, nx = cur[0] + dy, cur[1] + dx
            if inside(ny, nx):
                found = (ny, nx)
                back = (cur[0] + nbr[(di + k) % 8][0], cur[1] + nbr[(di + k) % 8][1])
                break
        if found is None:
            break
        cur = found
        if cur == start:
            break
        contour.append(cur)
    return contour


def rdp(points: list[tuple[float, float]], eps: float) -> list[tuple[float, float]]:
    """Ramer-Douglas-Peucker simplification."""
    if len(points) < 3:
        return points
    (x1, y1), (x2, y2) = points[0], points[-1]
    dx, dy = x2 - x1, y2 - y1
    norm = math.hypot(dx, dy) or 1e-9
    worst, idx = 0.0, 0
    for i in range(1, len(points) - 1):
        x0, y0 = points[i]
        d = abs(dy * x0 - dx * y0 + x2 * y1 - y2 * x1) / norm
        if d > worst:
            worst, idx = d, i
    if worst > eps:
        return rdp(points[: idx + 1], eps)[:-1] + rdp(points[idx:], eps)
    return [points[0], points[-1]]


def hole_polygons(mask: np.ndarray) -> list[list[tuple[int, int]]]:
    """Background regions fully enclosed by the part become holes in the extrusion."""
    inv = ~mask
    h, w = mask.shape
    seen = np.zeros_like(inv, dtype=bool)
    holes = []
    for y0 in range(h):
        for x0 in np.flatnonzero(inv[y0] & ~seen[y0]):
            if seen[y0, x0]:
                continue
            q, comp, touches = deque([(y0, x0)]), [], False
            seen[y0, x0] = True
            while q:
                y, x = q.popleft()
                comp.append((y, x))
                if y in (0, h - 1) or x in (0, w - 1):
                    touches = True
                for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                    if 0 <= ny < h and 0 <= nx < w and inv[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        q.append((ny, nx))
            if not touches and len(comp) > 12:       # enclosed: a hole through the part
                m = np.zeros_like(mask, dtype=bool)
                arr = np.array(comp)
                m[arr[:, 0], arr[:, 1]] = True
                holes.append(trace_boundary(m))
    return holes


# --------------------------------------------------------------------- main
def main() -> int:
    ap = argparse.ArgumentParser(description="Trace a photographed flat part into an STL.")
    ap.add_argument("photo")
    ap.add_argument("--long-mm", type=float, required=True,
                    help="real length of the part's longest side, in mm (measure it)")
    ap.add_argument("--thickness", type=float, default=3.0, help="extrusion thickness in mm")
    ap.add_argument("--out", default=None, help="output STL (default <photo>.stl)")
    ap.add_argument("--simplify", type=float, default=0.006,
                    help="polygon simplification as a fraction of the long side (default 0.006)")
    ap.add_argument("--invert", action="store_true", help="part is LIGHTER than the background")
    ap.add_argument("--margin", type=float, default=0.0,
                    help="mm to grow the outline outwards (e.g. 0.2 to allow for sanding)")
    args = ap.parse_args()

    src = Path(args.photo)
    if not src.exists():
        print(f"photo not found: {src}", file=sys.stderr)
        return 2

    im = Image.open(src).convert("RGB")
    if max(im.size) > MAX_SIDE:
        im.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
    rgb = np.asarray(im)
    gray = np.asarray(im.convert("L"))
    thresh = otsu(gray)

    cands = {}
    for name, m in (("dark", gray <= thresh), ("light", gray > thresh)):
        comp = largest_component(m)
        frac = comp.sum() / comp.size
        if frac >= MIN_AREA_FRACTION:
            cands[name] = (comp, frac, touches_border(comp))
    if not cands:
        print("could not separate the part from the background - retry on a plainer, "
              "contrasting surface", file=sys.stderr)
        return 3
    # The background is the region that runs off the edges of the frame; the part is the one
    # that does not. Ties break towards the smaller area. --invert forces the light side.
    if args.invert and "light" in cands:
        comp = cands["light"][0]
    else:
        if len(cands) == 1:
            name = next(iter(cands))
        else:
            order = sorted(cands, key=lambda k: (cands[k][2], cands[k][1]))
            name = order[0]
        comp, frac, _ = cands[name]

    contour = trace_boundary(comp)
    if len(contour) < 12:
        print("traced outline is too small - is the part a decent size in the frame?",
              file=sys.stderr)
        return 4

    ys, xs = np.nonzero(comp)
    x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), ys.max()
    long_px = max(x1 - x0, y1 - y0) + 1
    px_per_mm = long_px / args.long_mm
    eps = max(1.0, args.simplify * long_px)

    def to_mm(pts):
        return [(((x - x0) + (y - y0) * 0 + 0) / px_per_mm, ((y1 - y) ) / px_per_mm) for (y, x) in pts]

    shell = rdp(to_mm(contour), eps / px_per_mm)
    if len(shell) < 4:
        print("outline simplified away - lower --simplify", file=sys.stderr)
        return 5

    held_holes = hole_polygons(comp)
    rings = [rdp(to_mm(h), eps / px_per_mm) for h in held_holes]
    rings = [r for r in rings if len(r) >= 4]
    poly = Polygon(shell, rings)
    if args.margin:
        poly = poly.buffer(args.margin, join_style=2)
    if not poly.is_valid:
        poly = poly.buffer(0)
    if poly.is_empty or poly.area <= 0:
        print("traced outline produced an empty polygon", file=sys.stderr)
        return 6

    import trimesh
    mesh = trimesh.creation.extrude_polygon(poly, args.thickness)
    out = Path(args.out) if args.out else src.with_suffix(".stl")
    out.write_bytes(mesh.export(file_type="stl"))

    # preview: the traced outline drawn over the photo, cropped to the part so the two
    # coordinate systems line up. (Drawing on a resized copy of the whole frame put the line
    # in the wrong place, which is worse than no preview.)
    from PIL import ImageDraw
    pad = 12
    photo = Image.open(src).convert("RGB")
    if max(photo.size) > MAX_SIDE:
        photo.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
    box = (max(0, x0 - pad), max(0, y0 - pad),
           min(photo.width, x1 + pad), min(photo.height, y1 + pad))
    prev = photo.crop(box)
    d = ImageDraw.Draw(prev)
    ox, oy = box[0], box[1]

    def draw(pts, colour):
        line = [(x - ox, y - oy) for (y, x) in pts]
        if len(line) > 1:
            d.line(line + [line[0]], fill=colour, width=3)

    draw(contour, (255, 0, 0))
    for h in held_holes:
        draw(h, (0, 128, 255))
    prev_path = out.with_name(out.stem + "-preview.png")
    prev.save(prev_path)

    info = {"photo": str(src), "stl": str(out), "preview": str(prev_path),
            "scale_px_per_mm": round(px_per_mm, 3), "long_px": int(long_px),
            "size_mm": [round(poly.bounds[2] - poly.bounds[0], 2),
                        round(poly.bounds[3] - poly.bounds[1], 2)],
            "thickness_mm": args.thickness, "holes": len(rings),
            "vertices": int(len(mesh.vertices)), "faces": int(len(mesh.faces)),
            "outline_points": len(shell)}
    print(json.dumps(info, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
