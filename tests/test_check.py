"""Offline checks for the first-submission review tool."""

from copy import deepcopy
import json
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile
import tomllib
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import check


def chunk(kind, value=b""):
    return struct.pack(">I", len(value)) + kind + value + struct.pack(">I", zlib.crc32(kind + value))


def png(*, width=128, height=128, depth=8, color=6, interlace=0, extra=b"", level=6):
    header = struct.pack(">IIBBBBB", width, height, depth, color, 0, 0, interlace)
    pixels = (b"\x00" + b"\x37\x68\xba\xff" * width) * height
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + extra
            + chunk(b"IDAT", zlib.compress(pixels, level)) + chunk(b"IEND"))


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
        self.icon = self.recipe / "icon.png"
        if "icon" in self.meta:
            self.icon.write_bytes(png())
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

    def declare_icon(self):
        if "icon" not in self.meta:
            with (self.recipe / "metainfo.toml").open("a", encoding="utf-8") as f:
                f.write('\nicon = "icon.png"\n')
        self.icon.write_bytes(png())

    def test_optional_listing_art_is_separate_from_catalog_package_files(self):
        self.declare_icon()
        self.assertEqual(check.check(self.recipe, self.index), self.package["id"])
        self.entry["files"].append(dict(path="icon.png", sha256="0" * 64, size=self.icon.stat().st_size))
        self.index.write_text(json.dumps(self.catalog), encoding="utf-8")
        with self.assertRaisesRegex(check.Invalid, "file count"):
            check.check(self.recipe, self.index)

        meta = self.recipe / "metainfo.toml"
        meta.write_text(re.sub(r'(?m)^icon\s*=.*$', '', meta.read_text()), encoding="utf-8")
        self.icon.unlink()
        self.assertEqual(check.check(self.recipe), self.package["id"])

    def test_only_declared_local_regular_tiles_are_accepted(self):
        for name in ("../icon.png", "assets/icon.png", "icon.svg", "https://example.org/icon.png", True):
            with self.subTest(name=name), self.assertRaises(check.Invalid):
                check.check_recipe(self.package, self.meta | {"icon": name})
        self.declare_icon()
        other = self.icon.rename(self.root / "other.png")
        with self.assertRaises((check.Invalid, OSError)):
            check.check(self.recipe)
        self.icon.symlink_to(other)
        with self.assertRaises((check.Invalid, OSError)):
            check.check(self.recipe)
        self.icon.unlink()
        self.icon.mkdir()
        with self.assertRaises((check.Invalid, OSError)):
            check.check(self.recipe)

    def test_rejects_wrong_dimensions_format_and_oversized_icons(self):
        self.declare_icon()
        for values in (dict(width=127), dict(height=129), dict(depth=16),
                       dict(color=2), dict(interlace=1), dict(level=0)):
            self.icon.write_bytes(png(**values))
            with self.subTest(values=values), self.assertRaises(check.Invalid):
                check.check(self.recipe, self.index)

    def test_rejects_metadata_animation_and_malformed_png_in_submission(self):
        self.declare_icon()
        valid = png()
        bad_crc = bytearray(valid)
        bad_crc[29] ^= 1
        cases = {
            "checksum": bad_crc,
            "trailing": valid + b"extra",
            "missing data": valid[:33] + valid[-12:],
            "invalid compression": valid[:33] + chunk(b"IDAT", b"broken") + valid[-12:],
            "oversized output": valid[:33] + chunk(b"IDAT", zlib.compress(bytes(128 * 513 + 1))) + valid[-12:],
            "metadata": png(extra=chunk(b"tEXt", b"author\0test")),
            "animation": png(extra=chunk(b"acTL", struct.pack(">II", 2, 0))),
        }
        for name, data in cases.items():
            self.icon.write_bytes(data)
            with self.subTest(name=name), self.assertRaises(check.Invalid):
                check.check(self.recipe, self.index)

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

    def test_skill_directory_and_declarative_bundle(self):
        skill = self.package | dict(kind="skill", target="any", files={
            "SKILL.md": "1" * 64, "references/guide.md": "2" * 64, "scripts/check.py": "3" * 64})
        check.check_recipe(skill, self.meta)
        for path in ("install.sh", "scripts/../x", "assets/a/SKILL.md", "scripts/.hidden",
                     "references/guide.MD", "assets/trailing."):
            with self.subTest(path=path), self.assertRaises(check.Invalid):
                check.check_recipe(skill | {"files": skill["files"] | {path: "a" * 64}}, self.meta)
        bundle = self.package | dict(kind="bundle", target="any", files={"bundle.toml": "2" * 64})
        check.check_recipe(bundle, self.meta)
        with self.assertRaises(check.Invalid):
            check.check_recipe(bundle | {"files": bundle["files"] | {"plugin.wasm": "0" * 64}}, self.meta)
        entry = self.entry | dict(kind="bundle", target="any", provides={"skills": ["docs"]},
            files=[dict(path="bundle.toml", sha256="2" * 64, size=91)])
        check.check_catalog(bundle, self.meta, self.catalog | dict(schema=3,
                            entries=[entry, dict(id="docs", kind="skill")]))
        with self.assertRaises(check.Invalid):
            check.check_catalog(bundle, self.meta, self.catalog | dict(schema=3,
                                entries=[entry, dict(id="docs", kind="tool")]))

    def test_no_execution_or_asset_access(self):
        # Package assets stay unopened, even when optional listing artwork is present.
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
