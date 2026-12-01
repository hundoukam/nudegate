"""Build Nudegate 0.5.0: undress adult female NPCs onto the player's installed body mod.

Earlier packages swapped NPCs onto private donor meshes. This package keeps each
NPC's own body set, so whatever body replacer and physics mod the player uses on
their Tav (BCB, The Jiggle Is Up, ...) applies to NPCs as well. It also gives
helmeted NPCs real hair, and covers generic townsfolk, not only named NPCs.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
from uuid import uuid5
import xml.etree.ElementTree as ET

from build import REPO, Database, attrs, find_divine, package_order, prepare, read_back_package, run
from nudegate.core import CLOTHING_SLOTS, MINOR_BASES, MINOR_TAGS, MINOR_TEXT, _document, _set_attr
from npc_actor_sources import actor_sources
from npc_actor_visuals import _minor_evidence, _read_actors
from npc_mod_sources import overlay_active_mods

VERSION_LABEL = "0.5.0"
VERSION = str(5 << 47)
PAK_NAME = f"Nudegate-{VERSION_LABEL}-Native-Bodies.pak"
MODULE_UUID = "829677c5-f5ad-46dd-bb8f-4c454e88e7ef"
DEFAULT_DATA = Path(r"C:\Program Files (x86)\Steam\steamapps\common\Baldurs Gate 3\Data")
DEFAULT_OUTPUT = REPO / f"dist/Nudegate-{VERSION_LABEL}-Native-Bodies"
VISUAL_BANK = Path("Public/Nudegate/Content/[PAK]_CharacterVisuals/_merged.lsf")

# Adult female body sets (vanilla IDs, which BCB and The Jiggle Is Up override in place).
# Gnome, halfling and pixie (child-sized) and companion-only bodies are left out on purpose.
TARGET_BODIES = {
    "db6e5918-8514-4dcc-8363-e8fd3c50cce5": "human",     # HUM_F_NKD_Body_A
    "9e43f0e4-d063-d85c-87b4-470d569645db": "human",     # ELF_F_NKD_Body_A
    "9725b3db-6e40-054b-dc49-b8e479bc0cba": "human",     # HUM_FS_NKD_Body_A (strong)
    "edb26736-c3d5-72a7-b69a-16b5720ba664": "human",     # ELF_FS_NKD_Body_A (strong)
    "eb3c0791-a63f-03b1-ca00-8162f56a8355": "human",     # HUM_F_NKD_Body_Umberlee
    "546b72f6-7a4a-836b-b21d-fd136f97255a": "human",     # HUM_F_NKD_Body_Torn_A
    "ec306c34-e63e-091a-35d9-e26afab356bb": "human",     # HUM_F_NKD_Body_A_InjuryArm
    "b04e6794-1791-73fe-751f-58a98b23a732": "human",     # HUM_F_NKD_Body_A_Grey_A
    "a11d3d46-706c-ab72-8b5f-e7482dd65230": "human",     # HUM_F_NKD_Body_Nightsong
    "d8d9aee4-098a-dcda-08b4-6d03ea392d49": "human",     # HUM_FS_NKD_Body_Nightsong
    "b5204b61-ed20-f559-6181-7b0c743a3bf4": "human",     # HUM_F_NKD_Body_A_Glow
    "f66602a4-0bfe-f580-c8ae-79f6228e41bf": "human",     # DEVA_HUM_F_NKD_Body_A
    "6619c97b-4e90-dc9e-d875-46504949a9b1": "human",     # HUM_F_NKD_Body_Orin
    "820ddd41-7946-f026-099f-7034983d50d2": "tiefling",  # TIF_F_NKD_Body_A
    "9fd62078-b993-c3b1-ca74-ffbc04fd5c86": "tiefling",  # TIF_F_NKD_Body_A_Glow
    "55f471ab-c6af-273d-6afa-1fb0a12d62b0": "tiefling",  # TIF_F_NKD_Body_A_BrokenLegs
    "a89dc12f-f2d2-f66b-cb25-eebbaa429a25": "tiefling",  # TIF_FS_NKD_Body_A (strong)
    "0b9de5f7-6a18-298b-1f3b-762e0ad32d4e": "tiefling",  # CAMBION_F_NKD_Body_A
    "3f296388-95ad-3f20-1853-a4cad0394ac7": "tiefling",  # CAMBION_F_NKD_Body_A_Ascended
    "b7bfa2d3-4dad-d8a3-8639-9e3dddb97a00": "githyanki", # GTY_F_NKD_Body_A
    "774a9359-3d67-4021-b32f-6c229d709741": "dwarf",     # DWR_F_NKD_Body_A
    "ecf0a1f3-1874-8f5c-dde4-40d57af42fe6": "halforc",   # HRC_F_NKD_Body_A
    "1bc777ea-608c-bac0-76ed-60c052040089": "dryad",     # DRYAD_F_Body
    "691326d2-1506-970a-2ca4-ebc84b64c877": "human",     # HUM_F_NKD_Elder_Body_A (older women; BCB replaces it too)
    "42ca1319-a97a-b58e-73c6-4ed6ddfbbddf": "tiefling",  # Placeholder_CAMBION_F (incubus female form)
    "bd627273-b318-ee6c-72d1-ac5f46583c4f": "githyanki", # GTY_F_NKD_Body_Vlaakith
    "99911834-d7c2-481e-2eca-202587d6e3a8": "dragonborn",# DGB_F body
    "1fa27f62-e62c-9f64-28dd-cfab6362c850": "goblin",    # GOB_F_NKD_Body_A (goblin children use another body)
    "3833f7b7-c392-72ab-baa6-cd4a4c4ab593": "harpy",     # HARPY_Body_A
    "10385214-a9d5-28bc-2b88-11e65caa72a8": "ogre",      # OGRE_F_NKD_Body_A
    "ef682ff5-7233-aed7-0e0e-47f765b3731d": "hag",       # HAG_Green_NKD_Body_A
    "2591b917-bab0-466e-93d7-30b463fe126c": "ogre",      # ZOM_OGRE_F (zombie ogress)
    "637f1a4d-1979-a3d3-b510-dd8ee4f8435d": "mummy",     # Mummy humans female
}
# Crowd walkers bake clothes and head into one low-detail body: rebuild them on the full nude rig.
CROWD_BODIES = {
    "5d556cb7-33db-ccce-157a-e58b66efdf9c": ("db6e5918-8514-4dcc-8363-e8fd3c50cce5", "4b8ff439-0a98-6e6c-ad48-c695c1c29b27"),
    "cdc38a74-e0d3-7813-cf98-a570123d995f": ("db6e5918-8514-4dcc-8363-e8fd3c50cce5", "4b8ff439-0a98-6e6c-ad48-c695c1c29b27"),
    "deb34b37-f221-87ef-341a-ce1b5689be5f": ("db6e5918-8514-4dcc-8363-e8fd3c50cce5", "4b8ff439-0a98-6e6c-ad48-c695c1c29b27"),
    "cbf782e5-a723-e817-b53f-712f07a20385": ("774a9359-3d67-4021-b32f-6c229d709741", "7f96a865-11e1-8ad2-16dc-9a66621fbf75"),
    "88c61d36-d7db-9967-5dd0-2fd1844ecd90": ("774a9359-3d67-4021-b32f-6c229d709741", "7f96a865-11e1-8ad2-16dc-9a66621fbf75"),
    "684bec0b-ec1a-fa71-5553-537a4b59b897": ("774a9359-3d67-4021-b32f-6c229d709741", "7f96a865-11e1-8ad2-16dc-9a66621fbf75"),
}
REMOVE_SLOTS = set(CLOTHING_SLOTS) | {"ModestyLeaf", "HelmetHair"}
HAIR_SLOTS = ("Hair", "Hair DWR")
# Party members and their stand-ins keep their equipment visuals.
# Player/Tav creation bases ("Elves_Female_High_Player", portrait visuals) drive your own characters: never touch them.
PARTY = re.compile(r"S_Player_|(?:^|_)Player(?:_|$)|PortraitVisual|(?:^|_)CC_|(?:^|_)ORIGIN_|Hireling|CharacterCreation|"
                   r"Avatar|_Tav_|BodyDouble|Daisy|KeyArt|Trailer|Dummy_", re.I)
# Companion names only block the companions' own appearances, never NPCs that merely mention them.
COMPANION_VISUAL = re.compile(r"Minthara|DrowCommander|(?<!Cager)Lae'?zel|Karlach|Jaheira(?!s)|Shadowheart$", re.I)
# Adults whose names trip the word filters (checked in game 2026-12-01).
ADULT_OVERRIDES = re.compile(r"Mother(?:_\d+)?(?:_[0-9a-f-]{36})?$|Mother_|JaheirasEldestDaughter|S_DEN_Apprentice|MissingKidsMother|ScaredChildMother|YoungLover|"
                             r"DarkJusticiar|ViconiaCultist|CazadorsPalace_RitualRoom_Spawn|CazadorsPalace_Cells_Prisoner|"
                             r"Vampire_Spawn_(Elf|Tiefling|Human)", re.I)
# Elderly, dead or spectral characters and anything not clearly a living adult.
# Generic townsfolk/crowd appearances that no placed NPC or template names, but that scripts and
# crowd spawners can still use; converting an unused one changes nothing. Never CC/origin presets.
GENERIC_NPC = re.compile(r"(?:^|_)(?:Crowd|Citizen|Civilian|Refugee|Commoner|Peasant|Beggar|Onlooker|Patron|Worker|"
                         r"Merchant|Vendor|Labou?rer|Sailor|Dockworker|Servant|Guard)(?:_|$)", re.I)
EXCLUDED_WORDS = re.compile(
    r"(?:^|_)(baby|infant|child|children|kid|kids|girl|teen|young|youth|orphan|student|apprentice|daughter|niece|"
    r"ward|urchin|waif|mannequin|statue|doll|puppet)(?:_|$)", re.I)


def tokens(name):
    """Split UpperCamel and snake names into lowercase underscore tokens."""
    spaced = re.sub(r"([a-z])([A-Z])", r"\1_\2", name or "")
    return "_" + "_".join(t for t in re.split(r"[^A-Za-z]+", spaced) if t).lower() + "_"


def excluded_name(name, visual=False):
    if not name:
        return None
    if PARTY.search(name) or (visual and COMPANION_VISUAL.search(name)):
        return "party member or player template"
    if MINOR_TEXT.search(name) or EXCLUDED_WORDS.search(tokens(name)):
        return "name suggests a minor or an object"
    return None


def template_flags(db, template_id, cache):
    if template_id in cache:
        return cache[template_id]
    reason = None
    if template_id in db.templates:
        for ancestor in db.ancestry(template_id):
            node = db.templates.get(ancestor)
            if ancestor in MINOR_BASES or (node is not None and _minor_evidence(node)):
                reason = "minor evidence in template chain"
                break
            if node is not None and (why := excluded_name(attrs(node).get("Name"))):
                reason = why
                break
        if reason is None and db.inherited_tags(template_id) & MINOR_TAGS:
            reason = "minor tag in template chain"
    cache[template_id] = reason
    return reason


def reviewed_adults():
    """Template and placement IDs that earlier releases reviewed by hand as adults."""
    ids = set()
    for name in ("adults", "npc_donor_adults", "npc_actor_adults", "npc_replacer_placements"):
        data = json.loads((REPO / f"config/{name}.json").read_text(encoding="utf-8"))
        for row in data.get("adults", data.get("actors", [])):
            if row.get("enabled", True) and row.get("review", {}).get("adult") is True:
                ids.add(row.get("actor_id") or row["template_id"])
    return ids


HARD_BLOCKS = ("minor", "party")


def collect_consumers(db, actors, reviewed=frozenset()):
    consumers = defaultdict(list)
    cache = {}
    for template_id, node in db.templates.items():
        if db.effective_attr(template_id, "Type") != "character":
            continue
        visual = db.effective_attr(template_id, "CharacterVisualResourceID")
        if visual:
            consumers[visual].append({"kind": "template", "id": template_id, "name": attrs(node).get("Name"),
                                      "blocked": template_flags(db, template_id, cache),
                                      "reviewed": template_id in reviewed})
    for actor in actors.values():
        if (actor["name"] or "").startswith("S_VO_") or "VoiceDummy" in (actor["name"] or ""):
            continue  # invisible voice-over stand-ins, never rendered
        minor = actor["minor"]
        if minor == "minor indication in Name" and ADULT_OVERRIDES.search(actor["name"] or ""):
            minor = None  # e.g. S_GLO_YoungLover_02 (Bex) is an adult
        blocked = minor or excluded_name(actor["name"]) or template_flags(db, actor["parent_id"], cache)
        consumers[actor["effective_visual"]].append({"kind": "placed", "id": actor["actor_id"],
                                                     "name": actor["name"], "blocked": blocked,
                                                     "reviewed": actor["actor_id"] in reviewed})
    return consumers


def slot_pools(db, slot_names):
    """Most common resources per body family for the given slots, used across real NPCs."""
    pools = defaultdict(Counter)
    for node in db.visuals.values():
        family = TARGET_BODIES.get(attrs(node).get("BodySetVisual"))
        if not family:
            continue
        for slot in node.findall("./children/node[@id='Slots']"):
            values = attrs(slot)
            if values.get("Slot") in slot_names and values.get("VisualResource"):
                pools[family][(values["Slot"], values["VisualResource"])] += 1
    return {family: [key for key, _ in counter.most_common(24)] for family, counter in pools.items()}


def head_pools(db):
    """Common heads per exact body set, for crowd walkers that never had a head slot."""
    pools = defaultdict(Counter)
    for node in db.visuals.values():
        body = attrs(node).get("BodySetVisual")
        for slot in node.findall("./children/node[@id='Slots']"):
            values = attrs(slot)
            if values.get("Slot") == "Head" and values.get("VisualResource"):
                pools[body][("Head", values["VisualResource"])] += 1
    return {body: [key for key, _ in counter.most_common(24)] for body, counter in pools.items()}


def presets(node):
    """{group name: material preset} for one visual's MaterialPresets."""
    found = {}
    for obj in node.findall("./children/node[@id='MaterialOverrides']/children/node[@id='MaterialPresets']/children/node"):
        values = attrs(obj)
        if values.get("MaterialPresetResource"):
            found[values.get("GroupName")] = values["MaterialPresetResource"]
    return found


