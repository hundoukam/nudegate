"""Stage Nudegate conversion bodies built on the installed body replacer's mesh (BCB).

Each shape is the replacer's own mesh with moved vertices (see fit_conversion_bodies.py),
published as a private body resource cloned from the replacer's resource record, so the
material, softbody (jiggle) and cloth collider stay the replacer's own.
"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
from uuid import UUID, uuid5
import xml.etree.ElementTree as ET

import numpy as np

from build import REPO, attrs
from fit_conversion_bodies import GEOMETRY, f80_profile, fit
from nudegate.core import _document, _set_attr
from uv_transfer import read_mesh

NAMESPACE = UUID("3f0b1c5e-7f43-5a51-9a4d-6c2f8d7e1b90")
CONFIG = REPO / "config/conversion_bodies.json"
DONOR_DIR = REPO / "build/conv/dae"
FIT_DIR = REPO / "build/conv/fit"
ASSETS = "Generated/Public/Nudegate/Assets/ConversionBodies"
FIT_VERSION = 2  # bump when fit_conversion_bodies changes, so cached fits are redone
BANK = Path("Public/Nudegate/Content/Assets/Characters/[PAK]_ConversionBodies/_merged.lsf")


def _divine(divine, *args):
    result = subprocess.run([str(divine), "-g", "bg3", *map(str, args)], capture_output=True, text=True)
    if result.returncode or "[ERROR]" in result.stdout or "[FATAL]" in result.stdout:
        raise RuntimeError(f"Divine failed {args}: {result.stdout} {result.stderr}")
    return result.stdout


def load_config():
    return json.loads(CONFIG.read_text(encoding="utf-8"))


def shapes(config):
    return [name for name, weight in config["weights"].items() if name != "replacer" and weight > 0]


def choose(config, seed):
    """Stable weighted pick per NPC appearance."""
    weights = {k: v for k, v in config["weights"].items() if v > 0}
    total = sum(weights.values())
    roll = int.from_bytes(hashlib.sha256(f"nudegate-shape/{seed}".encode()).digest()[:8], "big") / 2 ** 64 * total
    for name, weight in weights.items():
        roll -= weight
        if roll < 0:
            return name
    return next(reversed(weights))


def stage_conversion_bodies(stage, divine, mods_dir, gr2_divine):
    """Write GR2s + a VisualBank into stage. Returns {base_body: {shape: private resource id}} and a report."""
    config = load_config()
    pak = Path(mods_dir) / config["replacer_pak"]
    if not pak.is_file():
        return {}, {"skipped": f"{config['replacer_pak']} not installed"}
    with tempfile.TemporaryDirectory(prefix="conv-") as tmp:
        tmp = Path(tmp)
        mesh = tmp / "replacer.GR2"
        _divine(divine, "-a", "extract-single-file", "-s", pak, "-f", config["replacer_mesh"], "-d", mesh)
        bank_lsf = tmp / "bank.lsf"
        _divine(divine, "-a", "extract-single-file", "-s", pak, "-f", config["replacer_bank"], "-d", bank_lsf)
        _divine(divine, "-a", "convert-resource", "-s", bank_lsf, "-d", tmp / "bank.lsx")
        sources = {}
        for node in ET.parse(tmp / "bank.lsx").getroot().iter("node"):
            if node.get("id") == "Resource" and attrs(node).get("ID") in config["base_bodies"]:
                sources[attrs(node)["ID"]] = node
        if set(sources) != set(config["base_bodies"]) or {attrs(n)["SourceFile"] for n in sources.values()} != {config["replacer_mesh"]}:
            return {}, {"skipped": "replacer body records changed; refit needed"}
        dae = tmp / "replacer.dae"
        _divine(gr2_divine, "-a", "convert-model", "-s", mesh, "-d", dae, "-i", "gr2", "-o", "dae")
        positions, tris, _ = read_mesh(dae, GEOMETRY)
        fingerprint = hashlib.sha256(positions.tobytes()).hexdigest()[:16]
        from nudegate.collada import ColladaMesh
        resources, mapping, report = [], {body: {} for body in sources}, {"shapes": {}, "replacer_mesh_sha": fingerprint}
        FIT_DIR.mkdir(parents=True, exist_ok=True)
        for name in shapes(config):
            cached = FIT_DIR / f"{name}.{fingerprint}.v{FIT_VERSION}.npy"
            if cached.is_file():
                shaped = np.load(cached)
                stats = {"cached": True}
            elif name.startswith("f80"):
                strength = {"f80": 1.0, "f80_soft": 0.7, "f80_max": 1.35}[name]
                shaped, stats = f80_profile(positions, tris, strength), {"strength": strength}
            else:
                target, target_tris, _ = read_mesh(DONOR_DIR / f"{name}.dae", GEOMETRY)
                shaped, stats = fit(positions, tris, target, target_tris)
            np.save(cached, shaped)
            model = ColladaMesh.load(dae, GEOMETRY)
            model.set_positions(shaped.tolist())
            shaped_dae = tmp / f"{name}.dae"
            model.save(shaped_dae)
            gr2 = stage / ASSETS / f"{name}.GR2"
            gr2.parent.mkdir(parents=True, exist_ok=True)
            _divine(gr2_divine, "-a", "convert-model", "-s", shaped_dae, "-d", gr2, "-i", "dae", "-o", "gr2",
                    "-e", "recalculate-tangents", "-e", "conform", "--conform-path", mesh)
            source_file = f"{ASSETS}/{name}.GR2"
            for body, node in sources.items():
                clone = copy.deepcopy(node)
                private = str(uuid5(NAMESPACE, f"{body}/{name}/{fingerprint}"))
                _set_attr(clone, "ID", private)
                _set_attr(clone, "Name", f"{attrs(node)['Name']}_NG_{name}", "LSString")
                _set_attr(clone, "SourceFile", source_file, "LSString")
                _set_attr(clone, "Template", f"{ASSETS}/{name}.Dummy_Root.0")
                lo, hi = shaped.min(0), shaped.max(0)
                _set_attr(clone, "BoundsMin", " ".join(f"{v:.6f}" for v in lo), "fvec3")
                _set_attr(clone, "BoundsMax", " ".join(f"{v:.6f}" for v in hi), "fvec3")
                resources.append(clone)
                mapping[body][name] = private
            report["shapes"][name] = {k: v for k, v in stats.items() if not isinstance(v, (list, dict))}
        bank = stage / BANK
        bank.parent.mkdir(parents=True, exist_ok=True)
        lsx = bank.with_suffix(".lsx")
        _document("VisualBank", resources).write(lsx, encoding="utf-8", xml_declaration=True)
        _divine(divine, "-a", "convert-resource", "-s", lsx, "-d", bank)
        lsx.unlink()
    return mapping, report
