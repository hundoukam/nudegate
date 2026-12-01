"""Cloth (jiggle) exports of the replacer mesh (BCB) for Nudegate conversion bodies.

Each body is BCB's own mesh (same UVs, skin weights and material) with moved vertices,
written through The Jiggle Is Up's matched cloth template by tools/donor_mesh_export:
the render mesh carries painted cloth weights in vertex colour R, and the cloth proxy
is extracted from the painted patch, so every proxy vertex coincides with a body vertex.
"""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from nudegate.donor_body import load_dae, quantize_weights, tangent_frames  # noqa: E402

GEOMETRY = "HUM_F_NKD_Body_A_Mesh-geom"
BCB_DAE = ROOT / "build/conv/bcb/bcb_body.dae"
TEMPLATE = ROOT / "build/jiggle/tjiu/HUM_F_NKD_Body_A_one_cloth_mesh.GR2"
EXPORTER = ROOT / "tools/donor_mesh_export/bin/Debug/net8.0/DonorMeshExport.exe"
BODY_MESH = "HUM_F_NKD_Body_A_Mesh"

# Landmarks on BCB (forward is -Z): breast tips, butt cheeks, lower belly.
BREAST_TIPS = np.array([[0.105, 1.366, -0.182], [-0.105, 1.366, -0.182]])
BUTT = np.array([[0.085, 0.87, 0.105], [-0.085, 0.87, 0.105]])
BELLY = np.array([0.0, 1.06, -0.13])


def _per_vertex(corners, triangles, count):
    out = np.zeros((count, corners.shape[-1]))
    out[triangles.ravel()] = corners.reshape(-1, corners.shape[-1])
    return out


def load_bcb(dae=BCB_DAE, geometry=GEOMETRY):
    """BCB's mesh: positions/weights per position (every shape works in this space) plus the
    real render vertices, split wherever a position carries more than one UV (UV seams)."""
    d = load_dae(dae, geometry)
    n, tri = len(d["positions"]), d["triangles"]
    uv_corner = d["corners"]["TEXCOORD"][..., :2]
    col_corner = d["corners"]["COLOR"][..., :3] if "COLOR" in d["corners"] else np.zeros(tri.shape + (3,))
    key = np.column_stack([tri.reshape(-1), np.round(uv_corner.reshape(-1, 2) * 2 ** 16).astype(np.int64)])
    split_keys, first, inverse = np.unique(key, axis=0, return_index=True, return_inverse=True)
    return {
        "positions": d["positions"].copy(), "triangles": tri,
        "normals": _per_vertex(d["corners"]["NORMAL"], tri, n),
        "uvs": _per_vertex(d["corners"]["TEXCOORD"], tri, n),
        "colors": _per_vertex(col_corner, tri, n),
        "bone_weights": d["bone_weights"], "bone_palette": d["bone_palette"],
        "bone_world": d["bone_world"],
        # render vertices
        "split_pos": split_keys[:, 0], "split_tris": inverse.reshape(-1, 3),
        # Divine's DAE export flips V; the GR2 stores 1 - v
        "split_uvs": np.column_stack([uv_corner.reshape(-1, 2)[first][:, 0], 1.0 - uv_corner.reshape(-1, 2)[first][:, 1]]),
        "split_colors": col_corner.reshape(-1, 3)[first],
    }


def _falloff(dist, radius):
    t = np.clip(1 - dist / radius, 0, 1)
    return t * t * (3 - 2 * t)


def cloth_weights(base, strength=None):
    """Cloth weight (vertex colour R, 0..1) on the base topology: breasts, butt, belly."""
    s = {"breast": 0.75, "breast_edge": 0.12, "butt": 0.38, "belly": 0.22, "thigh": 0.18, **(strength or {})}
    p = base
    r = np.zeros(len(p))
    for tip in BREAST_TIPS:
        d = np.linalg.norm((p - tip) * [1, 1.05, 0.8], axis=1)
        front = p[:, 2] < -0.05
        f = _falloff(d, 0.135) * front
        r = np.maximum(r, np.where(f > 0, s["breast_edge"] + (s["breast"] - s["breast_edge"]) * f, 0))
    for c in BUTT:
        d = np.linalg.norm((p - c) * [1, 0.9, 1.2], axis=1)
        f = _falloff(d, 0.14) * (p[:, 2] > 0.0)
        r = np.maximum(r, s["butt"] * f)
    d = np.linalg.norm((p - BELLY) * [0.8, 1, 1.5], axis=1)
    r = np.maximum(r, s["belly"] * _falloff(d, 0.12) * (p[:, 2] < -0.02))
    # thighs: outer and back of the upper thigh (inner thighs touch, so they stay pinned)
    for side in (-1, 1):
        c = np.array([0.11 * side, 0.66, 0.02])
        d = np.linalg.norm((p - c) * [1.3, 0.75, 1.0], axis=1)
        outer = np.clip((p[:, 0] * side - 0.06) / 0.04, 0, 1)
        r = np.maximum(r, s["thigh"] * _falloff(d, 0.14) * outer)
    r[r < 0.02] = 0
    return r


