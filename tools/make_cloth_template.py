"""Make a matched cloth template GR2 (render mesh + cloth physics proxy) from a vanilla body GR2.

Same layout as The Jiggle Is Up's templates: LOD0 only; the render mesh is flagged Cloth with
export order 0, and a copy flagged Cloth + ClothPhysics with export order 1 is the proxy. The
exporter (tools/donor_mesh_export) later fills both from the painted body.

    python tools/make_cloth_template.py body.dae MESH_NAME out.GR2
"""
import copy
import subprocess
import sys
from pathlib import Path
import xml.etree.ElementTree as ET

NS = "http://www.collada.org/2005/11/COLLADASchema"
Q = "{%s}" % NS
GD = Path.home() / ".cache/nudegate/gr2-tools/Divine-1.20.4/Divine.exe"
ET.register_namespace("", NS)


def _rename(el, old, new):
    for node in el.iter():
        for key, value in list(node.attrib.items()):
            if old in value:
                node.set(key, value.replace(old, new))


def _extra(geometry, order, types):
    mesh = geometry.find(Q + "mesh")
    for old in mesh.findall(Q + "extra"):
        mesh.remove(old)
    extra = ET.SubElement(mesh, Q + "extra")
    tech = ET.SubElement(extra, Q + "technique", profile="LSTools")
    ET.SubElement(tech, "ExportOrder").text = str(order)
    for t in types:
        ET.SubElement(tech, "DivModelType").text = t


def make_template(dae: Path, mesh_name: str, out_gr2: Path):
    tree = ET.parse(dae)
    root = tree.getroot()
    geoms = root.find(Q + "library_geometries")
    ctrls = root.find(Q + "library_controllers")
    scene = root.find(Q + "library_visual_scenes")[0]
    keep = f"{mesh_name}-geom"
    for g in list(geoms):
        if g.get("id") != keep:
            geoms.remove(g)
    for c in list(ctrls):
        if c.find(Q + "skin").get("source") != "#" + keep:
            ctrls.remove(c)
    nodes = [n for n in scene if n.find(Q + "instance_controller") is not None]
    for n in nodes:
        if n.get("id") != f"{mesh_name}-node":
            scene.remove(n)
    geometry, controller = geoms[0], ctrls[0]
    node = next(n for n in scene if n.get("id") == f"{mesh_name}-node")
    _extra(geometry, 0, ["Cloth"])
    proxy_name = f"{mesh_name}_Cloth_Physics"
    for original, parent in ((geometry, geoms), (controller, ctrls), (node, scene)):
        clone = copy.deepcopy(original)
        _rename(clone, mesh_name, proxy_name)
        parent.append(clone)
    _extra(geoms[1], 1, ["Cloth", "ClothPhysics"])
    out_gr2 = out_gr2.resolve()
    staged = out_gr2.with_suffix(".template.dae")
    tree.write(staged, encoding="utf-8", xml_declaration=True)
    result = subprocess.run([str(GD), "-g", "bg3", "-a", "convert-model", "-s", str(staged), "-d", str(out_gr2),
                             "-i", "dae", "-o", "gr2"], capture_output=True, text=True)
    if result.returncode or "[ERROR]" in result.stdout or "[FATAL]" in result.stdout:
        raise RuntimeError(result.stdout + result.stderr)
    return out_gr2


if __name__ == "__main__":
    make_template(Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]))
    print("template written", sys.argv[3])
