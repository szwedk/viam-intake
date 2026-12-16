# Optional local tools

A trusted operator can offer reviewed, single-file Linux programs on this station. An absent or empty catalog adds no buttons. Catalog entries stay on the operator’s computer. Never include credentials, private binaries or real customer information in the repository.

## Prepare one tool

1. Obtain an approved, redistributable 64-bit Linux executable for the target CPU. Confirm its provenance and compare its SHA-256 with an independently trusted publisher digest. On macOS use `shasum -a 256 viewer` or on Linux use `sha256sum viewer`. Computing a hash alone does not establish trust.
2. Create `~/.robostore-viam/catalog/` under your station directory. Both directories must belong to the operator and have mode `0700`. For a custom station root, use its `catalog/` folder. Keep it off shared and synced storage.
3. Put the executable there as `viewer` with mode `0700` or `0500`. Add a plain UTF-8 file `viewer.json` with mode `0600` or `0400`. Use new, operator-owned files. Do not overwrite files or use symbolic or hard links.
4. Replace the placeholder below with the approved 64 lowercase hex digits. Match the CPU and name exactly. Refresh the dashboard.

```json
{
  "name": "viewer",
  "arch": "aarch64",
  "sha256": "<approved-sha256>"
}
```

Only these three fields are accepted. Names begin with a lowercase ASCII letter and use up to 40 lowercase letters, digits, underscores or hyphens. Use distinct names for each architecture or version. Supported targets are `aarch64` and `x86_64`. The station checks the little-endian ELF header, architecture and digest. Each program is limited to 16 MiB, each manifest to 2 KiB and the folder to 32 entries including hidden files. Missing, invalid or incompatible pairs are omitted. An oversized folder hides the catalog.

## Install and verify

Use a verified, unclaimed computer with an authorized non-root SSH account. Confirm the target identity and choose **Install viewer**. The station rechecks the files before sending the verified bytes through its approved SSH connection. A changed manifest or replacement binary requires a refresh. The destination is `~/.local/share/robostore-tools/viewer` in the remote SSH user’s home. An identical existing installation may report **already installed**. A different file must be reviewed privately or a distinct versioned name used.

Installation only places a file. It never launches the program, elevates privileges, installs dependencies, changes services or accepts URLs or shell commands. The checks cannot establish that a program is safe, compatible with the target’s libraries or functional. Removing a manifest withdraws the button. Any installed copy remains on the target.
