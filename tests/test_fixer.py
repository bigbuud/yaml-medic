import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import ai  # noqa: E402
from fixer import detect_kind, parse, repair  # noqa: E402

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

VALID_HOMEPAGE = (
    "- Docker:\n"
    "    - Porttracker:\n"
    "        icon: mdi-lan-connect\n"
    "        href: http://x/\n"
    "        widget:\n"
    "          type: foo\n"
    "          fields: [\"a\", \"b\"]\n"
)

HA_TEMPLATE = (
    "automation:\n"
    "  - alias: Test\n"
    "    trigger:\n"
    "      - platform: state\n"
    "        entity_id: sensor.x\n"
    "    action:\n"
    "      - service: notify.x\n"
    "        data:\n"
    "          message: {{ states('sensor.y') }}\n"
)


def data_of(res):
    docs, err, _ = parse(res["fixed"])
    assert err is None, err
    return docs[0]


class HomepageTests(unittest.TestCase):
    def test_broken_komga_is_repaired(self):
        res = repair(BROKEN_KOMGA)
        self.assertEqual(res["status"], "fixed")
        self.assertEqual(res["kind"], "homepage")
        komga = data_of(res)[0]["Media"][1]["Komga"]
        self.assertEqual(komga["widget"]["type"], "komga")
        self.assertEqual(komga["widget"]["password"], "b")
        self.assertEqual(komga["widget"]["key"], "komgaapikey")
        self.assertEqual(data_of(res)[0]["Media"][2]["Metube"]["icon"], "metube.png")
        self.assertEqual(res["warnings"], [])

    def test_valid_input_is_untouched(self):
        res = repair(VALID_HOMEPAGE)
        self.assertEqual(res["status"], "valid")
        self.assertEqual(res["fixed"], VALID_HOMEPAGE)
        self.assertEqual(res["changes_total"], 0)

    def test_warning_for_widget_without_type(self):
        res = repair("- G:\n    - S:\n        widget:\n          url: http://x\n")
        self.assertTrue(any("type" in w for w in res["warnings"]))


class GenericTests(unittest.TestCase):
    def test_crlf_and_bom_are_cleaned(self):
        res = repair("\ufeff" + VALID_HOMEPAGE.replace("\n", "\r\n"))
        self.assertTrue(res["ok"])
        self.assertNotIn("\r", res["fixed"])
        self.assertNotIn("\ufeff", res["fixed"])

    def test_tabs_in_generic_mode(self):
        res = repair("a:\n\tb: 1\n", mode="generic")
        self.assertTrue(res["ok"])
        self.assertEqual(data_of(res), {"a": {"b": 1}})

    def test_hopeless_input_fails_gracefully(self):
        res = repair("a: [1, 2\nb: {", mode="generic")
        self.assertFalse(res["ok"])
        self.assertEqual(res["status"], "failed")
        self.assertIsNotNone(res["error"])

    def test_duplicate_keys_warning(self):
        res = repair("a: 1\na: 2\n")
        self.assertEqual(res["status"], "valid")
        self.assertTrue(any("Dubbele sleutel 'a'" in w for w in res["warnings"]))

    def test_missing_space_after_colon(self):
        res = repair("services:\n  web:\n    image:nginx\n    restart: always\n")
        self.assertTrue(res["ok"])
        web = data_of(res)["services"]["web"]
        self.assertEqual(web, {"image": "nginx", "restart": "always"})


class ComposeTests(unittest.TestCase):
    def test_misindented_compose(self):
        broken = (
            "services:\n"
            "  web:\n"
            "    image: nginx\n"
            "   ports:\n"
            "     - \"80:80\"\n"
        )
        res = repair(broken)
        self.assertEqual(res["kind"], "compose")
        self.assertTrue(res["ok"])
        self.assertEqual(data_of(res)["services"]["web"]["ports"], ["80:80"])

    def test_sexagesimal_port_warning(self):
        res = repair("services:\n  ssh:\n    image: x\n    ports:\n      - 22:22\n")
        self.assertTrue(any("22:22" in w for w in res["warnings"]))


class HomeAssistantTests(unittest.TestCase):
    def test_unquoted_template_is_quoted(self):
        res = repair(HA_TEMPLATE)
        self.assertEqual(res["kind"], "homeassistant")
        self.assertTrue(res["ok"])
        msg = data_of(res)["automation"][0]["action"][0]["data"]["message"]
        self.assertEqual(msg, "{{ states('sensor.y') }}")

    def test_custom_tags_are_valid(self):
        text = "light: !include lights.yaml\nmqtt:\n  password: !secret mqtt_pw\n"
        res = repair(text)
        self.assertEqual(res["status"], "valid")
        self.assertEqual(res["kind"], "homeassistant")

    def test_block_scalar_is_preserved(self):
        broken = (
            "script:\n"
            "  x:\n"
            "    sequence:\n"
            "      - service: persistent_notification.create\n"
            "        data:\n"
            "          message: |\n"
            "            Line one: with colon\n"
            "            {{ states('sensor.a') }}\n"
            "     title: hi\n"
        )
        res = repair(broken)
        self.assertTrue(res["ok"])
        data = data_of(res)["script"]["x"]["sequence"][0]["data"]
        self.assertEqual(data["message"], "Line one: with colon\n{{ states('sensor.a') }}\n")
        self.assertEqual(data["title"], "hi")

    def test_colon_in_plain_value_is_quoted(self):
        res = repair("sensor:\n  - name: Energy: total\n    platform: x\n")
        self.assertTrue(res["ok"])
        self.assertEqual(data_of(res)["sensor"][0]["name"], "Energy: total")