def vertex_normals(positions, triangles):
    """Area-weighted normals shared across UV seams (coincident base positions)."""
    from fit_conversion_bodies import weld
    weld_index, first = weld(positions, triangles)
    welded = weld_index[triangles]
    p = positions[first]
    fn = np.cross(p[welded[:, 1]] - p[welded[:, 0]], p[welded[:, 2]] - p[welded[:, 0]])
    vn = np.zeros_like(p)
    for k in range(3):
        np.add.at(vn, welded[:, k], fn)
    vn /= np.maximum(np.linalg.norm(vn, axis=1, keepdims=True), 1e-12)
    return vn[weld_index]


def payload(bcb, positions, weights_r, mesh_name=BODY_MESH):
    """Render vertices keep BCB's UV seams (one vertex per position+UV); shape, normals, skin and
    cloth weight come from the position they sit on. Vertex colours G/B stay BCB's."""
    pos_idx = bcb["split_pos"]
    tri = bcb["split_tris"]
    keep = (pos_idx[tri[:, 0]] != pos_idx[tri[:, 1]]) & (pos_idx[tri[:, 1]] != pos_idx[tri[:, 2]]) &            (pos_idx[tri[:, 0]] != pos_idx[tri[:, 2]])
    tri = tri[keep]  # drop degenerate faces
    normals = vertex_normals(positions, bcb["triangles"])[pos_idx]
    verts = positions[pos_idx]
    uvs = bcb["split_uvs"]
    t, b, _ = tangent_frames(verts, tri, normals, uvs)
    # the exporter swaps tangent/binormal before LSLib's QTangent writer; pre-compensate so the GR2
    # ends up with BCB's own frame (checked vertex by vertex against BCB's GR2)
    tangent, binormal = -b, t
    ids, weights, _ = quantize_weights(bcb["bone_weights"][pos_idx])
    rgba = np.zeros((len(verts), 4), int)
    rgba[:, :3] = np.clip(np.round(bcb["split_colors"] * 255), 0, 255).astype(int)
    rgba[:, 3] = 255
    rgba[:, 0] = np.round(weights_r[pos_idx] * 255).astype(int)
    mesh = {"name": mesh_name, "positions": verts.tolist(), "normals": normals.tolist(),
            "tangents": tangent.tolist(), "binormals": binormal.tolist(), "uvs": uvs.tolist(),
            "colors_rgba8": rgba.tolist(), "bone_palette": list(bcb["bone_palette"]),
            "bone_indices": ids.tolist(), "bone_weights": weights.tolist(), "triangles": tri.tolist()}
    return {"schema_version": 1, "proxy_from_body": True, "meshes": [mesh]}