def hair_colour_pools(db):
    """Hair colour presets per family and per skin preset, from NPCs that already have both."""
    by_family, by_skin = defaultdict(Counter), defaultdict(Counter)
    for node in db.visuals.values():
        family = TARGET_BODIES.get(attrs(node).get("BodySetVisual"))
        found = presets(node)
        hair = found.get("03Hair")
        if family and hair:
            by_family[family][hair] += 1
            if found.get("02Skin Properties"):
                by_skin[found["02Skin Properties"]][hair] += 1
    return ({f: [("03Hair", h) for h, _ in c.most_common(16)] for f, c in by_family.items()},
            {k: [("03Hair", h) for h, _ in c.most_common(3)] for k, c in by_skin.items()})


def set_preset(node, group, resource):
    overrides = node.find("./children/node[@id='MaterialOverrides']")
    if overrides is None:
        children = node.find("children")
        overrides = ET.SubElement(children, "node", {"id": "MaterialOverrides"})
        ET.SubElement(overrides, "attribute", {"id": "MaterialResource", "type": "FixedString", "value": ""})
    container = overrides.find("children")
    if container is None:
        container = ET.SubElement(overrides, "children")
    bank = container.find("node[@id='MaterialPresets']")
    if bank is None:
        bank = ET.SubElement(container, "node", {"id": "MaterialPresets"})
    objects = bank.find("children")
    if objects is None:
        objects = ET.SubElement(bank, "children")
    obj = ET.SubElement(objects, "node", {"id": "Object"})
    for key, kind, value in (("ForcePresetValues", "bool", "True"), ("GroupName", "FixedString", group),
                             ("MapKey", "FixedString", group), ("MaterialPresetResource", "FixedString", resource)):
        ET.SubElement(obj, "attribute", {"id": key, "type": kind, "value": value})