class DetectTests(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(detect_kind("esphome:\n  name: x\nwifi:\n  ssid: !secret s\n"), "esphome")
        self.assertEqual(detect_kind("apiVersion: v1\nkind: Pod\n"), "kubernetes")
        self.assertEqual(detect_kind("on: push\njobs:\n  a:\n    runs-on: x\n"), "actions")
        self.assertEqual(detect_kind("name: x\nvalue: 1\n"), "generic")

    def test_esphome_lambda_is_valid(self):
        text = "esphome:\n  name: x\nsensor:\n  - platform: template\n    lambda: !lambda |-\n      return 1;\n"
        self.assertEqual(repair(text)["status"], "valid")


def flat(text):
    return "\n".join(line.lstrip() for line in text.split("\n"))


COMPOSE = (
    "services:\n  web:\n    image: nginx\n    ports:\n      - \"80:80\"\n    restart: always\n"
    "  db:\n    image: postgres\n    environment:\n      A: b\nnetworks:\n  p:\n    external: true\n"
)
AUTOMATIONS = (
    "- id: '1'\n  alias: a\n  triggers:\n    - trigger: time\n      at: '1'\n  actions:\n"
    "    - choose:\n        - conditions:\n            - condition: state\n              entity_id: a.b\n"
    "              state: 'on'\n          sequence:\n            - action: x.y\n      default:\n        - delay: 1\n"
)
HOMEPAGE = (
    "- Media:\n    - Plex:\n        icon: p.png\n        widget:\n          type: plex\n          key: abc\n"
    "- Infra:\n    - NAS:\n        href: http://z\n"
)


class StructureTests(unittest.TestCase):
    def test_flattened_files_are_rebuilt(self):
        for text in (COMPOSE, AUTOMATIONS, HOMEPAGE):
            res = repair(flat(text))
            self.assertTrue(res["ok"], res)
            self.assertEqual(parse(res["fixed"])[0], parse(text)[0])

    def test_sensible_files_are_untouched(self):
        for text in (COMPOSE, AUTOMATIONS, HOMEPAGE):
            self.assertEqual(repair(text)["status"], "valid")

    def test_overindented_port(self):
        res = repair("services:\n  a:\n    image: x\n    ports:\n    - 80:80\n      - 443:443\n")
        self.assertEqual(data_of(res)["services"]["a"]["ports"], ["80:80", "443:443"])

    def test_small_fixes(self):
        res = repair("a:\n  cron: */5 * * * *\n  b: \"hello\n  c: 2\n")
        self.assertEqual(data_of(res)["a"], {"cron": "*/5 * * * *", "b": "hello", "c": 2})
        res = repair("```yaml\nhomeassistant:\n  latitude 50.1\n  name: x\n```\n")
        self.assertEqual(data_of(res)["homeassistant"]["latitude"], 50.1)


class AITests(unittest.TestCase):
    SRC = ("db:\n  password: hunter2\n  url: postgres://bob:s3cr3t@host/x\n"
           "  environment:\n    - API_TOKEN=abc123\n  bad: [1\n  # api_key: oldkey99\n")

    def setUp(self):
        os.environ["GEMINI_API_KEY"] = "test"
        self.addCleanup(os.environ.pop, "GEMINI_API_KEY")

    def test_secrets_never_leave_and_come_back(self):
        seen = []

        def fake(system, prompt):
            seen.append(prompt)
            body = prompt.split("<yaml>\n")[1].split("\n</yaml>")[0]
            return {"yaml": body.replace("[1", "[1]"), "explanation": ["haakje"]}

        res = ai.ai_repair(self.SRC, ask=fake)
        for secret in ("hunter2", "s3cr3t", "abc123", "oldkey99"):
            self.assertNotIn(secret, seen[0])
            self.assertIn(secret, res["fixed"])

    def test_dropped_placeholder_is_rejected(self):
        with self.assertRaises(ai.AIError):
            ai.ai_repair(self.SRC, ask=lambda s, p: {"yaml": "db: {}\n"})

    def test_lost_content_is_reported(self):
        res = ai.ai_repair("a: 1\nb: 2\n", ask=lambda s, p: {"yaml": "a: 1\n"})
        self.assertTrue(any("Verdwenen" in w for w in res["warnings"]))


if __name__ == "__main__":
    unittest.main()
