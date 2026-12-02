"""Per-body touch-ups applied after a frame's shape is built (config/conversion_bodies.json "fixes").

All work on BCB's topology, as displacements from BCB's own positions:
  crotch        keep BCB's crotch and pubic mound (the private-parts attachment sits on BCB's), blended out
  bcb_breasts   BCB's breasts carried on the frame's chest (np_donors.keep_bcb_breasts, chest only)
  butt_smooth   smooth the shape under and around the butt (removes dents and creases), 0..1
  butt_lift     metres: shorten a long, low butt by lifting its lower half
  butt_plump    metres: round the butt outwards
  butt_round    0..1: soften square lower corners of the butt
  thigh_smooth  0..1: smooth the thighs (removes ring creases like stocking bands)
"""
from __future__ import annotations

import numpy as np

from fit_conversion_bodies import boundary_vertices, fit_mask, laplacian, weld, vertex_normals

VERSION = 1  # bump when this file or the "fixes" config changes the result


def _smooth(t):
    t = np.clip(t, 0, 1)
    return t * t * (3 - 2 * t)


def crotch_weight(p):
    r = np.linalg.norm((p - [0.0, 0.90, -0.01]) / [0.085, 0.085, 0.09], axis=1)
    front = _smooth((0.06 - p[:, 2]) / 0.06)  # not the back: that would dent the inner cheeks
    mound = _smooth((1.35 - r) / 0.85) * front
    # the narrow strip between the legs back to the perineum, where the privates piece sits too;
    # narrow enough to leave the cheeks alone
    x, y, z = np.abs(p[:, 0]), p[:, 1], p[:, 2]
    strip = (_smooth((0.07 - x) / 0.035) * _smooth((y - 0.78) / 0.05) * _smooth((1.0 - y) / 0.05)
             * _smooth((0.11 - z) / 0.04))
    return np.maximum(mound, strip)


def butt_weight(p):
    """Both cheeks and the fold under them (back half, hips to upper thighs)."""
    x, y, z = np.abs(p[:, 0]), p[:, 1], p[:, 2]
    return (_smooth((z + 0.01) / 0.05) * _smooth((0.25 - x) / 0.06)
            * _smooth((y - 0.60) / 0.06) * _smooth((1.02 - y) / 0.06))


def fold_weight(p):
    """The band under the cheeks where they meet the thighs."""
    x, y, z = np.abs(p[:, 0]), p[:, 1], p[:, 2]
    return _smooth((z + 0.0) / 0.04) * _smooth((0.22 - x) / 0.05) * _smooth(1 - np.abs(y - 0.76) / 0.10)


def thigh_weight(p):
    """Both thighs, knee to just under the butt, all the way round."""
    return _smooth((p[:, 1] - 0.20) / 0.12) * _smooth((0.94 - p[:, 1]) / 0.10) * _smooth((np.abs(p[:, 0]) - 0.03) / 0.05)


def _smooth_disp(disp, lap, w, iterations):
    s = disp.copy()
    for _ in range(iterations):
        s = 0.5 * s + 0.5 * (lap @ s)
    return disp * (1 - w)[:, None] + s * w[:, None]


def _smooth_normal(disp, b, wt, lap, w, iterations):
    """Smooth only how far each point sits out along BCB's normal (removes ring creases without
    pulling the two sides of a limb together, which smoothing the whole vector does)."""
    n = vertex_normals(b, wt)
    dn = (disp * n).sum(1)
    s = dn.copy()
    for _ in range(iterations):
        s = 0.5 * s + 0.5 * (lap @ s)
    return disp + ((s - dn) * w)[:, None] * n


def apply(name, shaped, base, tris, fixes, bcb=None):
    fx = fixes.get(name)
    if not fx:
        return shaped
    if fx.get("bcb_breasts"):
        import np_donors
        keep = np_donors.arm_mask(bcb) if bcb is not None else None
        shaped = np_donors.keep_bcb_breasts(base, shaped, tris, keep=keep, upper=False)
    weld_index, first = weld(base, tris)
    b = base[first]
    wt = weld_index[tris]
    lap = laplacian(len(b), wt)
    held = fit_mask(b, wt, boundary_vertices(wt))
    disp = shaped[first] - b
    if fx.get("butt_smooth"):
        w = np.maximum(fold_weight(b), 0.6 * butt_weight(b)) * float(fx["butt_smooth"]) * held
        disp = _smooth_disp(disp, lap, np.clip(w, 0, 1), 60)
    if fx.get("thigh_smooth"):
        w = thigh_weight(b) * float(fx["thigh_smooth"]) * held
        disp = _smooth_normal(disp, b, wt, lap, np.clip(w, 0, 1), 40)
    if fx.get("butt_round"):
        w = butt_weight(b) * float(fx["butt_round"]) * held
        disp = _smooth_disp(disp, lap, np.clip(w, 0, 1), 120)
    if fx.get("butt_lift"):
        w = butt_weight(b) * _smooth((0.90 - b[:, 1]) / 0.14) * held
        disp[:, 1] += float(fx["butt_lift"]) * w
    if fx.get("butt_plump"):
        cheeks = np.zeros(len(b))
        for side in (-1, 1):
            r = np.linalg.norm((b - [0.085 * side, 0.86, 0.10]) / [0.10, 0.11, 0.12], axis=1)
            cheeks = np.maximum(cheeks, _smooth((1.0 - r) / 0.8))
        n = vertex_normals(b + disp, wt)
        disp += float(fx["butt_plump"]) * (cheeks * held)[:, None] * n
        disp = _smooth_disp(disp, lap, cheeks * 0.5, 10)
    if fx.get("crotch"):
        w = crotch_weight(b) * held
        disp = disp * (1 - w)[:, None]
    return (b + disp)[weld_index]
