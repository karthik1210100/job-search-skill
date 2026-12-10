"""The skill, agent and plugin files are well-formed and every file they point to exists."""
import json
import re
import subprocess
import sys
import unittest

from helpers import ROOT, SCRIPTS, SKILL


def front_matter(path):
    text = path.read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    assert m, f"{path} has no front matter"
    fields = {}
    for line in m.group(1).splitlines():
        km = re.match(r"^([a-z_-]+):\s*(.*)$", line)
        if km:
            fields[km.group(1)] = km.group(2).strip().strip('"')
    return fields, text[m.end():]


class SkillFile(unittest.TestCase):
    def test_name_and_description_follow_the_agent_skills_spec(self):
        fields, body = front_matter(SKILL / "SKILL.md")
        self.assertEqual(fields["name"], SKILL.name)
        self.assertRegex(fields["name"], r"^[a-z0-9]+(-[a-z0-9]+)*$")
        self.assertLessEqual(len(fields["description"]), 1024)
        self.assertNotRegex(fields["description"], r"[<>]")
        self.assertLess(len(body.splitlines()), 500, "keep SKILL.md under 500 lines; move detail to references/")

    def test_every_linked_file_exists_and_every_reference_is_linked(self):
        _, body = front_matter(SKILL / "SKILL.md")
        links = set(re.findall(r"\]\(((?:references|scripts|assets)/[^)#]+)\)", body))
        for rel in links:
            self.assertTrue((SKILL / rel).exists(), rel)
        for ref in (SKILL / "references").glob("*.md"):
            self.assertIn(f"references/{ref.name}", links, f"{ref.name} is not linked from SKILL.md")

    def test_scripts_named_in_docs_exist_and_print_help(self):
        docs = (SKILL / "SKILL.md").read_text() + "".join(p.read_text() for p in (SKILL / "references").glob("*.md"))
        named = set(re.findall(r"\b([a-z_]+\.py)\b", docs)) - {"common.py"}
        for name in named:
            self.assertTrue((SCRIPTS / name).exists(), f"docs mention {name}, which does not exist")
        for script in SCRIPTS.glob("*.py"):
            if script.name == "common.py":
                continue
            proc = subprocess.run([sys.executable, str(script), "-h"], capture_output=True, text=True, timeout=30)
            self.assertEqual(proc.returncode, 0, f"{script.name} -h failed: {proc.stderr}")

    def test_templates_used_by_init_exist(self):
        import tracker
        for tpl in tracker.TEMPLATES.values():
            self.assertTrue((SKILL / "assets" / tpl).exists(), tpl)
        json.loads((SKILL / "assets" / "preferences-template.json").read_text())
        json.loads((SKILL / "assets" / "targets-example.json").read_text())


class AgentAndPlugin(unittest.TestCase):
    def test_agent_front_matter(self):
        fields, body = front_matter(ROOT / "agents" / "application-tracker.md")
        self.assertEqual(fields["name"], "application-tracker")
        self.assertTrue(fields["description"])
        self.assertIn("tracker.py", body)

    def test_plugin_manifests(self):
        plugin = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())
        market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text())
        self.assertEqual(plugin["name"], market["plugins"][0]["name"])
        fields, _ = front_matter(SKILL / "SKILL.md")
        self.assertIn(plugin["version"], (SKILL / "SKILL.md").read_text())
        self.assertIn(f"## {plugin['version']}", (ROOT / "CHANGELOG.md").read_text())


class EvalCases(unittest.TestCase):
    def test_case_folders_load_in_claude_plugin_eval(self):
        cases = [p for p in (SKILL / "evals").iterdir() if p.is_dir() and p.name != "results"]
        self.assertTrue(cases, "no eval cases")
        for case in cases:
            self.assertRegex(case.name, r"^[a-z][a-z0-9-]*$")
            prompt = (case / "prompt.md").read_text()
            settings = re.match(r"^---\n(.*?)\n---\n", prompt, re.S)
            self.assertTrue(settings, f"{case.name}: prompt.md needs a settings block")
            keys = {ln.split(":")[0] for ln in settings.group(1).splitlines() if ln.strip()}
            self.assertLessEqual(keys, {"tags", "max_turns", "timeout_seconds", "allowed_tools"}, case.name)
            yaml = (case / "case.yaml").read_text()
            self.assertIn('schema_version: "1.1"', yaml)
            self.assertIn(f"name: {case.name}", yaml)
            graders = sorted((case / "graders").glob("*.md"))
            self.assertTrue(graders, f"{case.name} has no graders")
            for g in graders:
                self.assertTrue(g.read_text().startswith("---\ntype: "), g)
            if (case / "files").exists():
                self.assertIn("scaffold_script: place-files.sh", yaml)
                self.assertTrue((case / "place-files.sh").exists())


if __name__ == "__main__":
    unittest.main()