def pick(pool, seed):
    return max(pool, key=lambda key: hashlib.sha256(f"{seed}/{key[1]}".encode()).digest())


def undress(node, family, hair_pool, genital_pool, heads=None, colours=None):
    """Return an override of one CharacterVisual with outfit slots removed and gaps filled."""
    visual = copy.deepcopy(node)
    identifier = attrs(visual)["ID"]
    crowd = CROWD_BODIES.get(attrs(visual).get("BodySetVisual"))
    if crowd:
        _set_attr(visual, "BodySetVisual", crowd[0])
        _set_attr(visual, "BaseVisual", crowd[1])
    children = visual.find("children")
    if children is None:
        children = ET.SubElement(visual, "children")
    removed = []
    for slot in children.findall("node[@id='Slots']"):
        name = attrs(slot).get("Slot")
        if name in REMOVE_SLOTS:
            removed.append(name)
            children.remove(slot)
    names = {attrs(slot).get("Slot") for slot in children.findall("node[@id='Slots']")}
    added = {}

    def add(slot_name, resource):
        slot = ET.SubElement(children, "node", {"id": "Slots"})
        for key, value in (("Bone", ""), ("Slot", slot_name), ("VisualResource", resource)):
            ET.SubElement(slot, "attribute", {"id": key, "type": "FixedString", "value": value})
        added[slot_name] = resource

    if crowd and "Head" not in names and heads and heads.get(crowd[0]):
        add(*pick(heads[crowd[0]], identifier))
    if not names.intersection(HAIR_SLOTS) and family in hair_pool:
        add(*pick(hair_pool[family], identifier))
        found = presets(visual)
        if colours and "03Hair" not in found:
            by_family, by_skin = colours
            pool = by_skin.get(found.get("02Skin Properties")) or by_family.get(family)
            if pool:
                colour = pick(pool, identifier)[1]
                set_preset(visual, "03Hair", colour)
                added["hair colour"] = colour
    if "Private Parts" not in names and family in genital_pool:
        add(*pick(genital_pool[family], identifier))
    _set_attr(visual, "ShowEquipmentVisuals", "False", "bool")
    return visual, removed, added


