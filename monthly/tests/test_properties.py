import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from monthly.properties import load_properties, matches_name  # noqa: E402


class PropertiesTest(unittest.TestCase):
    def test_nine_properties_in_order(self):
        self.assertEqual(list(load_properties()), ["49thStr", "TV", "MOC", "MUSO", "AP", "SJ", "ROP", "ORT", "EAST"])

    def test_each_name_matches_only_its_own_property(self):
        props = load_properties()
        for p in props.values():
            self.assertEqual([q.code for q in props.values() if matches_name(q, p.resman_names[0])], [p.code])

    def test_case_and_spaces_are_ignored(self):
        self.assertTrue(matches_name(load_properties()["TV"], "the vista  at winter park "))

    def test_partial_name_is_not_a_match(self):
        self.assertFalse(matches_name(load_properties()["EAST"], "The Village"))


if __name__ == "__main__":
    unittest.main()
