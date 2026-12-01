"""Reshape the installed body replacer's mesh (BCB) into Nudegate conversion body shapes.

The replacer mesh keeps its topology, UVs, vertex colours, skin weights and physics
(softbody, cloth collider); only vertex positions move. Each donor shape (Mercy C,
Juno E chubby, Kiriko C, ...) is reached with a smoothed, normal-aware closest-point
fit, faded out at the mesh boundaries (neck rim, crotch opening) and at the hands
and feet, so heads, hands and genitals still line up exactly.
Procedural profiles (the F80 style) are expressed as smooth deformations of the same mesh.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

import numpy as np
from scipy.sparse import coo_matrix, diags
from scipy.spatial import cKDTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from uv_transfer import read_mesh  # noqa: E402

GEOMETRY = "HUM_F_NKD_Body_A_Mesh-geom"


def vertex_normals(positions, tris):
    a, b, c = (positions[tris[:, i]] for i in range(3))
    face = np.cross(b - a, c - a)
    normals = np.zeros_like(positions)
    for i in range(3):
        np.add.at(normals, tris[:, i], face)
    return normals / np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-12)


def weld(positions, tris, tol=1e-6):
    """Map seam duplicates to one index so smoothing crosses UV seams."""
    keys = np.round(positions / tol).astype(np.int64)
    _, first, inverse = np.unique(keys, axis=0, return_index=True, return_inverse=True)
    return inverse.reshape(-1), first


def laplacian(count, tris):
    edges = np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]])
    edges = np.concatenate([edges, edges[:, ::-1]])
    adj = coo_matrix((np.ones(len(edges)), (edges[:, 0], edges[:, 1])), shape=(count, count)).tocsr()
    adj.data[:] = 1.0
    degree = np.asarray(adj.sum(1)).ravel()
    return diags(1.0 / np.maximum(degree, 1)) @ adj


def boundary_vertices(tris):
    edges = np.sort(np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]]), axis=1)
    unique, counts = np.unique(edges, axis=0, return_counts=True)
    return np.unique(unique[counts == 1])


def smoothstep(x):
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3 - 2 * x)


def fit_mask(positions, welded_tris, boundary):
    """1 = follow the donor, 0 = keep the replacer exactly (neck rim, openings, hands, feet)."""
    tree = cKDTree(positions[boundary])
    dist, _ = tree.query(positions)
    near_boundary = smoothstep((dist - 0.015) / 0.07)
    x, y = np.abs(positions[:, 0]), positions[:, 1]
    hands = smoothstep((0.56 - x) / 0.07)
    feet = smoothstep((y - 0.07) / 0.08)
    return near_boundary * hands * feet


def surface_samples(positions, tris):
    """Donor vertices plus face centroids and edge midpoints, with face normals."""
    a, b, c = (positions[tris[:, i]] for i in range(3))
    face_n = np.cross(b - a, c - a)
    face_n /= np.maximum(np.linalg.norm(face_n, axis=1, keepdims=True), 1e-12)
    vn = vertex_normals(positions, tris)
    pts = [positions, (a + b + c) / 3, (a + b) / 2, (b + c) / 2, (c + a) / 2]
    nrm = [vn, face_n, face_n, face_n, face_n]
    return np.concatenate(pts), np.concatenate(nrm)


def fit(source, src_tris, target, tgt_tris, rounds=(40, 25, 15, 10, 8, 8), ray_below=0.8, ray_k=384, max_perp=0.012,
        extra_mask=None):
    """Closest-point fit; on the legs (y < ray_below) match along the vertex normal instead.

    Donors with much thicker legs (Juno E) put the replacer's knees and calves deep inside
    the donor volume, where the nearest donor surface is the wrong side of the leg and the
    fit shrank them. Normal shooting finds the matching side; elsewhere it creased breasts,
    so it is limited to the legs."""
    weld_index, first = weld(source, src_tris)
    base = source[first]
    tris = weld_index[src_tris]
    lap = laplacian(len(base), tris)
    mask = fit_mask(base, tris, boundary_vertices(tris))
    if extra_mask is not None:  # per source vertex, 0 = keep the replacer (e.g. arms of donors in another pose)
        mask = mask * extra_mask[first]
    samples, sample_normals = surface_samples(target, tgt_tris)
    tree = cKDTree(samples)
    current = base.copy()
    idx = np.arange(len(base))
    legs = base[:, 1] < ray_below
    for smooth in rounds:
        normals = vertex_normals(current, tris)
        _, near = tree.query(current, k=ray_k)
        agree = (sample_normals[near] * normals[:, None, :]).sum(-1) > 0.35
        choice = np.where(agree[:, :24].any(1), agree[:, :24].argmax(1), 0)
        offset = samples[near] - current[:, None, :]
        along = (offset * normals[:, None, :]).sum(-1)
        perp = np.linalg.norm(offset - along[..., None] * normals[:, None, :], axis=-1)
        score = np.where(agree & (perp < max_perp), np.abs(along), np.inf)
        ray = score.argmin(1)
        hit = legs & np.isfinite(score[idx, ray])
        choice = np.where(hit, ray, choice)
        target_points = samples[near[idx, choice]]
        disp = target_points - current
        for _ in range(smooth):
            disp = 0.5 * disp + 0.5 * (lap @ disp)
        current = current + mask[:, None] * disp
    current, untangled = untangle(base, current, tris, lap, mask)
    moved = np.linalg.norm(current - base, axis=1)
    out = current[weld_index]
    return out, {"untangle_passes": untangled, "mean_move_cm": float(moved.mean() * 100), "max_move_cm": float(moved.max() * 100),
                 "masked_vertices": int((mask < 0.01).sum())}


def untangle(base, current, tris, lap, mask, passes=30):
    """Relax only the neighbourhood of flipped triangles until none remain."""
    count = len(base)
    for n in range(passes):
        nb = np.cross(base[tris[:, 1]] - base[tris[:, 0]], base[tris[:, 2]] - base[tris[:, 0]])
        na = np.cross(current[tris[:, 1]] - current[tris[:, 0]], current[tris[:, 2]] - current[tris[:, 0]])
        bad = (nb * na).sum(1) < 0
        if not bad.any():
            return current, n
        region = np.zeros(count, bool)
        region[tris[bad].ravel()] = True
        for _ in range(2):  # grow two rings
            region = np.asarray((lap @ region.astype(float)) > 0) | region
        disp = current - base
        smooth = disp.copy()
        for _ in range(6):
            smooth = 0.5 * smooth + 0.5 * (lap @ smooth)
        disp[region] = smooth[region]
        current = base + disp * np.where(mask[:, None] > 0, 1, 0)
    return current, passes


def flipped_faces(before, after, tris):
    nb, na = (np.cross(p[tris[:, 1]] - p[tris[:, 0]], p[tris[:, 2]] - p[tris[:, 0]]) for p in (before, after))
    return int(((nb * na).sum(1) < 0).sum())


def f80_profile(source, src_tris, strength=1.0):
    """F80 style on the replacer mesh: big round high bust, narrow waist, wide hips, full butt and thighs.

    Landmarks measured on BCB (forward is -Z): breast tips (+-0.105, 1.366, -0.182),
    waist y~1.15, hips/butt y~0.8-0.95."""
    weld_index, first = weld(source, src_tris)
    p = source[first].copy()
    tris = weld_index[src_tris]
    lap = laplacian(len(p), tris)
    mask = fit_mask(p, tris, boundary_vertices(tris))
    x, y, z = p[:, 0], p[:, 1], p[:, 2]
    disp = np.zeros_like(p)
    for side in (-1, 1):
        base = np.array([0.095 * side, 1.345, -0.07])       # inside the chest, behind each breast
        d = p - base
        r = np.linalg.norm(d / np.array([0.13, 0.12, 0.14]), axis=1)
        fall = smoothstep((1.0 - r) / 0.6) * (z < -0.05)
        disp += (0.32 * strength) * fall[:, None] * d               # grow the breast volume
        disp[:, 1] += 0.012 * strength * fall                       # lift
    waist = smoothstep(1 - np.abs(y - 1.15) / 0.10) * (np.abs(x) < 0.25)
    disp[:, 0] -= 0.12 * strength * waist * x
    disp[:, 2] -= 0.08 * strength * waist * (z + 0.01)
    hips = smoothstep(1 - np.abs(y - 0.88) / 0.13) * (np.abs(x) < 0.30)
    disp[:, 0] += 0.16 * strength * hips * x
    butt = smoothstep(1 - np.abs(y - 0.92) / 0.12) * (np.abs(x) < 0.24) * smoothstep(z / 0.06)
    disp[:, 2] += 0.28 * strength * butt * z
    disp[:, 1] += 0.010 * strength * butt
    thighs = smoothstep(1 - np.abs(y - 0.72) / 0.16) * (np.abs(x) < 0.26) * (y < 0.86)
    centre = np.stack([np.sign(x) * 0.09, y, np.full_like(y, 0.01)], 1)
    disp += (0.13 * strength) * thighs[:, None] * (p - centre) * np.array([1, 0, 1])
    for _ in range(6):
        disp = 0.5 * disp + 0.5 * (lap @ disp)
    shaped = p + mask[:, None] * disp
    shaped, _ = untangle(p, shaped, tris, lap, mask)
    return shaped[weld_index]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="replacer body DAE (BCB)")
    parser.add_argument("--donor-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True, help="writes <name>.npy positions + report.json")
    parser.add_argument("names", nargs="+")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    positions, tris, _ = read_mesh(args.source, GEOMETRY)
    report = {}
    for name in args.names:
        if name.startswith("f80"):
            strength = {"f80": 1.0, "f80_soft": 0.7, "f80_max": 1.35}[name]
            shaped = f80_profile(positions, tris, strength)
            stats = {"profile": "procedural", "strength": strength}
        else:
            target, target_tris, _ = read_mesh(args.donor_dir / f"{name}.dae", GEOMETRY)
            shaped, stats = fit(positions, tris, target, target_tris)
        stats["flipped_faces"] = flipped_faces(positions, shaped, tris)
        stats["bbox"] = [shaped.min(0).round(3).tolist(), shaped.max(0).round(3).tolist()]
        np.save(args.out / f"{name}.npy", shaped)
        report[name] = stats
        print(name, json.dumps(stats))
    (args.out / "report.json").write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
