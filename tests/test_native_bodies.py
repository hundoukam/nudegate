import importlib.util
from pathlib import Path
import sys
import unittest
import xml.etree.ElementTree as ET

TOOLS = Path(__file__).resolve().parents[1] / 'tools'
sys.path.insert(0, str(TOOLS))
SPEC = importlib.util.spec_from_file_location('nudegate_native_bodies', TOOLS / 'build_native_bodies.py')
NATIVE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(NATIVE)

HUMAN = 'db6e5918-8514-4dcc-8363-e8fd3c50cce5'


def visual(identifier, slots):
    node = ET.Element('node', {'id': 'Resource'})
    for key, value in (('BodySetVisual', HUMAN), ('ID', identifier), ('Name', 'S_LOW_FistGuard')):
        ET.SubElement(node, 'attribute', {'id': key, 'type': 'FixedString', 'value': value})
    children = ET.SubElement(node, 'children')
    for slot, resource in slots:
        child = ET.SubElement(children, 'node', {'id': 'Slots'})
        ET.SubElement(child, 'attribute', {'id': 'Slot', 'type': 'FixedString', 'value': slot})
        ET.SubElement(child, 'attribute', {'id': 'VisualResource', 'type': 'FixedString', 'value': resource})
    return node


def slots(node):
    return {NATIVE.attrs(s)['Slot']: NATIVE.attrs(s)['VisualResource'] for s in node.findall('./children/node[@id="Slots"]')}


class NativeBodyTests(unittest.TestCase):
    hair = {'human': [('Hair', 'hair-a'), ('Hair', 'hair-b')]}
    genitals = {'human': [('Private Parts', 'vulva')]}

    def test_helmeted_guard_gets_real_hair_and_loses_outfit(self):
        node = visual('1', [('Head', 'head'), ('HelmetHair', 'cropped'), ('Headwear', 'helm'),
                            ('Body', 'armour'), ('ModestyLeaf', 'leaf'), ('Footwear', 'boots')])
        out, removed, added = NATIVE.undress(node, 'human', self.hair, self.genitals)
        self.assertEqual(set(slots(out)), {'Head', 'Hair', 'Private Parts'})
        self.assertIn(slots(out)['Hair'], {'hair-a', 'hair-b'})
        self.assertEqual(NATIVE.attrs(out)['ShowEquipmentVisuals'], 'False')
        self.assertEqual(NATIVE.attrs(out)['BodySetVisual'], HUMAN)
        self.assertEqual(set(removed), {'HelmetHair', 'Headwear', 'Body', 'ModestyLeaf', 'Footwear'})
        self.assertEqual(len(slots(node)), 6, 'source visual must not change')

    def test_existing_hair_and_genitals_are_kept(self):
        node = visual('2', [('Head', 'head'), ('Hair', 'own'), ('Private Parts', 'own-pp')])
        out, _, added = NATIVE.undress(node, 'human', self.hair, self.genitals)
        self.assertEqual(slots(out)['Hair'], 'own')
        self.assertEqual(added, {})

    def test_added_hair_gets_a_colour_matching_skin(self):
        node = visual('3', [('Head', 'head'), ('HelmetHair', 'cropped')])
        mo = ET.SubElement(node.find('children'), 'node', {'id': 'MaterialOverrides'})
        bank = ET.SubElement(ET.SubElement(ET.SubElement(mo, 'children'), 'node', {'id': 'MaterialPresets'}), 'children')
        skin = ET.SubElement(bank, 'node', {'id': 'Object'})
        for key, value in (('GroupName', '02Skin Properties'), ('MaterialPresetResource', 'dark-skin')):
            ET.SubElement(skin, 'attribute', {'id': key, 'type': 'FixedString', 'value': value})
        colours = ({'human': [('03Hair', 'blonde')]}, {'dark-skin': [('03Hair', 'black')]})
        out, _, added = NATIVE.undress(node, 'human', self.hair, self.genitals, None, colours)
        self.assertEqual(NATIVE.presets(out)['03Hair'], 'black')
        self.assertEqual(added['hair colour'], 'black')

    def test_hair_choice_is_stable_per_npc(self):
        first = NATIVE.pick(self.hair['human'], 'npc-x')
        self.assertEqual(first, NATIVE.pick(self.hair['human'], 'npc-x'))

    def test_name_exclusions(self):
        for name in ('S_Player_Shadowheart', 'LOW_StreetKid_Girl', 'Humans_Female_Mannequin_Tattoo',
                     'S_GOB_Hireling_Fighter', 'S_WYR_Orphan',
                     'Elves_Female_Drow_Minthara_Vanity', 'KeyArt_Shadowheart', 'S_EPI_PlayerAscensionBodyDouble',
                     'Elves_Female_High_Player_bfb31ea0', 'BASE_Gnomes_Male_Regular_Player_PortraitVisual'):
            self.assertIsNotNone(NATIVE.excluded_name(name, visual=True), name)
        for name in ('S_LOW_FistOkralope', 'Humans_Female_Citizen_A', 'S_WYR_GoldenRose_Barmaid', 'Bolder_Harper',
                     'S_LOW_OldWoman_01', 'CRE_Corpse_Female', 'HUM_F_Elder_Beggar', 'S_CHA_CagerLaezel1',
                     'S_ORI_Laezel_DeadGithyankiWithMap', 'S_LOW_BhaalTemple_OrinDarkUrgeDummy'):
            self.assertIsNone(NATIVE.excluded_name(name), name)


if __name__ == '__main__':
    unittest.main()
