## Distribution

- Public ID, developer namespace and responsible maintainer
- Runtime ID, kind, version and target
- What does the package do for users?

## Source and build

- Source repository and immutable revision, or a reference to the private review arrangement
- Build instructions, dependency pins and required toolchains
- Package digest and evidence that the file hashes match the reviewed release
- Test results and any untested behavior

## Authorization and distribution rights

- Relationship to the upstream project and authority to publish this distribution
- License and redistribution rights for the code, binaries, bundled assets and branding
- For a listing icon, include the source link or original design, owner and redistribution terms
- Required third-party notices and how they will be delivered

## Access and risk

- List requested files, directories, write access, command execution, native code and sandbox boundaries.
- List network destinations, account access, credentials required at runtime and data sent off-device.
- Identify dependencies, delegated tools, background activity and workflow triggers.
- Describe foreseeable misuse, mitigations, revocation and recovery.

## Submission checks

- [ ] I submitted one new distribution under `submissions/<public-id>/` with only `package.toml` and `metainfo.toml`.
- [ ] I ran the trusted checker and included its result.
- [ ] The proposal contains no secrets, private credentials, executable payloads or installation scripts.
- [ ] I have identified all requested permissions and any access outside the workspace.
