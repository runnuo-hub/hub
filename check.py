#!/usr/bin/env python3
"""Check one declarative Nuo Hub recipe, optionally against a local release catalog."""

import argparse
import json
import os
from pathlib import Path
import re
import stat
import struct
import sys
import tomllib
import zlib

RECIPE_LIMIT = 64 * 1024
ICON_LIMIT = 64 * 1024
CATALOG_LIMIT = 512 * 1024
MAX_PACKAGE = 64 * 1024 * 1024
SLUG = r"[a-z0-9]+(?:-[a-z0-9]+)*"
SEMVER_NUMBER = r"(?:0|[1-9][0-9]*)"
PRE = rf"(?:{SEMVER_NUMBER}|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
SEMVER = (rf"{SEMVER_NUMBER}\.{SEMVER_NUMBER}\.{SEMVER_NUMBER}"
          rf"(?:-{PRE}(?:\.{PRE})*)?(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?")
MANIFESTS = {"provider": "provider.toml", "tool": "tool.toml", "role": "agent.toml",
             "workflow": "plugin.toml", "extension": "plugin.toml", "agent": "agent.toml",
             "skill": "SKILL.md", "bundle": "bundle.toml"}


class Invalid(ValueError):
    """A validation error with a safe message for local and CI logs."""


def require(ok, message):
    if not ok:
        raise Invalid(message)


def read_local(path, limit, *, binary=False):
    # Open from a pinned directory descriptor. A submitted link must never
    # redirect a read into the reviewer's home, device tree or other checkouts.
    path = Path(path).absolute()
    flags = os.O_RDONLY | os.O_NOFOLLOW
    parent = os.open(path.anchor, flags | os.O_DIRECTORY)
    try:
        for part in path.parts[1:-1]:
            child = os.open(part, flags | os.O_DIRECTORY, dir_fd=parent)
            os.close(parent)
            parent = child
        info = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
        require(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= limit,
                "Expected a bounded regular input file")
        fd = os.open(path.name, flags | os.O_NONBLOCK, dir_fd=parent)
        with os.fdopen(fd, "rb") as file:
            require(os.path.samestat(info, os.fstat(fd)), "Input changed during inspection")
            data = file.read(limit + 1)
        require(len(data) == info.st_size, "Input size changed during inspection")
        return data if binary else data.decode("utf-8")
    finally:
        os.close(parent)


# Keep this standalone check in sync with validate_png in registry/artwork.py.
def validate_png(data):
    """Accept a static RGBA tile, with no profiles, text, animation or extra data."""
    require(len(data) <= ICON_LIMIT and data.startswith(b"\x89PNG\r\n\x1a\n"), "Invalid icon PNG")
    offset, compressed = 8, bytearray()
    while True:
        require(offset + 12 <= len(data), "Incomplete icon PNG")
        size, kind = struct.unpack_from(">I4s", data, offset)
        end = offset + 8 + size
        require(end + 4 <= len(data) and zlib.crc32(data[offset + 4:end]) ==
                int.from_bytes(data[end:end + 4]), "Invalid icon checksum")
        value = data[offset + 8:end]
        if offset == 8:
            require(kind == b"IHDR" and value == struct.pack(">IIBBBBB", 128, 128, 8, 6, 0, 0, 0),
                    "Expected a non-interlaced 128 × 128 RGBA icon")
        elif kind == b"IDAT":
            compressed.extend(value)
        else:
            require(kind == b"IEND" and not size and end + 4 == len(data),
                    "Unexpected icon chunk or trailing data")
            break
        offset = end + 4
    decoder = zlib.decompressobj()
    stride = 1 + 128 * 4
    try:
        pixels = decoder.decompress(compressed, 128 * stride + 1)
    except zlib.error as error:
        raise Invalid("Invalid icon compression") from error
    require(decoder.eof and not decoder.unused_data and len(pixels) == 128 * stride
            and all(f <= 4 for f in pixels[::stride]), "Invalid icon pixels")


def text(value, limit):
    return (isinstance(value, str) and 0 < len(value.encode("utf-8")) <= limit
            and value.strip() == value and value.isprintable())


