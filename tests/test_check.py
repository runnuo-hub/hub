"""Offline checks for the first-submission review tool."""

from copy import deepcopy
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import check


class RecipeTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.recipe = self.root / "example"
        self.recipe.mkdir()
        example = (ROOT / "README.md").read_text(encoding="utf-8")
        package, meta = re.findall(r"```toml\n(.*?)```", example, flags=re.S)
        (self.recipe / "package.toml").write_text(package, encoding="utf-8")
        (self.recipe / "metainfo.toml").write_text(meta, encoding="utf-8")
        self.package, self.meta = tomllib.loads(package), tomllib.loads(meta)
        self.entry = {
            "id": "commandcode-goat", "version": "0.0.1", "kind": "provider",
            "publisher": "Runnuo", "name": "Command Code GOAT", "description": self.meta["summary"],
            "digest": self.package["digest"],
            "files": [{"path": path, "sha256": pin, "size": 42}
                      for path, pin in self.package["files"].items()],
        }
        self.catalog = {"schema": 2, "target": "linux-x86_64", "entries": [self.entry],
                        "version": 2, "expires": 2000000000}
        self.index = self.root / "catalog.json"
        self.index.write_text(json.dumps(self.catalog), encoding="utf-8")

    def test_cli_accepts_readme_recipe_with_or_without_local_catalog(self):
        for args in ([], ["--catalog", self.index]):
            run = subprocess.run([sys.executable, "-IB", ROOT / "check.py", self.recipe, *args],
                                 cwd=self.root, text=True, capture_output=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertIn("io.github.runnuo.CommandCodeGoat", run.stdout)

    def test_rejects_unexpected_fields_and_mismatched_ids(self):
        for values in [{"schema": True}, {"id": "com.other.CommandCodeGoat"},
                       {"developer": "com.other"}, {"name": "bad\nname"},
                       {"summary": ""}, {"script": "ignored"}]:
            with self.subTest(fields=values), self.assertRaises(check.Invalid):
                check.check_recipe(self.package, self.meta | values)
        for values in [{"schema": True}, {"id": "com.other.CommandCodeGoat"},
                       {"runtime_id": "../example"}, {"kind": "custom"}, {"target": "any"},
                       {"digest": "0" * 63}, {"digest": "A" * 64}, {"version": "1.0.01"},
                       {"version": "1.0.0-01"}, {"install": "private.sh"}]:
            with self.subTest(fields=values), self.assertRaises(check.Invalid):
                check.check_recipe(self.package | values, self.meta)
        check.check_recipe(self.package | {"version": "2.0.0-rc.1+git.abc"}, self.meta)

    def test_asset_paths_are_allowlisted(self):
        for name in ("../provider.toml", "a/../plugin.wasm", "/plugin.wasm", "C:\\file",
                     "a//file", ".env", "install.py", "bin/nuo-tool-commandcode-goat"):
            files = self.package["files"] | {name: "3" * 64}
            with self.subTest(path=name), self.assertRaises(check.Invalid):
                check.check_recipe(self.package | {"files": files}, self.meta)
        with self.assertRaises(check.Invalid):
            check.check_recipe(self.package | {"files": {"provider.toml": "invalid"}}, self.meta)

    def test_tool_agent_workflow_and_composite_shapes(self):
        for kind, paths in [
            ("tool", ["tool.toml", "bin/nuo-tool-commandcode-goat"]),
            ("role", ["agent.toml", "prompt.md"]),
            ("workflow", ["plugin.toml", "app.wasm", "example.toml"]),
            ("extension", ["plugin.toml", "agents/explore/agent.toml",
                           "workflows/review/plugin.toml", "workflows/review/app.wasm"]),
        ]:
            check.check_recipe(self.package | {"kind": kind, "files": dict.fromkeys(paths, "a" * 64)},
                               self.meta)
        for kind, paths in [
            ("tool", ["tool.toml"]), ("tool", ["tool.toml", "bin/nuo-tool-other"]),
            ("extension", ["plugin.toml", "workflows/../plugin.toml"]),
            ("extension", ["plugin.toml", "workflows/review/app.wasm"]),
        ]:
            with self.subTest(paths=paths), self.assertRaises(check.Invalid):
                check.check_recipe(self.package | {"kind": kind, "files": dict.fromkeys(paths, "b" * 64)},
                                   self.meta)

    def test_no_execution_or_asset_access(self):
        # The recipe may refer to executable assets. This check only reads declarations.
        (self.recipe / "plugin.wasm").symlink_to("missing")
        (self.recipe / "install.py").write_text("raise RuntimeError()", encoding="utf-8")
        self.assertEqual(check.check(self.recipe, self.index), self.meta["id"])

    def test_input_links_and_non_regular_files_are_rejected(self):
        link = self.root / "link"
        link.symlink_to(self.recipe, target_is_directory=True)
        with self.assertRaises((check.Invalid, OSError)):
            check.check(link)
        manifest = self.recipe / "package.toml"
        secret = manifest.rename(self.root / "unrelated")
        manifest.symlink_to(secret)
        with self.assertRaises((check.Invalid, OSError)):
            check.check(self.recipe)
        manifest.unlink()
        manifest.mkdir()
        with self.assertRaises(check.Invalid):
            check.check(self.recipe)

    def test_catalog_must_have_one_matching_entry(self):
        for fields in [{"schema": 1}, {"target": "other"}, {"entries": []},
                       {"entries": [self.entry, self.entry]}, {"entries": [{}]}]:
            with self.assertRaises(check.Invalid):
                check.check_catalog(self.package, self.meta, self.catalog | fields)

    def test_catalog_metadata_and_exact_file_set_are_bound(self):
        for field in ("id", "version", "kind", "name", "description", "digest"):
            with self.subTest(field=field), self.assertRaises(check.Invalid):
                check.check_catalog(self.package, self.meta,
                                    self.catalog | {"entries": [self.entry | {field: "changed"}]})
        for field, value in [("size", True), ("size", check.MAX_PACKAGE),
                             ("path", "../file"), ("sha256", "b" * 64), ("path", "plugin.wasm")]:
            wrong = deepcopy(self.catalog)
            wrong["entries"][0]["files"][0][field] = value
            with self.subTest(field=field), self.assertRaises(check.Invalid):
                check.check_catalog(self.package, self.meta, wrong)

    def test_duplicate_catalog_fields_and_oversized_files_are_rejected(self):
        self.index.write_text('{"schema":2,"schema":2}', encoding="utf-8")
        with self.assertRaisesRegex(check.Invalid, "Duplicate"):
            check.check(self.recipe, self.index)
        (self.recipe / "package.toml").write_bytes(b" " * (check.RECIPE_LIMIT + 1))
        with self.assertRaisesRegex(check.Invalid, "bounded"):
            check.check(self.recipe)


if __name__ == "__main__":
    unittest.main()
