"""Stage Nudegate conversion bodies built on the installed body replacer's meshes (BCB).

Every frame (donor fits, F80 profiles, procedural frames) is made in every breast size
(breast_sizes_bcb.SIZES) on BCB's human mesh. BCB's tiefling and githyanki meshes share its
proportions, so they take the same displacement by nearest-point transfer. Each mesh keeps
BCB's own topology, UVs and skin and is exported with a painted cloth patch through The
Jiggle Is Up's matched cloth template for its race (cloth_bodies.py), so breasts, butt and
belly jiggle. Every base body record that uses one of those meshes gets a private resource
per frame and size, with BCB's material and softbody and tuned cloth parameters.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import copy
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
from uuid import UUID, uuid5
import xml.etree.ElementTree as ET

import numpy as np

from build import REPO, attrs
from nudegate.core import _document, _set_attr

NAMESPACE = UUID("3f0b1c5e-7f43-5a51-9a4d-6c2f8d7e1b90")
CONFIG = REPO / "config/conversion_bodies.json"
DONOR_DIR = REPO / "build/conv/dae"
FIT_DIR = REPO / "build/conv/fit"
SIZED_DIR = REPO / "build/conv/sized"
CLOTH_DIR = REPO / "build/conv/cloth"
ASSETS = "Generated/Public/Nudegate/Assets/ConversionBodies"
FIT_VERSION = 2  # bump when fit_conversion_bodies changes, so cached fits are redone
SIZE_VERSION = 2  # bump when breast_sizes_bcb or frames_bcb change
NP_VERSION = 4  # bump when np_donors changes
BANK = Path("Public/Nudegate/Content/Assets/Characters/[PAK]_ConversionBodies/_merged.lsf")
COLLIDER_BANK = Path("Public/Nudegate/Content/Assets/Characters/[PAK]_ClothColliders/_merged.lsf")
F80_STRENGTH = {"f80_soft": 0.7, "f80": 1.0, "f80_max": 1.35}  # scale of NudePunk F80's shape
DONORS = ("mercy_c", "kiriko_c", "juno_b", "juno_e", "jubilee_b", "cinderella_a")


def _divine(divine, *args):
    result = subprocess.run([str(divine), "-g", "bg3", *map(str, args)], capture_output=True, text=True)
    if result.returncode or "[ERROR]" in result.stdout or "[FATAL]" in result.stdout:
        raise RuntimeError(f"Divine failed {args}: {result.stdout} {result.stderr}")
    return result.stdout


def load_config():
    return json.loads(CONFIG.read_text(encoding="utf-8"))


def pick(weights, seed, salt):
    """Stable weighted pick per NPC appearance."""
    weights = {k: v for k, v in weights.items() if v > 0}
    total = sum(weights.values())
    roll = int.from_bytes(hashlib.sha256(f"nudegate-{salt}/{seed}".encode()).digest()[:8], "big") / 2 ** 64 * total
    for name, weight in weights.items():
        roll -= weight
        if roll < 0:
            return name
    return next(reversed(weights))


def choose(config, seed, keys=None):
    """("frame/style", size) for one appearance, among the frame/style keys this body has."""
    keys = keys or [f"{f}/natural" for f in config["frames"]]
    weights = {k: config["frames"].get(k.split("/")[0], 0) * config.get("styles", {}).get(k.split("/")[1], 1)
               for k in keys}
    return pick(weights, seed, "frame"), pick(config["sizes"], seed, "size")


def _hash(*parts):
    h = hashlib.sha256()
    for part in parts:
        h.update(part if isinstance(part, bytes) else json.dumps(part, sort_keys=True).encode())
    return h.hexdigest()[:16]


def frame_positions(name, base, tris, fingerprint):
    """A frame's shape on BCB's mesh, with its touch-ups from config "fixes" (body_fixes.py)."""
    shaped = _raw_frame(name, base, tris, fingerprint)
    fixes = load_config().get("fixes", {})
    if name in fixes:
        import body_fixes
        import cloth_bodies
        shaped = body_fixes.apply(name, shaped, base, tris, fixes, cloth_bodies.load_bcb())
    return shaped


def _raw_frame(name, base, tris, fingerprint):
    from fit_conversion_bodies import GEOMETRY, fit
    from frames_bcb import FRAMES, build_frame
    from uv_transfer import read_mesh
    if name == "replacer":
        return base
    cached = FIT_DIR / f"{name}.{fingerprint}.v{FIT_VERSION}.npy"
    if name in FRAMES:
        cached = FIT_DIR / f"{name}.{fingerprint}.frame{SIZE_VERSION}.npy"
    if name.startswith(("np_", "f80")):
        cached = FIT_DIR / f"{name}.{fingerprint}.np{NP_VERSION}.npy"
    if cached.is_file():
        return np.load(cached)
    if name.startswith("np_"):
        import cloth_bodies
        import np_donors
        shaped, _ = np_donors.donor_frame(name, cloth_bodies.load_bcb())
    elif name.startswith("f80"):
        # NudePunk's own F80 body at three strengths (the old hand-made profile gave a shelf butt)
        f80 = frame_positions("np_f80", base, tris, fingerprint)
        shaped = base + F80_STRENGTH[name] * (f80 - base)
    elif name in FRAMES:
        shaped = build_frame(name, base, tris)
    elif name in DONORS:
        target, target_tris, _ = read_mesh(DONOR_DIR / f"{name}.dae", GEOMETRY)
        shaped, _ = fit(base, tris, target, target_tris)
    else:
        raise KeyError(f"unknown frame {name}")
    FIT_DIR.mkdir(parents=True, exist_ok=True)
    np.save(cached, shaped)
    return shaped


def _record_template(bcb_record, tjiu, mesh_name):
    """TJiU's cloth record shape with the base body's own material (render object) and softbody."""
    node = copy.deepcopy(tjiu)
    material = next(o for o in bcb_record.iter("attribute") if o.get("id") == "MaterialID").get("value")
    for obj in node.iter("node"):
        if obj.get("id") == "Objects" and attrs(obj).get("ObjectID", "").endswith("_Mesh.0"):
            _set_attr(obj, "MaterialID", material)
    _set_attr(node, "SoftbodyResourceID", attrs(bcb_record).get("SoftbodyResourceID", ""))
    return node


def _fill_record(template, rid, name, stem, mapping, positions, params, mesh_name):
    node = copy.deepcopy(template)
    _set_attr(node, "ID", rid)
    _set_attr(node, "Name", name, "LSString")
    _set_attr(node, "SourceFile", f"{ASSETS}/{stem}.GR2", "LSString")
    _set_attr(node, "Template", f"{ASSETS}/{stem}.Dummy_Root.0")
    lo, hi = positions.min(0), positions.max(0)
    _set_attr(node, "BoundsMin", " ".join(f"{v:.6f}" for v in lo), "fvec3")
    _set_attr(node, "BoundsMax", " ".join(f"{v:.6f}" for v in hi), "fvec3")
    body, proxy = f"{stem}.{mesh_name}.0", f"{stem}.{mesh_name}_Cloth_Physics.1"
    for o in node.iter("attribute"):
        key, value = o.get("id"), o.get("value")
        if key in ("ObjectID", "MapKey", "UUID", "Name") and value.endswith("_Cloth_Physics.1"):
            o.set("value", proxy)
        elif key in ("ObjectID", "Name") and value.endswith("_Mesh.0"):
            o.set("value", body)
        elif key == "ClosestVertices":
            o.set("value", mapping["closest_vertices"])
        elif key == "NbClosestVertices":
            o.set("value", str(mapping["nb_closest_vertices"]))
    cloth = node.find(".//node[@id='ClothParams']")
    for key, value in params.items():
        attr = cloth.find(f"attribute[@id='{key}']")
        if attr is None:
            raise KeyError(f"unknown cloth parameter {key}")
        attr.set("value", str(value))
    return node


def _check_installed(divine, pak, config, tmp):
    """Every configured base body must still use the BCB mesh we built from."""
    bank_lsf = tmp / "bank.lsf"
    _divine(divine, "-a", "extract-single-file", "-s", pak, "-f", config["replacer_bank"], "-d", bank_lsf)
    _divine(divine, "-a", "convert-resource", "-s", bank_lsf, "-d", tmp / "bank.lsx")
    records = {attrs(n)["ID"]: n for n in ET.parse(tmp / "bank.lsx").getroot().iter("node")
               if n.get("id") == "Resource" and "ID" in attrs(n)}
    for race, rc in config["races"].items():
        if rc.get("kind") == "vanilla":
            continue  # the game's own body mesh; nothing installed to drift
        for body in rc["base_bodies"]:
            if body not in records or attrs(records[body]).get("SourceFile") != rc["bcb_mesh"]:
                return records, f"{race} body {body} no longer uses {rc['bcb_mesh']}; refit needed"
        installed = tmp / f"{race}.GR2"
        _divine(divine, "-a", "extract-single-file", "-s", pak, "-f", rc["bcb_mesh"], "-d", installed)
        if installed.read_bytes() != (REPO / rc["gr2"]).read_bytes():
            return records, f"installed {race} mesh differs from {rc['gr2']}; refresh it"
    return records, None


def stage_conversion_bodies(stage, divine, mods_dir, gr2_divine=None):
    """Write cloth GR2s + a VisualBank into stage, for every race in the config.

    Returns ({base_body: {frame: {size: resource id}}}, report)."""
    import cloth_bodies
    from breast_sizes_bcb import SIZES, STYLES, BreastRig
    from frames_bcb import hang
    config = load_config()
    pak = Path(mods_dir) / config["replacer_pak"]
    if not pak.is_file():
        return {}, {"skipped": f"{config['replacer_pak']} not installed"}
    races = config["races"]
    with tempfile.TemporaryDirectory(prefix="conv-") as tmp:
        records, problem = _check_installed(divine, pak, config, Path(tmp))
    if problem:
        return {}, {"skipped": problem}

    human = races["human"]
    bcb = cloth_bodies.load_bcb(REPO / human["dae"], human["geometry"])
    base, tris = bcb["positions"], bcb["triangles"]
    fingerprint = hashlib.sha256(base.tobytes()).hexdigest()[:16]
    rig = BreastRig(base, tris)
    all_frames = [f for f, w in config["frames"].items() if w > 0]
    race_frames = {r: [f for f in rc.get("frames", all_frames) if f in all_frames] for r, rc in races.items()}
    race_styles = {r: rc.get("styles", ["natural"]) for r, rc in races.items()}
    needed = {(f, st) for r in races for f in race_frames[r] for st in race_styles[r]}
    human_sized = {}
    SIZED_DIR.mkdir(parents=True, exist_ok=True)
    for frame in all_frames:
        styles = sorted(st for f, st in needed if f == frame)
        if not styles:
            continue
        shaped = frame_positions(frame, base, tris, fingerprint)
        # NudePunk and F80 frames carry BCB's breasts on a slimmer chest: size them against their own
        # chest (BCB's bust moved with it), not against BCB's, or XS would get a big dome
        ref = shaped if frame.startswith(("np_", "f80")) or config.get("fixes", {}).get(frame, {}).get("bcb_breasts") else base
        perk, sag = hang(frame)
        for style in styles:
            dp, ds = STYLES[style]
            p_, s_ = perk + dp, max(sag + ds, 0.0)
            for size, amount in SIZES:
                key = _hash(shaped.tobytes(), [frame, style, size, amount, p_, s_, SIZE_VERSION])
                cached = SIZED_DIR / f"{frame}_{style}_{size}.{key}.npy"
                if cached.is_file():
                    sized = np.load(cached)
                else:
                    sized = rig.to_size(shaped, amount, ref, sag=max(s_ - 0.5 * p_, 0.05))
                    np.save(cached, sized)
                human_sized[(frame, style, size)] = sized

    exporter_sha = hashlib.sha256(cloth_bodies.EXPORTER.read_bytes()).hexdigest()[:12]
    jobs = []
    human_cloth = cloth_bodies.cloth_weights(base, config["cloth_weights"])
    for race, rc in races.items():
        mesh = bcb if race == "human" else cloth_bodies.load_bcb(REPO / rc["dae"], rc["geometry"])
        race_base = mesh["positions"]
        if race == "human":
            move = lambda sized: sized  # noqa: E731
            cloth_r = human_cloth
        elif rc.get("kind") == "vanilla":
            # other proportions and skeleton: dense match through a BCB fit, scaled per axis
            match = cloth_bodies.race_correspondence(race_base, mesh["triangles"], base, tris)
            move = lambda sized, m=match, rb=race_base: cloth_bodies.apply_race_transfer(m, rb, base, sized)  # noqa: E731
            cloth_r = cloth_bodies.transfer_values(match, human_cloth)
            cloth_r[cloth_r < 0.02] = 0
        else:
            transfer = cloth_bodies.displacement_transfer(race_base, base)
            move = lambda sized, t=transfer, rb=race_base: cloth_bodies.apply_transfer(t, rb, base, sized)  # noqa: E731
            cloth_r = cloth_bodies.cloth_weights(race_base, config["cloth_weights"])
        template_sha = hashlib.sha256((REPO / rc["template"]).read_bytes()).hexdigest()[:12]
        for (frame, style, size), sized in human_sized.items():
            if frame not in race_frames[race] or style not in race_styles[race]:
                continue
            positions = move(sized)
            cloth_key = _hash(positions.tobytes(), cloth_r.tobytes(), exporter_sha, template_sha, "uvflip-tangent-v3")
            jobs.append((race, rc, mesh, f"{frame}/{style}", size, positions, cloth_r, cloth_key))

    def export(job):
        race, rc, mesh, frame, size, positions, cloth_r, cloth_key = job
        gr2 = CLOTH_DIR / f"{rc['prefix']}_{frame.replace('/', '_')}_{size}.{cloth_key}.GR2"
        mapping_file = Path(str(gr2) + ".mapping.json")
        if not (gr2.is_file() and mapping_file.is_file()):
            cloth_bodies.export(mesh, positions, cloth_r, gr2, CLOTH_DIR / "work",
                                template=REPO / rc["template"], mesh_name=rc["mesh_name"])
        return json.loads(mapping_file.read_text(encoding="utf-8"))["mapping"]

    CLOTH_DIR.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=6) as pool:
        mappings = list(pool.map(export, jobs))

    resources, mapping, templates, colliders = [], {}, {}, {}
    report = {"bodies": len(jobs), "replacer_mesh_sha": fingerprint, "races": {}}
    meshes = {race: mesh for race, _, mesh, *_ in jobs}
    for race, rc in races.items():
        cid = str(uuid5(NAMESPACE, f"collider/{race}/arms-v1"))
        colliders[race] = (cid, cloth_bodies.arm_collider(meshes[race], cid, f"NG_{race}_ArmClothCollider"))
        tjiu = next(n for n in ET.parse(REPO / rc["record"]).getroot().iter("node") if n.get("id") == "Resource")
        if rc.get("kind") == "vanilla":
            for body in rc["base_bodies"]:  # the game's record: only name, material and softbody are used
                info = rc.get("bodies", {}).get(body, rc)
                stub = ET.Element("node", id="Resource")
                for key, value in (("ID", body), ("Name", info["name"]), ("SoftbodyResourceID", info["softbody"]),
                                   ("MaterialID", info["material"])):
                    ET.SubElement(stub, "attribute", id=key, type="FixedString", value=value)
                records[body] = stub
        for body in rc["base_bodies"]:
            templates[body] = _record_template(records[body], tjiu, rc["mesh_name"])
            # arms push the breast cloth (squeeze)
            _set_attr(templates[body], "ClothColliderResourceID", colliders[race][0])
            mapping[body] = {}
    for (race, rc, mesh, frame, size, positions, cloth_r, cloth_key), cloth_map in zip(jobs, mappings):
        stem = f"{rc['prefix']}_{frame.replace('/', '_')}_{size}"
        gr2 = stage / ASSETS / f"{stem}.GR2"
        gr2.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(CLOTH_DIR / f"{stem}.{cloth_key}.GR2", gr2)
        report["races"][race] = report["races"].get(race, 0) + 1
        for body in rc["base_bodies"]:
            rid = str(uuid5(NAMESPACE, f"{body}/{frame}/{size}/{cloth_key}"))
            name = f"{attrs(records[body])['Name']}_NG_{frame.replace('/', '_')}_{size}"
            resources.append(_fill_record(templates[body], rid, name, stem, cloth_map, positions,
                                          config["cloth_params"], rc["mesh_name"]))
            mapping[body].setdefault(frame, {})[size] = rid
            report.setdefault("body_colliders", {})[rid] = colliders[race][0]
    # one-off bodies that cannot carry cloth (e.g. Orin's own mesh and flowing material): one static shape
    for name, sc in config.get("static", {}).items():
        if any(attrs(records.get(b, ET.Element("x"))).get("SourceFile") != sc["bcb_mesh"] for b in sc["base_bodies"]):
            report.setdefault("static_skipped", []).append(name)
            continue
        from uv_transfer import read_mesh
        own = read_mesh(REPO / sc["dae"], sc["geometry"])[0]  # handles her second UV set
        moved = cloth_bodies.apply_transfer(cloth_bodies.displacement_transfer(own, base), own, base,
                                            human_sized[(sc["frame"], "natural", sc["size"])])
        from nudegate.collada import ColladaMesh
        stem = f"NG_{name}_{sc['frame']}_{sc['size']}"
        with tempfile.TemporaryDirectory(prefix="static-") as tmp:
            model = ColladaMesh.load(REPO / sc["dae"], sc["geometry"])
            model.set_positions(moved.tolist())
            shaped_dae = Path(tmp) / f"{stem}.dae"
            model.save(shaped_dae)
            gr2 = stage / ASSETS / f"{stem}.GR2"
            gr2.parent.mkdir(parents=True, exist_ok=True)
            _divine(gr2_divine, "-a", "convert-model", "-s", shaped_dae, "-d", gr2, "-i", "dae", "-o", "gr2",
                    "-e", "recalculate-tangents", "-e", "conform", "--conform-path", (REPO / sc["gr2"]).resolve())
        for body in sc["base_bodies"]:
            clone = copy.deepcopy(records[body])
            rid = str(uuid5(NAMESPACE, f"{body}/static/{name}/{_hash(moved.tobytes())}"))
            _set_attr(clone, "ID", rid)
            _set_attr(clone, "Name", f"{attrs(records[body])['Name']}_NG_{sc['frame']}", "LSString")
            _set_attr(clone, "SourceFile", f"{ASSETS}/{stem}.GR2", "LSString")
            _set_attr(clone, "Template", f"{ASSETS}/{stem}.Dummy_Root.0")
            _set_attr(clone, "BoundsMin", " ".join(f"{v:.6f}" for v in moved.min(0)), "fvec3")
            _set_attr(clone, "BoundsMax", " ".join(f"{v:.6f}" for v in moved.max(0)), "fvec3")
            resources.append(clone)
            # every frame/size points at the one static body (the size spells leave her as she is)
            mapping[body] = {f"{f}/natural": {s: rid for s, _ in SIZES} for f in config["frames"]}
        report.setdefault("static", []).append(name)
    bank = stage / BANK
    bank.parent.mkdir(parents=True, exist_ok=True)
    lsx = bank.with_suffix(".lsx")
    _document("VisualBank", resources).write(lsx, encoding="utf-8", xml_declaration=True)
    _divine(divine, "-a", "convert-resource", "-s", lsx, "-d", bank)
    lsx.unlink()
    collider_bank = stage / COLLIDER_BANK
    collider_bank.parent.mkdir(parents=True, exist_ok=True)
    lsx = collider_bank.with_suffix(".lsx")
    _document("ClothColliderBank", [node for _, node in colliders.values()]).write(lsx, encoding="utf-8", xml_declaration=True)
    _divine(divine, "-a", "convert-resource", "-s", lsx, "-d", collider_bank)
    lsx.unlink()
    report["colliders"] = {race: cid for race, (cid, _) in colliders.items()}
    report["resources"] = len(resources)
    return mapping, report