NATIVE_FILES = REPO / "mod/native"
SIZE_DATA = Path("Mods/Nudegate/ScriptExtender/Lua/SizeData.lua")


def write_size_data(stage, table, bodies=None):
    """Lua table for the breast size spells: base appearance -> default size, size copies."""
    from breast_sizes_bcb import SIZE_NAMES
    lines = ["-- Generated by tools/build_native_bodies.py; do not edit.", "return {",
             "  sizes = {" + ", ".join(f'"{n}"' for n in SIZE_NAMES) + "},", "  visuals = {"]
    for visual, (index, ids) in sorted(table.items()):
        lines.append(f'    ["{visual}"] = {{{index + 1}, ' + ", ".join(f'"{i}"' for i in ids) + "},")
    lines.append("  },")
    lines.append("  bodies = {")  # Nudegate body resource -> its race's arm collider (physics settings)
    for rid, collider in sorted((bodies or {}).items()):
        lines.append(f'    ["{rid}"] = "{collider}",')
    lines += ["  },", "}", ""]
    path = stage / SIZE_DATA
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def stage_native_files(stage, divine):
    """Spells, shapeshift rule, Script Extender scripts and strings from mod/native."""
    for source in NATIVE_FILES.rglob("*"):
        if not source.is_file():
            continue
        target = stage / source.relative_to(NATIVE_FILES)
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.suffix == ".xml" and "Localization" in source.parts:
            run(divine, "-a", "convert-loca", "-s", source, "-d", target.with_suffix(".loca"))
        else:
            shutil.copyfile(source, target)