def digest(value):
    return isinstance(value, str) and re.fullmatch("[a-f0-9]{64}", value)


def valid_asset(path, kind, runtime):
    # Manifest paths are labels only. Never resolve or open a listed asset.
    if path == MANIFESTS[kind]:
        return True
    if path == "icon.png" and kind != "extension":
        return True
    if kind == "provider":
        return path == "plugin.wasm"
    if kind == "skill":
        return (len(path) <= 256 and not any(p.endswith(".") for p in path.split("/"))
                and path.split("/")[-1].lower() != "skill.md"
                and re.fullmatch(r"(?:assets|references|scripts)/(?:[A-Za-z0-9_-][A-Za-z0-9_.-]*/)*[A-Za-z0-9_-][A-Za-z0-9_.-]*", path))
    if kind == "bundle":
        return False
    if kind in {"agent", "role"}:
        return path == "prompt.md"
    if kind == "tool":
        return path == f"bin/nuo-tool-{runtime}"
    if kind == "workflow":
        return path in {"example.toml", "app.wasm"}
    parts = path.split("/")
    if len(parts) != 3 or len(parts[1]) > 64 or not re.fullmatch(SLUG, parts[1]):
        return False
    group, _, asset = parts
    return ((group == "agents" and asset == "agent.toml") or
            (group == "workflows" and asset in {"plugin.toml", "example.toml", "app.wasm"}))


def check_recipe(package, meta):
    require(set(package) == {"schema", "id", "runtime_id", "kind", "version", "target",
                             "digest", "files"}, "Unexpected or missing package.toml field")
    require(meta.get("icon", "icon.png") == "icon.png", "Expected the local icon.png asset")
    require(set(meta) - {"icon"} == {"schema", "id", "name", "summary", "developer"},
            "Unexpected or missing metainfo.toml field")
    for record in (package, meta):
        require(type(record["schema"]) is int and record["schema"] == 1, "Expected schema 1")
    developer = meta["developer"]
    require(text(developer, 253) and len(developer.split(".")) >= 2
            and all(len(label) <= 63 and re.fullmatch(SLUG, label)
                    for label in developer.split(".")), "Invalid developer namespace")
    public_id = package["id"]
    require(text(public_id, 255) and public_id == meta["id"]
            and re.fullmatch(re.escape(developer) + r"\.[A-Za-z][A-Za-z0-9]*", public_id),
            "Public IDs and developer namespace must agree")
    require(text(meta["name"], 96) and text(meta["summary"], 1024), "Invalid display metadata")
    runtime, kind = package["runtime_id"], package["kind"]
    require(text(runtime, 64) and re.fullmatch(SLUG, runtime), "Invalid runtime ID")
    require(text(kind, 32) and kind in MANIFESTS, "Unsupported package kind")
    version = package["version"]
    require(text(version, 64) and re.fullmatch(SEMVER, version), "Expected a SemVer version")
    require(package["target"] == "linux-x86_64" or
            package["target"] == "any" and kind in {"agent", "skill", "bundle"},
            "Unsupported target")
    require(digest(package["digest"]), "Invalid package digest")
    files = package["files"]
    require(isinstance(files, dict) and MANIFESTS[kind] in files, "Missing package manifest")
    require(len(files) <= 256, "Too many package assets")
    require(len({path.lower() for path in files}) == len(files), "Case-insensitive path collision")
    for path, pin in files.items():
        require(valid_asset(path, kind, runtime), "Invalid package asset path")
        require(digest(pin), "Invalid asset hash")
    if kind == "tool":
        require(f"bin/nuo-tool-{runtime}" in files, "Missing native executable")
    if kind == "extension":
        for path in files:
            if path.startswith("workflows/"):
                require(path.rsplit("/", 1)[0] + "/plugin.toml" in files,
                        "Missing workflow member manifest")
        require(any(p.startswith("workflows/") for p in files), "Missing workflow member")


def unique_object(pairs):
    obj = {}
    for key, value in pairs:
        require(key not in obj, "Duplicate catalog field")
        obj[key] = value
    return obj


