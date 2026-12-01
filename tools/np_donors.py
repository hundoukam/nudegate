"""NudePunk donor bodies as Nudegate frames.

The NudePunk kits keep each donor's conversion mesh as positions/triangles in Cyberpunk's
space (Z up, +Y forward). Here a donor is turned into BG3 space (Y up, -Z forward), scaled to
BCB's height, aligned on the feet and hips, and BCB is fitted to its torso and legs. Arms keep
BCB's own shape: the two games use different A-poses, so a donor's arm would not line up.
Only the shape is taken; the shipped mesh is always BCB's own topology.
"""
from __future__ import annotations

import os
from pathlib import Path

import numpy as np

ASSETS = Path(os.environ.get("NUDEPUNK_ASSETS", Path.home() / "NudePunkAssets"))  # the NudePunk kits folder
DONORS = {  # frame name -> (kit file, label)
    "np_lux": ("npc-lux-loba-20261122/donors/X1/source-native-facing.npz", "Lux"),
    "np_loba": ("npc-lux-loba-20261122/donors/B1/source-native-facing.npz", "Loba"),
    "np_domina": ("npc-lux-loba-20261122/donors/O1/source-native-facing.npz", "Domina"),
    "np_black_cat": ("npc-lux-loba-20261122/donors/K1/source-native-facing.npz", "Black Cat"),
    "np_f80": ("own-bodies-20261124/body_f80.npz", "NP F80"),
    "np_thicc": ("own-bodies-20261124/body_f80v.npz", "NP Thicc"),
    "np_toon": ("own-bodies-20261124/body_cartoonish.npz", "NP Toon"),
}
ARM_BONES = ("Shoulder", "Elbow", "Wrist", "Finger", "Thumb", "Index", "Middle", "Ring", "Pinky")


def load_donor(name):
    d = np.load(ASSETS / DONORS[name][0])
    p = d["positions"].astype(float)
    tris = d["triangles"].astype(np.int64)
    # Cyberpunk (x, y fwd, z up) -> BG3 (x, y up, z back); the kits' own bodies are wound the
    # other way round, so make every donor's triangles face outwards
    q = np.column_stack([p[:, 0], p[:, 2], -p[:, 1]])
    a, b, c = q[tris[:, 0]], q[tris[:, 1]], q[tris[:, 2]]
    if np.einsum("ij,ij->i", a, np.cross(b, c)).sum() < 0:
        tris = tris[:, [0, 2, 1]]
    return q, tris


def breast_tip_height(p):
    """Mean height of the most forward chest point on each side (BG3 front is -Z)."""
    h = p[:, 1].max() - p[:, 1].min()
    band = (p[:, 1] > p[:, 1].min() + 0.55 * h) & (p[:, 1] < p[:, 1].min() + 0.92 * h)
    tips = []
    for side in (-1, 1):
        sel = band & (p[:, 0] * side > 0.04) & (p[:, 0] * side < 0.2)
        tips.append(p[sel][np.argmin(p[sel, 2]), 1] - p[:, 1].min())
    return float(np.mean(tips))


def align(donor, base):
    """Uniform scale to BCB's height; feet on the floor; hips centred on BCB's."""
    d = donor.copy()
    scale = breast_tip_height(base) / breast_tip_height(d)  # heads and necks differ; nipples line up
    d *= scale
    d[:, 1] += base[:, 1].min() - d[:, 1].min()
    for axis in (0, 2):
        band_b = (base[:, 1] > 0.80) & (base[:, 1] < 0.95) & (np.abs(base[:, 0]) < 0.25)
        band_d = (d[:, 1] > 0.80) & (d[:, 1] < 0.95) & (np.abs(d[:, 0]) < 0.25)
        d[:, axis] += base[band_b, axis].mean() - d[band_d, axis].mean()
    return d


def _leg_axis(p, side, heights):
    out = []
    for y in heights:
        sel = (np.abs(p[:, 1] - y) < 0.03) & (p[:, 0] * side > 0.01) & (p[:, 0] * side < 0.35)
        out.append(p[sel][:, [0, 2]].mean(0) if sel.sum() > 5 else (np.nan, np.nan))
    return np.array(out)


def match_stance(donor, base):
    """Shift the donor's legs sideways/forwards so each leg's axis follows BCB's (no ankle twist)."""
    d = donor.copy()
    heights = np.linspace(0.05, 0.85, 17)
    for side in (-1, 1):
        delta = _leg_axis(base, side, heights) - _leg_axis(d, side, heights)
        delta = np.nan_to_num(delta)
        on = (d[:, 0] * side > 0) & (d[:, 1] < 0.95)
        fade = np.clip((0.95 - d[:, 1]) / 0.15, 0, 1)  # full below 0.80, nothing above the hips
        for k, axis in ((0, 0), (1, 2)):
            d[on, axis] += np.interp(d[on, 1], heights, delta[:, k]) * fade[on]
    return d


def arm_mask(bcb):
    """1 on torso/legs, 0 on BCB's arms (by skin weight), smoothed across the shoulder."""
    names = bcb["bone_palette"]
    cols = [i for i, n in enumerate(names) if any(n.startswith(b) for b in ARM_BONES)]
    arm = bcb["bone_weights"][:, cols].sum(1)
    return 1.0 - np.clip((arm - 0.2) / 0.5, 0, 1)


def donor_frame(name, bcb):
    from fit_conversion_bodies import fit
    donor, tris = load_donor(name)
    donor = match_stance(align(donor, bcb["positions"]), bcb["positions"])
    shaped, stats = fit(bcb["positions"], bcb["triangles"], donor, tris, extra_mask=arm_mask(bcb))
    return shaped, stats