def write_meta(stage):
    tree = ET.parse(REPO / "mod/Mods/Nudegate/meta.lsx")
    info = tree.find('.//node[@id="ModuleInfo"]')
    values = {"Name": "Nudegate Body Replacer",
              "Description": "Undresses adult female NPCs onto your installed body mod, so NPCs share your "
                             "Tav's body and physics. Helmeted NPCs get real hair.",
              "UUID": MODULE_UUID, "Version64": VERSION}
    for key, value in values.items():
        info.find(f'attribute[@id="{key}"]').set("value", value)
    info.find('children/node[@id="PublishVersion"]/attribute[@id="Version64"]').set("value", VERSION)
    destination = stage / "Mods/Nudegate/meta.lsx"
    destination.parent.mkdir(parents=True, exist_ok=True)
    tree.write(destination, encoding="utf-8", xml_declaration=True)


def profile_without_self(profile, folder):
    """The active mod overlay must not read this package's own previous overrides."""
    tree = ET.parse(profile)
    mods = tree.find("./region[@id='ModuleSettings']/node[@id='root']/children/node[@id='Mods']/children")
    for item in list(mods):
        if attrs(item).get("UUID") == MODULE_UUID:
            mods.remove(item)
    handle, path = tempfile.mkstemp(suffix=".lsx", dir=folder)
    os.close(handle)
    tree.write(path, encoding="utf-8", xml_declaration=True)
    return Path(path)