def check_catalog(package, meta, catalog):
    require(isinstance(catalog, dict) and type(catalog.get("schema")) is int
            and catalog["schema"] in (2, 3), "Expected a schema 2 or 3 catalog")
    require(catalog.get("target") == "linux-x86_64", "Catalog target mismatch")
    entries = catalog.get("entries")
    require(isinstance(entries, list) and 1 <= len(entries) <= 256
            and all(isinstance(e, dict) for e in entries), "Invalid catalog entries")
    matches = [e for e in entries if e.get("id") == package["runtime_id"]]
    require(len(matches) == 1, "Expected exactly one matching runtime ID")
    entry = matches[0]
    if catalog["schema"] == 3:
        require(entry.get("target") == package["target"], "Package target mismatch")
        kind = package["kind"]
        require(kind not in {"extension", "role"}, "Use native schema 3 kinds")
        groups = {"agent", "skill", "workflow", "provider", "tool"}
        if kind == "bundle":
            members = entry.get("provides")
            require(isinstance(members, dict) and members and set(members) <= {k + "s" for k in groups},
                    "Invalid bundle member kinds")
            seen = set()
            for group, names in members.items():
                require(isinstance(names, list) and names, "Empty bundle group")
                for name in names:
                    require(text(name, 64) and name not in seen and
                            sum(e.get("id") == name and e.get("kind") == group[:-1] for e in entries) == 1,
                            "Missing, duplicate or mistyped member")
                    seen.add(name)
            require(len(seen) <= 64, "Too many bundle members")
        else:
            require(entry.get("provides") == {kind + "s": [entry["id"]]}, "Incorrect provides")
    else:
        require(package["target"] == catalog["target"] and package["kind"] not in {"bundle", "skill", "agent"},
                "Unsupported schema 2 package")
    for key in ("kind", "version", "digest"):
        require(entry.get(key) == package[key], f"Catalog {key} mismatch")
    require(entry.get("name") == meta["name"] and entry.get("description") == meta["summary"],
            "Catalog display metadata mismatch")
    files = entry.get("files")
    require(isinstance(files, list) and len(files) == len(package["files"]),
            "Catalog file count mismatch")
    found = {}
    total = 0
    for obj in files:
        require(isinstance(obj, dict) and set(obj) == {"path", "size", "sha256"},
                "Malformed catalog file")
        path = obj["path"]
        require(isinstance(path, str) and path not in found, "Duplicate or invalid catalog path")
        require(type(obj["size"]) is int and 0 < obj["size"] <= MAX_PACKAGE,
                "Invalid catalog file size")
        total += obj["size"]
        found[path] = obj["sha256"]
    require(total <= MAX_PACKAGE and found == package["files"], "Catalog assets mismatch")


def check(directory, catalog=None):
    package = tomllib.loads(read_local(directory / "package.toml", RECIPE_LIMIT))
    meta = tomllib.loads(read_local(directory / "metainfo.toml", RECIPE_LIMIT))
    if catalog is None:
        require(package.get("kind") not in ("role", "extension"),
                "Use native packages and reference bundles for new submissions")
    check_recipe(package, meta)
    if "icon" in meta:
        validate_png(read_local(directory / "icon.png", ICON_LIMIT, binary=True))
    if catalog is not None:
        index = json.loads(read_local(catalog, CATALOG_LIMIT), object_pairs_hook=unique_object)
        check_catalog(package, meta, index)
    return package["id"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, metavar="DIR")
    parser.add_argument("--catalog", type=Path, metavar="PATH", help="Local schema 2 or 3 catalog")
    args = parser.parse_args()
    try:
        public_id = check(args.directory, args.catalog)
    except Invalid as error:
        sys.exit(f"Recipe rejected. {error}")
    except (OSError, ValueError, RecursionError, OverflowError):
        sys.exit("Recipe rejected. Check file types, permissions, UTF-8 and input syntax.")
    result = "matches local catalog" if args.catalog else "declarations valid"
    print(f"{public_id} · {result}")


if __name__ == "__main__":
    main()
