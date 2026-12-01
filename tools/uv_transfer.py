"""Map one body mesh onto another body shape through their shared UV layout.

Used to reshape the installed body replacer's mesh (BCB) into Nudegate's conversion
body shapes while keeping the replacer's topology, UVs, vertex colours, skin weights
and physics data untouched.
"""
from __future__ import annotations

from pathlib import Path
import xml.etree.ElementTree as ET

import numpy as np
from scipy.spatial import cKDTree

NS = "{http://www.collada.org/2005/11/COLLADASchema}"


def _floats(source):
    return np.array(source.find(f"{NS}float_array").text.split(), dtype=np.float64)


def read_mesh(path, geometry_id):
    """Return positions (V,3), triangle position indices (T,3), triangle corner UVs (T,3,2)."""
    root = ET.parse(path).getroot()
    geometry = next(g for g in root.iter(f"{NS}geometry") if g.get("id") == geometry_id)
    mesh = geometry.find(f"{NS}mesh")
    sources = {s.get("id"): s for s in mesh.findall(f"{NS}source")}
    vertices = mesh.find(f"{NS}vertices")
    position_id = next(i.get("source")[1:] for i in vertices.findall(f"{NS}input") if i.get("semantic") == "POSITION")
    positions = _floats(sources[position_id]).reshape(-1, 3)
    tris, uvs = [], []
    for prim in list(mesh.findall(f"{NS}triangles")) + list(mesh.findall(f"{NS}polylist")):
        inputs = prim.findall(f"{NS}input")
        stride = max(int(i.get("offset")) for i in inputs) + 1
        p = np.array(prim.find(f"{NS}p").text.split(), dtype=np.int64).reshape(-1, stride)
        vin = next(int(i.get("offset")) for i in inputs if i.get("semantic") == "VERTEX")
        tex = [i for i in inputs if i.get("semantic") == "TEXCOORD"]
        tex = min(tex, key=lambda i: int(i.get("set", "0")))
        uv = _floats(sources[tex.get("source")[1:]]).reshape(-1, 2)
        if prim.tag == f"{NS}polylist":
            counts = np.array(prim.find(f"{NS}vcount").text.split(), dtype=np.int64)
            if (counts != 3).any():
                raise ValueError("Only triangulated meshes are supported")
        tris.append(p[:, vin].reshape(-1, 3))
        uvs.append(uv[p[:, int(tex.get("offset"))]].reshape(-1, 3, 2))
    return positions, np.concatenate(tris), np.concatenate(uvs)


def vertex_uvs(tris, corner_uvs, count):
    """One UV per vertex (first corner wins; seam duplicates share a position anyway)."""
    out = np.full((count, 2), np.nan)
    flat_v, flat_uv = tris.reshape(-1), corner_uvs.reshape(-1, 2)
    order = np.arange(len(flat_v))[::-1]          # first occurrence wins after reverse assignment
    out[flat_v[order]] = flat_uv[order]
    return out


def _barycentric(p, a, b, c):
    v0, v1, v2 = b - a, c - a, p - a
    d00, d01, d11 = (v0 * v0).sum(-1), (v0 * v1).sum(-1), (v1 * v1).sum(-1)
    d20, d21 = (v2 * v0).sum(-1), (v2 * v1).sum(-1)
    den = d00 * d11 - d01 * d01
    den = np.where(np.abs(den) < 1e-18, 1e-18, den)
    v = (d11 * d20 - d01 * d21) / den
    w = (d00 * d21 - d01 * d20) / den
    return np.stack([1 - v - w, v, w], -1)


def locate(points_uv, tris, corner_uvs, k=48):
    """For each UV point: (triangle index, barycentric, uv miss distance)."""
    centroids = corner_uvs.mean(1)
    tree = cKDTree(centroids)
    _, near = tree.query(points_uv, k=k)
    a, b, c = (corner_uvs[near][:, :, i] for i in range(3))
    bary = _barycentric(points_uv[:, None, :], a, b, c)
    inside = (bary >= -1e-6).all(-1)
    clamped = np.clip(bary, 0, None)
    clamped /= clamped.sum(-1, keepdims=True)
    proj = (clamped[..., None] * np.stack([a, b, c], 2)).sum(2)
    miss = np.linalg.norm(proj - points_uv[:, None, :], axis=-1)
    score = np.where(inside, -1.0, miss)
    best = score.argmin(1)
    rows = np.arange(len(points_uv))
    return near[rows, best], clamped[rows, best], miss[rows, best]


def sample(positions, tris, tri_index, bary):
    corners = positions[tris[tri_index]]
    return (bary[..., None] * corners).sum(1)