def build(args):
    output = args.output.resolve()
    if output.exists():
        raise ValueError(f"Output already exists. Choose a fresh --output directory: {output}")
    packages = package_order(args.game_data)
    db = Database.load(prepare(args.game_data, args.divine, args.cache, packages), packages)
    actor_paths, _ = actor_sources(args.game_data, packages, args.cache.parent / "npc-actors", args.divine)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="native-bodies-", dir=output.parent) as tmp:
        work = Path(tmp)
        profile = profile_without_self(args.profile, work)
        active_paths, overlay = overlay_active_mods(db, args.profile.parent.parent.parent / "Mods", profile,
                                                    args.cache.parent / "npc-active-mods", args.divine)
        actors = _read_actors(db, actor_paths + active_paths)
        consumers = collect_consumers(db, actors, reviewed_adults())
        hair_pool = slot_pools(db, HAIR_SLOTS)
        genital_pool = slot_pools(db, {"Private Parts"})
        heads = head_pools(db)
        colours = hair_colour_pools(db)

        overrides, roster, skipped, skipped_detail = [], [], Counter(), []
        for visual_id, node in sorted(db.visuals.items()):
            body = attrs(node).get("BodySetVisual")
            family = TARGET_BODIES.get(CROWD_BODIES.get(body, (body,))[0])
            if not family:
                continue
            users = consumers.get(visual_id, [])
            if not users and not GENERIC_NPC.search(attrs(node).get("Name") or ""):
                skipped["not used by any NPC"] += 1
                continue
            reason = excluded_name(attrs(node).get("Name"), visual=True) or next(
                (user["blocked"] for user in users if user["blocked"]), None)
            if reason and (any(user["reviewed"] for user in users) or
                           ADULT_OVERRIDES.search(attrs(node).get("Name") or "") or
                           any(ADULT_OVERRIDES.search(user["name"] or "") for user in users)):
                # A hand-reviewed adult overrides the name heuristics, never a minor or party block.
                reason = next((why for why in [excluded_name(attrs(node).get("Name"), visual=True)] +
                               [user["blocked"] for user in users]
                               if why and why.startswith(HARD_BLOCKS)), None)
            if reason:
                skipped[reason] += 1
                skipped_detail.append({"visual": attrs(node).get("Name"), "reason": reason})
                continue
            override, removed, added = undress(node, family, hair_pool, genital_pool, heads, colours)
            overrides.append(override)
            roster.append({"visual_id": visual_id, "visual": attrs(node).get("Name"), "family": family,
                           "body": attrs(node).get("BodySetVisual"), "removed": removed, "added": added,
                           "npcs": sorted({u["name"] or u["id"] for u in users})[:6],
                           "placed": sum(u["kind"] == "placed" for u in users)})
        if not overrides:
            raise ValueError("No eligible NPC visuals found")

        stage = work / "stage"
        conversion_report = {"skipped": "disabled"}
        variants, size_table = [], {}
        if args.conversion_bodies:
            from breast_sizes_bcb import SIZE_NAMES
            from conversion_bodies import NAMESPACE, choose, load_config, stage_conversion_bodies
            mods_dir = args.profile.parent.parent.parent / "Mods"
            mapping, conversion_report = stage_conversion_bodies(stage, args.divine, mods_dir, args.gr2_divine)
            config = load_config()
            for override, row in zip(overrides, roster):
                frames = mapping.get(attrs(override).get("BodySetVisual"))
                if not frames:
                    continue
                frame, size = choose(config, row["visual_id"], list(frames))
                row["shape"], row["size"] = frame, size
                _set_attr(override, "BodySetVisual", frames[frame][size])
                # one copy of this appearance per breast size, for the expansion spells
                ids = []
                for step in SIZE_NAMES:
                    clone = copy.deepcopy(override)
                    vid = str(uuid5(NAMESPACE, f"{row['visual_id']}/size/{step}"))
                    _set_attr(clone, "ID", vid)
                    _set_attr(clone, "Name", f"{attrs(override).get('Name')}_NG_{step}", "LSString")
                    _set_attr(clone, "BodySetVisual", frames[frame][step])
                    variants.append(clone)
                    ids.append(vid)
                size_table[row["visual_id"]] = (SIZE_NAMES.index(size), ids)
            write_size_data(stage, size_table, conversion_report.get("body_colliders"))
        bank = stage / VISUAL_BANK
        bank.parent.mkdir(parents=True, exist_ok=True)
        source = bank.with_suffix(".lsx")
        _document("CharacterVisualBank", overrides + variants).write(source, encoding="utf-8", xml_declaration=True)
        run(args.divine, "-a", "convert-resource", "-s", source, "-d", bank)
        source.unlink()
        write_meta(stage)
        stage_native_files(stage, args.divine)
        delivery = work / "delivery"
        delivery.mkdir()
        pak = delivery / PAK_NAME
        run(args.divine, "-a", "create-package", "-s", stage, "-d", pak, "-c", "lz4")
        documents = read_back_package(args.divine, pak, stage, work / "verify")
        shipped = documents[VISUAL_BANK.as_posix()].findall("./region/node/children/node")
        if {attrs(n)["ID"] for n in shipped} != {r["visual_id"] for r in roster} | {attrs(v)["ID"] for v in variants}:
            raise ValueError("Package round trip changed the visual set")
        for node in shipped:
            slots = {attrs(s).get("Slot") for s in node.findall("./children/node[@id='Slots']")}
            if slots & REMOVE_SLOTS or attrs(node).get("ShowEquipmentVisuals") != "False":
                raise ValueError(f"Outfit remains on {attrs(node).get('Name')}")

        families = Counter(r["family"] for r in roster)
        report = {"version": VERSION_LABEL, "package": PAK_NAME, "visuals": len(roster),
                  "placed_npcs": sum(r["placed"] for r in roster), "families": families,
                  "hair_added": sum("Hair" in r["added"] or "Hair DWR" in r["added"] for r in roster),
                  "genitals_added": sum("Private Parts" in r["added"] for r in roster),
                  "skipped": skipped, "active_mods": overlay["active_packages_with_banks"],
                  "shapes": Counter(r.get("shape", "own body") for r in roster),
                  "sizes": Counter(r["size"] for r in roster if "size" in r),
                  "size_variants": len(variants),
                  "conversion_bodies": conversion_report,
                  "roster": roster, "skipped_detail": skipped_detail, "in_game": "not tested"}
        (delivery / "native-bodies-report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        lines = [f"Nudegate {VERSION_LABEL} Native Bodies", "",
                 f"{len(roster)} NPC appearances undressed ({report['placed_npcs']} placed NPCs).",
                 "NPCs keep their own body set, so your installed body mod and physics apply to them.", "",
                 "Appearance | Body family | Body shape | Hair added | Example NPCs"]
        for r in sorted(roster, key=lambda r: (r["visual"] or "").casefold()):
            hair = "yes" if r["added"].keys() & set(HAIR_SLOTS) else ""
            lines.append(f"{r['visual']} | {r['family']} | {r.get('shape', 'own body')} | {hair} | {', '.join(r['npcs'][:3])}")
        (delivery / "NPC-roster.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        delivery.rename(output)
    print(output / PAK_NAME)
    print(json.dumps({k: report[k] for k in ("visuals", "placed_npcs", "families", "hair_added",
                                             "genitals_added", "skipped", "shapes", "conversion_bodies")}, indent=1))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game-data", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--cache", type=Path, default=Path.home() / ".cache/nudegate/sources")
    parser.add_argument("--profile", type=Path, default=Path(os.environ.get("LOCALAPPDATA", ""))
                        / "Larian Studios/Baldur's Gate 3/PlayerProfiles/Public/modsettings.lsx")
    parser.add_argument("--divine", type=Path, default=find_divine())
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--gr2-divine", type=Path,
                        default=Path.home() / ".cache/nudegate/gr2-tools/Divine-1.20.4/Divine.exe")
    parser.add_argument("--no-conversion-bodies", dest="conversion_bodies", action="store_false",
                        help="keep every NPC on the installed body mod (no reshaped conversion bodies)")
    build(parser.parse_args())
