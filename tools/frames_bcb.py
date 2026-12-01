"""Procedural body frames on the replacer (BCB) mesh: fit, petite, chubby, thick, soft curvy, pear.

Breast size is applied afterwards by breast_sizes_bcb (absolute sizes), so frames only
shape the body; `perk`/`sag` in FRAMES tells the size step how the breasts hang.
Landmarks on BCB (forward is -Z): waist y~1.15, navel ~1.05, hips/butt 0.8-0.95,
mid-thigh ~0.65, knee ~0.47, calf ~0.32, shoulders y~1.45 |x|~0.18.
"""
from __future__ import annotations

import numpy as np

from fit_conversion_bodies import boundary_vertices, fit_mask, laplacian, smoothstep, untangle, weld

# Region term amplitudes (fractions of girth unless noted) and breast hang.
FRAMES = {
    "fit":        dict(waist=-0.06, hips=-0.03, butt=0.10, butt_lift=0.012, thighs=-0.03, calves=0.02,
                       belly=-0.012, shoulders=0.035, arms=0.02, slim=-0.02, perk=0.25, sag=0.15),
    "petite":     dict(waist=-0.05, hips=-0.06, butt=-0.04, thighs=-0.08, calves=-0.06, arms=-0.08,
                       shoulders=-0.04, slim=-0.07, perk=0.3, sag=0.1),
    "chubby":     dict(waist=0.16, hips=0.10, butt=0.14, thighs=0.17, calves=0.08, arms=0.15,
                       belly=0.038, love_handles=0.05, slim=0.04, perk=-0.1, sag=0.7),
    "thick":      dict(waist=-0.05, hips=0.22, butt=0.30, butt_lift=0.008, thighs=0.20, calves=0.06,
                       arms=0.04, slim=0.0, perk=0.0, sag=0.45),
    "soft_curvy": dict(waist=0.04, hips=0.09, butt=0.10, thighs=0.09, calves=0.03, arms=0.06,
                       belly=0.014, slim=0.015, perk=0.0, sag=0.5),
    "pear":       dict(waist=-0.02, hips=0.19, butt=0.14, thighs=0.17, calves=0.05, shoulders=-0.045,
                       arms=-0.03, slim=-0.015, perk=0.15, sag=0.3),
}
# Breast hang for the other frames (used by the size steps).
HANG = {"replacer": (0.0, 0.4), "f80_soft": (0.1, 0.35), "f80": (0.15, 0.3), "f80_max": (0.15, 0.35),
        "juno_e": (-0.1, 0.7), "mercy_c": (0.0, 0.45), "kiriko_c": (0.2, 0.25), "juno_b": (0.05, 0.4),
        "jubilee_b": (0.15, 0.3), "cinderella_a": (0.0, 0.5)}


def hang(name):
    if name in FRAMES:
        return FRAMES[name]["perk"], FRAMES[name]["sag"]
    return HANG.get(name, (0.0, 0.4))


def _band(y, centre, half):
    return smoothstep(1 - np.abs(y - centre) / half)


def frame_profile(source, src_tris, terms):
    weld_index, first = weld(source, src_tris)
    p = source[first].copy()
    tris = weld_index[src_tris]
    lap = laplacian(len(p), tris)
    mask = fit_mask(p, tris, boundary_vertices(tris))
    x, y, z = p[:, 0], p[:, 1], p[:, 2]
    t = {k: 0.0 for k in ("waist", "hips", "butt", "butt_lift", "thighs", "calves", "arms", "belly",
                          "love_handles", "shoulders", "slim")}
    t.update({k: v for k, v in terms.items() if k in t})
    disp = np.zeros_like(p)
    arm = np.abs(x) > 0.24
    torso = (~arm) & (y > 0.80)
    zc = -0.01
    # torso girth: overall slim, waist, love handles, shoulders
    g = t["slim"] * torso * (y < 1.5) + t["waist"] * _band(y, 1.13, 0.13) * torso
    g += t["love_handles"] * _band(y, 1.07, 0.08) * torso * smoothstep((np.abs(x) - 0.06) / 0.08)
    disp[:, 0] += g * x
    disp[:, 2] += g * 0.8 * (z - zc)
    sh = t["shoulders"] * _band(y, 1.43, 0.09) * smoothstep((np.abs(x) - 0.08) / 0.1) * (np.abs(x) < 0.34)
    disp[:, 0] += sh * x
    # belly: forward, absolute metres, round bump below the navel
    bd = np.linalg.norm((p - [0, 1.03, -0.09]) / [0.13, 0.12, 0.2], axis=1)
    bump = smoothstep(1 - bd) * (z < 0.0)
    disp[:, 2] -= t["belly"] * bump * (1.3 if t["belly"] > 0 else 1.0)
    disp[:, 1] -= max(t["belly"], 0) * 0.25 * bump
    # hips (sideways about the midline) and butt (backwards, lift)
    hips = _band(y, 0.89, 0.14) * (np.abs(x) < 0.30)
    disp[:, 0] += (t["hips"] + t["slim"]) * hips * x
    butt = _band(y, 0.91, 0.12) * (np.abs(x) < 0.24) * smoothstep(z / 0.06)
    disp[:, 2] += t["butt"] * butt * z
    disp[:, 1] += t["butt_lift"] * butt
    # legs: girth about each leg's axis
    leg = (y < 0.86) & (np.abs(x) < 0.3)
    axis_x = np.sign(x) * np.interp(y, [0.05, 0.3, 0.5, 0.7, 0.86], [0.11, 0.105, 0.095, 0.09, 0.09])
    axis_z = np.interp(y, [0.05, 0.3, 0.5, 0.7, 0.86], [0.05, 0.04, 0.0, 0.0, 0.01])
    lg = (t["thighs"] * _band(y, 0.68, 0.2) + t["calves"] * _band(y, 0.32, 0.14)
          + t["slim"] * (y > 0.12)) * leg
    disp[:, 0] += lg * (x - axis_x)
    disp[:, 2] += lg * (z - axis_z)
    # arms: girth about the shoulder-to-wrist line
    for side in (-1, 1):
        s = (np.sign(x) == side) & (np.abs(x) > 0.2) & (y > 0.9)
        a, b = np.array([0.2 * side, 1.43, 0.0]), np.array([0.66 * side, 1.02, 0.0])
        u = (b - a) / np.linalg.norm(b - a)
        rel = p - a
        along = np.clip(rel @ u, 0, None)
        radial = rel - along[:, None] * u
        amt = (t["arms"] + t["slim"]) * smoothstep(1 - along / 0.5) * s
        disp += amt[:, None] * radial
    for _ in range(8):
        disp = 0.5 * disp + 0.5 * (lap @ disp)
    shaped = p + mask[:, None] * disp
    shaped, _ = untangle(p, shaped, tris, lap, mask)
    return shaped[weld_index]


def build_frame(name, source, src_tris):
    return frame_profile(source, src_tris, FRAMES[name])
