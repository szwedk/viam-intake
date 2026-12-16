# Receiving station

Use a controlled Mac or Linux workstation with Python 3.10+ and OpenSSH. The watcher processes only individually approved computers. An authenticated inventory export can create jobs before arrival. When a listed computer becomes reachable, the station stages Viam and writes its private setup card. The station contacts only approved hosts. The app checks every 30 seconds while running. The optional macOS login agent can keep processing approved arrivals after the dashboard closes. For unattended intake choose one persistent worker.

## Qualify the computer

1. Match the physical robot serial to its approved development computer or separate companion. Confirm the board role from vendor records or a local console. Never use a motion controller. For the [H2 Plus](https://www.unitree.com/H2plus/), choose the i7 PC2, with the expected hostname `unitree-h2-pc2`. The i5 PC1 is reserved for platform functions. Treat a different hostname as a reason to verify the hardware.
2. Obtain the computer's **public** Ed25519 SSH host key from a trusted source, such as the attached local console's `/etc/ssh/ssh_host_ed25519_key.pub` or an authenticated factory manifest. Save the single public line to a local file. Verify its fingerprint against the source with `ssh-keygen -lf`. Do not accept an unverified network key or copy a robot's private key.
3. Use an existing authorized SSH account with a private identity on the station. Its key file must belong to the operator with mode 0600 or 0400. Unlock a passphrase-protected key in the local SSH agent first. Installation requires root or existing noninteractive sudo rights to execute the installer. **Do not grant unrestricted passwordless Python access for this tool.** With no approved admin path, use a supervised local installation. A Wi-Fi connection or DWService account alone cannot authorize an SSH installation.

Use only trusted builds. The default online bundle needs outbound HTTPS on the robot. To stage disconnected from the internet, add `--bundle dist/RoboStore-Viam-offline.pyz` to `once` or `watch`. Run the commands below from this project directory. Replace the sample values with verified details.

```sh
python3 station.py init
python3 station.py probe --host pc2-123.example.invalid --user technician \
  --identity "$HOME/.ssh/receiving" --host-key "$HOME/verified/H2A123.pub"
```

The probe uses the exact pinned host, runs without sudo, and temporarily unpacks no files other than the single executable archive, which it removes on exit. Check the reported CPU, hostname, Wi-Fi interface and AP support. Stop if Viam already exists or the role is uncertain. Match the reported device ID against the first 12 lowercase hex characters of `sha256sum /etc/machine-id` on the authorized computer, **including** the file's newline. This hash is an extra consistency check. It cannot replace the SSH host key. Cloned images must have distinct machine IDs and host keys.

## Approve one robot

```sh
python3 station.py approve --host pc2-123.example.invalid --user technician \
  --identity "$HOME/.ssh/receiving" --host-key "$HOME/verified/H2A123.pub" \
  --profile h2-plus-pc2 --model 'H2 Plus' --serial H2A123 \
  --interface wlan0 --device-id 123456abcdef
python3 station.py once
```

Use `unitree-dev` or `agibot-dev` only for qualified, vendor-permitted development computers. Use `unitree-companion` or `agibot-companion` for a dedicated external Linux computer. [AgiBot X2 restrictions](https://x2-aimdk.agibot.com/en/latest/quick_start/prerequisites.html) and [A3 restrictions](https://open.agibot.com/docs/en/aimdk/a3/v3_3/dev_guide/04-second_develop_constraints_overview) make those models companion candidates.

## Run the queue

```sh
python3 station.py watch --interval 30
```

For a foreground installation, keep this process running on the receiving workstation. Stop with Ctrl-C between jobs. Use a stable DHCP reservation or per-unit DNS name. A reused address with a different key fails closed. All commands accept `--root /absolute/private/directory`. The default is `~/.robostore-viam`. One station may process this queue at a time.

- `inbox/SERIAL.json` is the authority to install. Only approved operators or a trusted inventory integration should have write access. Unreachable hosts stay pending. The station retries them on subsequent passes.
- `done/SERIAL.json` records the original approval after a verified staging result. The watcher does not process this directory. A repeat approval with the same completed serial is refused.
- `cards/SERIAL.html` contains the secret hotspot QR and password. The station writes these files at 0600 without printing their contents. Print the matching card privately, pack it with the robot and remove the station copy under your retention policy. Keep this directory out of Git, shared drives and cloud sync.
- `held/` contains rejected jobs and a redacted reason file. Verify any changed key independently, inspect the device after any interrupted installation, and correct the issue before reapproval. An unchanged, staged installation can re-export the same card. Never delete a customer claim to retry. A single pass exits 0 on success or an empty inbox, 1 for new holds, or 2 for offline jobs only.

When the selected radio is connected, the installer records a hash of the active NetworkManager profile UUID. Staging leaves the current connection alone. On later unclaimed boots with that profile active, the guard keeps the agent dormant. A disconnected radio has no such protection. Test the first customer boot away from the factory network before approving a model for shipment. Confirm the correct hotspot, setup page and customer claim on a designated test unit. Remove temporary factory access and saved warehouse credentials before shipment, using the vendor-approved handoff process.

## Import pre-approved inventory

For a zero-touch arrival, use the same approval command from your inventory process, or atomically publish one mode-0600 JSON file per computer in `inbox/`. Write a temporary file with a non-JSON extension, then rename it to the exact serial plus `.json`. This sample deliberately uses placeholders and cannot enroll a live robot.

```json
{
  "host": "pc2-123.example.invalid",
  "user": "technician",
  "identity": "/absolute/path/to/receiving-key",
  "host_key": "ssh-ed25519 <verified-public-key-base64>",
  "profile": "h2-plus-pc2",
  "model": "H2 Plus",
  "serial": "H2A123",
  "interface": "wlan0",
  "device_id": "123456abcdef"
}
```

The inbox stores a key path and public pin only. Keep private keys, API tokens, DWService passwords and customer account data out of jobs. Each invocation uses a temporary one-key known-hosts file, ignores SSH configuration files, disables password fallback and forwarding, and verifies the transferred bundle's SHA-256 before execution. The digest guards against transfer errors. Verify the station build's provenance independently.
