import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import yaml  # noqa: E402

from fixer import parse_error, repair  # noqa: E402

BROKEN_KOMGA = (
    "- Media:\n"
    "    - Kavita:\n"
    "        icon: kavita.png\n"
    "        href: http://x/\n"
    "\n"
    "    - Komga: \n"
    "\twidget:\n"
    "  \ttype: komga\n"
    "  \turl: http://x:2204/\n"
    "  \tusername: a\n"
    "  \tpassword: b\n"
    "        key: komgaapikey # optional\n"
    "\n"
    "    - Metube:\n"
    "        icon: metube.png\n"
    "        href: http://y/\n"
)

VALID = (
    "- Docker:\n"
    "    - Porttracker:\n"
    "        icon: mdi-lan-connect\n"
    "        href: http://x/\n"
    "        widget:\n"
    "          type: foo\n"
    "          fields: [\"a\", \"b\"]\n"
)


class RepairTests(unittest.TestCase):
    def test_broken_komga_is_repaired(self):
        self.assertIsNotNone(parse_error(BROKEN_KOMGA))
        res = repair(BROKEN_KOMGA)
        self.assertEqual(res["status"], "fixed")
        data = yaml.safe_load(res["fixed"])
        komga = data[0]["Media"][1]["Komga"]
        self.assertEqual(komga["widget"]["type"], "komga")
        self.assertEqual(komga["widget"]["password"], "b")
        self.assertEqual(data[0]["Media"][2]["Metube"]["icon"], "metube.png")
        self.assertGreater(res["changes_total"], 0)

    def test_valid_input_is_untouched(self):
        res = repair(VALID)
        self.assertEqual(res["status"], "valid")
        self.assertEqual(res["fixed"], VALID)
        self.assertEqual(res["changes_total"], 0)

    def test_crlf_and_bom_are_cleaned(self):
        res = repair("\ufeff" + VALID.replace("\n", "\r\n"))
        self.assertTrue(res["ok"])
        self.assertNotIn("\r", res["fixed"])
        self.assertNotIn("\ufeff", res["fixed"])

    def test_generic_mode_only_touches_whitespace(self):
        res = repair("a:\n\tb: 1\n", mode="generic")
        self.assertTrue(res["ok"])
        self.assertEqual(yaml.safe_load(res["fixed"]), {"a": {"b": 1}})

    def test_hopeless_input_fails_gracefully(self):
        res = repair("a: [1, 2\nb: {", mode="generic")
        self.assertFalse(res["ok"])
        self.assertEqual(res["status"], "failed")
        self.assertIsNotNone(res["error"])

    def test_warning_for_widget_without_type(self):
        res = repair("- G:\n    - S:\n        widget:\n          url: http://x\n")
        self.assertTrue(any("type" in w for w in res["warnings"]))


if __name__ == "__main__":
    unittest.main()
