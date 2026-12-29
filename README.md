# Nuo Hub submissions

Use this repository to propose a new Nuo distribution and request its first review. A distribution recipe consists of two small TOML files describing a release. Each accepted distribution gets its own recipe repository. The registry pins a reviewed commit from that repository in `distributions.toml`.

The `io.github.runnuo` namespace is reserved for Runnuo distributions. Verify ownership independently of the name. All distributions require source, rights and package checks.

## Official first submissions

With the owner's authorization, maintainers may accept a verified first-party package directly into its own public recipe repository without an intake pull request. This includes new packages split from a shared source repository.

1. Confirm the source repository belongs to Runnuo. Pin the exact commit and package subdirectory, check both IDs for collisions and review redistribution rights, notices, dependencies and requested access.
2. Build from the pinned source. Inspect the complete artifact inventory and compare each recipe with the candidate catalog using [the checker](#check-a-submission). Verify every path, file hash and package digest.
3. Commit the approved `package.toml`, `metainfo.toml` and optional listing `icon.png` at the root of `runnuo-hub/<public-id>` on `main`. Record the recipe commit and file hashes in the registry. Acceptance grants no runtime access and does not sign or publish a catalog.

## Submit a distribution

External publishers use the pull request process below for every first submission.

1. Choose a stable public ID in your publishing namespace. Check the existing registry for collisions with the public ID and the package's runtime ID.
2. In your fork, create `submissions/<public-id>/package.toml` and `submissions/<public-id>/metainfo.toml`. Propose one distribution per pull request. Include only those two files and an optional [listing icon](#listing-icon). Keep source, executables, build products, account details and signing material out of this repository.
3. Run the local checker below. Open a pull request and complete the [review template](.github/PULL_REQUEST_TEMPLATE.md). Give maintainers the exact source revision and enough information to review the build, permissions and redistribution rights. Arrange private access separately for restricted source.
4. Address review comments in the same pull request. After acceptance, maintainers create the standalone recipe repository, take the reviewed files there and close the intake request. Further releases go through the distribution's own repository.

## Example recipe

The public ID `io.github.runnuo.CommandCodeGoat` identifies the distribution. Its existing Nuo package ID `commandcode-goat` stays unchanged for installation, dependencies and runtime approvals. The developer field `io.github.runnuo` is a publishing namespace. The official namespace follows the Runnuo GitHub organization. Independent maintainers use a namespace they control. The publisher recorded in catalog revision 2 remains `Runnuo`.

### package.toml

```toml
schema = 1
id = "io.github.runnuo.CommandCodeGoat"
runtime_id = "commandcode-goat"
kind = "provider"
version = "0.0.1"
target = "linux-x86_64"
digest = "752f1f9bdb20083a941ada6e7db8593ab6e05fe33dea7ec9810496c978bd31c8"

[files]
"provider.toml" = "764425ce4207d8f3734d6fc475090f5f98624668a1a7d11030d69bc290bf2901"
"plugin.wasm" = "7035f2ba8c2a2a967ce0b99f25f7cbb91651e8767df25be51280adefe9fb3668"
```

### metainfo.toml

```toml
schema = 1
id = "io.github.runnuo.CommandCodeGoat"
name = "Command Code GOAT"
summary = "Command Code Provider API (api.commandcode.ai/provider/v1) with credit usage hook"
developer = "io.github.runnuo"
icon = "icon.png"
```

Use the verified digest from the builder. For host packages it comes from `nuo-server plugin check`. Each file has its own lowercase SHA-256 hash. Copy the package's declared name, version and description exactly. Target `linux-x86_64` is the current release platform. Agents, Skills and bundles can declare `any` for portable files. Each dependency still needs a compatible target.

| Kind | Manifest | Other supported assets |
| --- | --- | --- |
| `provider` | `provider.toml` | `plugin.wasm`, `icon.png` |
| `tool` | `tool.toml` | Required `bin/nuo-tool-<runtime_id>`, optional `icon.png` |
| `agent` | `agent.toml` | `prompt.md`, `icon.png` |
| `workflow` | `plugin.toml` | `app.wasm`, `example.toml`, `icon.png` |
| `skill` | `SKILL.md` | Optional `references/`, `assets/`, `scripts/` and `icon.png` |
| `bundle` | `bundle.toml` | Optional `icon.png` |

Use the native package format for new submissions. Retain the Skill's directory layout and provide YAML front matter with a name, description and quoted metadata.version. A bundle uses schema_version 1, id, name, description, version and a members table. Each member group (providers, tools, agents, skills or workflows) lists runtime IDs. Bundles contain references only and can group any native kinds. Submit each member independently. Tool operations belong to the tool's native manifest. Dependencies and member lists are derived during verification.

The [catalog decision](https://github.com/runnuo-hub/registry/blob/main/docs/adr/0001-native-packages-and-bundles.md) specifies the content digests used for Skills and bundles.

### Listing icon

Maintain the listing icon alongside `metainfo.toml` in the distribution repository. Omit the `icon` field if there is no image. The schema 3 icon pack uses native artwork first, then listing artwork. Desktop and the website show a generic symbol when neither is available.

- Set `icon = "icon.png"` and provide that regular file in the same directory. Use a static, non-interlaced 128 × 128 RGBA PNG with 8 bits per channel, at most 64 KiB. Only IHDR, IDAT and IEND chunks are supported.
- Check the image at small sizes on light and dark surfaces. Record its source, owner and redistribution terms during review. After acceptance, keep attribution in `ICON.md` or an original editable drawing in `icon.svg` in the standalone distribution repository.
- The registry pins the PNG separately from the runtime files in `package.toml`. Adding an icon to the listing does not add it to the installed package. Only the static PNG enters the signed image pack. Remote URLs and SVG instructions never enter the pack.

## Check a submission

Run Python 3.11 or newer on Linux from a trusted checkout of this repository. For a first submission, point the checker at the proposed directory.

```sh
python3 -IB check.py submissions/io.github.runnuo.CommandCodeGoat
python3 -IB -m unittest discover -s tests -v
```

For a distribution already in a release, compare its recipe with a separately verified local schema 2 or 3 catalog. This example uses sibling checkouts.

```sh
python3 -IB check.py ../io.github.runnuo.CommandCodeGoat \
  --catalog ../registry/target/pages/stable/linux-x86_64/catalog.json
```

The checker reads the two declarations, the declared listing icon and the optional local JSON catalog. It never fetches URLs, opens listed package assets, imports code from a submission or starts a build. It checks matching public IDs, namespaces, field formats, allowed asset paths and hashes. Catalog comparison looks up the unique entry by runtime ID and compares its target, name, description, version, kind, package digest and complete file hash list.

## Maintainer review

A successful check establishes consistency between declarations. Reviewers must separately verify the release signature, source provenance, publisher claims, licensing, actual artifact contents and permission requests. Run only the trusted checker against submitted files. Review source before using a separate build environment without signing credentials.

Record the approval and recipe commit in the registry after the package passes review. A recipe change alone does not publish an update. Replacing shipped bytes requires a new package version, reviewed hashes and a new registry release. Installation and runtime access remain decisions for the local owner.