def export(bcb, positions, weights_r, out_gr2: Path, work: Path, template=TEMPLATE, mesh_name=BODY_MESH):
    """Write a cloth GR2. Returns the exporter's mapping JSON (ClosestVertices)."""
    work.mkdir(parents=True, exist_ok=True)
    pl = work / (out_gr2.stem + ".payload.json")
    pl.write_text(json.dumps(payload(bcb, positions, weights_r, mesh_name)), encoding="utf-8")
    out_gr2.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run([str(EXPORTER), str(template), str(pl), str(out_gr2), "--rebuild-mesh-bounds"],
                            capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(f"cloth export failed for {out_gr2.name}: {result.stderr.strip()} {result.stdout.strip()}")
    pl.unlink()
    mapping = Path(str(out_gr2) + ".mapping.json")
    data = json.loads(mapping.read_text(encoding="utf-8"))
    return data


def displacement_transfer(target_base, source_base, k=4):
    """Weights that carry a displacement field from source_base vertices onto target_base vertices."""
    from scipy.spatial import cKDTree
    dist, idx = cKDTree(source_base).query(target_base, k=k)
    w = 1.0 / np.maximum(dist, 1e-5) ** 2
    w /= w.sum(1, keepdims=True)
    return idx, w


def apply_transfer(transfer, target_base, source_base, source_shaped):
    idx, w = transfer
    disp = source_shaped - source_base
    return target_base + (disp[idx] * w[..., None]).sum(1)


BCB_LO = np.array([-0.721, -0.007, -0.182])
BCB_HI = np.array([0.721, 1.573, 0.158])


def race_correspondence(race_positions, race_triangles, base, base_triangles):
    """Dense match from another race's body to BCB's: fit BCB onto the race mesh in a
    bounding-box-normalised space, then pair each race vertex with its nearest fitted BCB vertices.
    Returns (transfer, scale) for apply_race_transfer."""
    from fit_conversion_bodies import fit
    lo, hi = race_positions.min(0), race_positions.max(0)
    normalised = BCB_LO + (race_positions - lo) / (hi - lo) * (BCB_HI - BCB_LO)
    fitted, _ = fit(base, base_triangles, normalised, race_triangles)
    return displacement_transfer(normalised, fitted), (hi - lo) / (BCB_HI - BCB_LO)


def apply_race_transfer(match, race_positions, base, shaped):
    (idx, w), scale = match
    disp = shaped - base
    return race_positions + (disp[idx] * w[..., None]).sum(1) * scale


def transfer_values(match, values):
    (idx, w), _ = match
    return (values[idx] * w).sum(1)


def _arm_radius(mesh, bone, a, b, default):
    names, weights, positions = mesh["bone_palette"], mesh["bone_weights"], mesh["positions"]
    if bone not in names:
        return default
    m = weights[:, names.index(bone)] > 0.5
    length = np.linalg.norm(b - a)
    u = (b - a) / length
    rel = positions[m] - a
    t = rel @ u
    perp = np.linalg.norm(rel - np.outer(t, u), axis=1)
    inside = (t > 0.1 * length) & (t < 0.9 * length)
    if inside.sum() < 5:
        return default
    return float(np.clip(np.median(perp[inside]) * 1.1, 0.025, 0.07))


def arm_collider(mesh, rid, name):
    """ClothColliderBank resource: sphere chains along both upper arms and forearms.

    Spheres are attached to the arm bones (positions in bone-local space), linked into tapered
    capsules, so the breast cloth is pushed when the arms press on it. Torso and leg spheres are
    left out on purpose: they would push the breast and butt cloth from inside the body."""
    import xml.etree.ElementTree as ET
    world = mesh["bone_world"]

    def local(bone, point):
        return (np.linalg.inv(world[bone]) @ np.append(point, 1.0))[:3]

    node = ET.Element("node", id="Resource")
    for key, value, kind in (("ID", rid, "FixedString"), ("Name", name, "LSString")):
        ET.SubElement(node, "attribute", id=key, type=kind, value=value)
    children = ET.SubElement(node, "children")
    for side in "LR":
        bones = [f"Shoulder_{side}", f"Elbow_{side}", f"Wrist_{side}"]
        if any(b not in world for b in bones):
            continue
        s, e, w = (world[b][:3, 3] for b in bones)
        upper = _arm_radius(mesh, bones[0], s, e, 0.04)
        fore = _arm_radius(mesh, bones[1], e, w, 0.034)
        spheres = [  # (name, attached bone, world point, radius)
            (f"NG_UpperArm_{side}_A", bones[0], s + 0.28 * (e - s), upper),
            (f"NG_UpperArm_{side}_B", bones[0], s + 0.65 * (e - s), upper),
            (f"NG_Elbow_{side}", bones[1], e, 0.5 * (upper + fore)),
            (f"NG_Forearm_{side}", bones[1], e + 0.5 * (w - e), fore),
            (f"NG_Wrist_{side}", bones[2], w, fore * 0.85),
        ]
        palm_bone = next((b for b in (f"MiddleFinger1_{side}", f"IndexFinger1_{side}") if b in world), None)
        if palm_bone:  # hands push too: a sphere in the palm, between the wrist and the knuckles
            spheres.append((f"NG_Palm_{side}", bones[2], w + 0.6 * (world[palm_bone][:3, 3] - w), fore * 0.95))
        for i, (sname, bone, point, radius) in enumerate(spheres):
            sphere = ET.SubElement(children, "node", id="Spheres")
            pos = local(bone, point)
            for key, value, kind in (("AttachedName", bone, "FixedString"), ("Name", sname, "FixedString"),
                                     ("Position", " ".join(f"{v:.6f}" for v in pos), "fvec3"),
                                     ("Radius", f"{radius:.4f}", "float")):
                ET.SubElement(sphere, "attribute", id=key, type=kind, value=value)
            if i + 1 < len(spheres):
                links = ET.SubElement(ET.SubElement(sphere, "children"), "node", id="Links")
                ET.SubElement(links, "attribute", id="Link", type="FixedString", value=spheres[i + 1][0])
    return node
