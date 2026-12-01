"""Breast size steps and extra frames on the replacer (BCB) topology.

Sizes are absolute: a size's target projection is measured against BCB's own bust, so an
XL is an XL on every frame while each frame keeps its breast shape. Vertex indices are
shared by every conversion body, so masks are computed once on the base mesh.
"""
from __future__ import annotations

import numpy as np

from fit_conversion_bodies import laplacian, weld

# name, volume factor relative to BCB's bust
# name, dome height added to (or taken from) BCB's bust at the nipple, metres
SIZES = [("xs", -0.011), ("s", -0.0055), ("m", 0.0), ("mp", 0.007), ("l", 0.014), ("lp", 0.021), ("xl", 0.029),
         ("xlp", 0.037), ("xxl", 0.046), ("xxxl", 0.066)]
# breast styles: (perk, sag) offsets on top of each frame's own hang
STYLES = {"natural": (0.0, 0.0), "perky": (0.3, -0.25), "heavy": (-0.15, 0.45)}
SIZE_NAMES = [s for s, _ in SIZES]
TIPS = np.array([[0.105, 1.366, -0.182], [-0.105, 1.366, -0.182]])


def smoothstep(t):
    t = np.clip(t, 0, 1)
    return t * t * (3 - 2 * t)


class BreastRig:
    """Per-topology breast data: core masks, tip and chest-wall vertex indices."""

    def __init__(self, base, tris):
        self.base, self.tris = base, tris
        self.weld_index, first = weld(base, tris)
        self.welded_tris = self.weld_index[tris]
        self.first = first
        self.lap = laplacian(len(first), self.welded_tris)
        b = base[first]
        self.tip = [int(np.argmin(np.linalg.norm(b - t, axis=1))) for t in TIPS]
        front = b[:, 2] < -0.04
        # chest wall reference: sternum between the breasts and the side wall under each armpit
        self.sternum = int(np.argmin(np.linalg.norm(b - [0, 1.34, -0.12], axis=1) + (~front) * 9))
        self.masks = []
        for t in TIPS:
            d = np.linalg.norm((b - t) * [1, 1.08, 0.7], axis=1)
            m = smoothstep((0.15 - d) / 0.085) * smoothstep((-0.02 - b[:, 2]) / 0.06)
            self.masks.append(m)

    def _normals(self, p, smooth=25):
        wt = self.welded_tris
        fn = np.cross(p[wt[:, 1]] - p[wt[:, 0]], p[wt[:, 2]] - p[wt[:, 0]])
        vn = np.zeros_like(p)
        for k in range(3):
            np.add.at(vn, wt[:, k], fn)
        for _ in range(smooth):
            vn = 0.5 * vn + 0.5 * (self.lap @ vn)
        return vn / np.maximum(np.linalg.norm(vn, axis=1, keepdims=True), 1e-12)

    def tip_offset(self, positions, base_welded):
        """How far this frame's nipples already sit in front of BCB's (m, along BCB's normal)."""
        p = positions[self.first]
        n = self._normals(base_welded)
        return float(np.mean([np.dot(p[t] - base_welded[t], n[t]) for t in self.tip]))

    def dome(self, positions, amount, sag=0.4, steps=6):
        """Add (or remove) a smooth dome of height `amount` at the nipples, in substeps.

        Growth favours the lower pole and drops more the bigger it gets (teardrop, not
        balloon); shrinking uses a flatter, wider bump so the nipple does not crumple."""
        from fit_conversion_bodies import untangle
        start = positions[self.first]
        p = start.copy()
        grow = max(amount, 0.0)
        b = self.base[self.first]
        core = np.zeros(len(b))
        for t in TIPS:
            d = np.linalg.norm((b - t) * [1, 1.08, 0.7], axis=1)
            radius, width = 0.15 + 1.1 * grow, 0.085 + 0.9 * grow
            core = np.maximum(core, smoothstep((radius - d) / width) * smoothstep((-0.02 - b[:, 2]) / 0.06))
        tip_y = np.mean([start[t][1] for t in self.tip])
        if amount >= 0:
            lower = 1 + 0.45 * np.clip((tip_y - start[:, 1]) / 0.07, -0.6, 1)
            bump = core ** 1.3 * lower
            drop = sag + 6.0 * amount
        else:
            bump = core ** 0.8
            drop = 0.0
        for _ in range(steps):
            n = self._normals(p, smooth=40 if amount < 0 else int(25 + 900 * grow))
            step = amount / steps
            p = p + n * (step * bump)[:, None]
            p[:, 1] -= abs(step) * drop * bump * (amount > 0)
        disp = p - start
        for _ in range(int(2 + 100 * grow)):
            disp = np.where((core > 0)[:, None], 0.5 * disp + 0.5 * (self.lap @ disp), disp)
        p = start + disp
        mid = np.abs(p[:, 0]) < 0.006
        p[mid, 0] = np.sign(start[mid, 0]) * np.maximum(np.abs(p[mid, 0]), np.minimum(np.abs(start[mid, 0]), 0.006))
        p, _ = untangle(start, p, self.welded_tris, self.lap, (core > 0).astype(float))
        return p[self.weld_index]

    def to_size(self, positions, size_amount, base_positions, sag=0.4, cap=None):
        """Dome so the bust reaches BCB's bust + size_amount, whatever this frame started with."""
        base_welded = base_positions[self.first]
        amount = size_amount - self.tip_offset(positions, base_welded)
        if cap is not None:
            amount = min(amount, cap)
        return self.dome(positions, float(np.clip(amount, -0.03, 0.09)), sag=sag)
