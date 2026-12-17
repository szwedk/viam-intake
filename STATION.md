# Receiving station · 1.4.0

Use the local station when a supplier or your IT team has already authorized SSH access to each development computer. Choose a route before installing.

- **Direct G1 setup** — [Qualify the computer](#qualify-the-computer) and set up [Ethernet and SSH trust](G1.md#connect-by-cable). Use **Prepare G1 EDU** or **Prepare G1-D** under **Customer setup**. The [station script](HANDOFF.md#ethernet-shortcut) runs the same checks. Neither route needs a prior pairing.
- **Other qualified computers** — Pair in **Connected robots** using **More options → Check a computer → Pair only**. Then use [**Prepare for customer**](HANDOFF.md#prepare-for-customer) over direct Ethernet. Pairing installs nothing.
- **Staging only** — Import approvals, use the command-line queue below, choose **Send standard set** or **Send to robot**, or run [Robot-Setup.zip](HANDOFF.md#offline-hotspot-installer) on PC2. These routes skip the automatic hotspot test. The hub preserves existing installs.

The Ethernet workflow briefly uses PC2 Wi-Fi for the hotspot. PC2 starts a recovery timer, checks the local portal, stops the test agent and verifies Wi-Fi restoration. The station rechecks the unclaimed computer over Ethernet. After a pass, setup can start on the next boot. The station does not reboot the robot or request a Viam account.

## Import pre-approved inventory

1. [Set up the station](HANDOFF.md#set-up-a-station-once) and sign in locally. Use a controlled Mac or Linux computer with OpenSSH. The portable kit also requires Python 3.10+.
2. Get a trusted inventory export for [qualified computers](#qualify-the-computer). Choose **Import approved robots** and select one or more private JSON files. Each file can hold a single station job or an array of jobs. Import **1–100 robots, at most 512 KiB total**, across all files. Split larger batches. Serials, device IDs and SSH host keys must be unique across the batch and existing jobs.
3. Compare the preview with the receiving record. Check each serial, model, SSH account, host, local key, device ID, Wi-Fi adapter and public key fingerprint. Check the count on the **Queue** button and confirm only the computers you authorize for installation. A reachable computer can start immediately.
4. Keep the station awake and running. The worker checks pending jobs every 30 seconds. Connect each approved computer to the receiving network. Once **Staged**, choose **Save private card** and arrange [separate hotspot verification](HANDOFF.md#before-any-shipment).

The queue belongs to this station. Signing out leaves approved jobs active. To run after closing the dashboard, use the [optional macOS login worker](README.md#background-processing-on-macos). Use one persistent worker per queue.

### Example list

This example uses **SSH defaults** from the signed-in operator profile. Replace all sample details with verified inventory. The host key placeholder is intentionally invalid.

```json
[
  {
    "host": "pc2-123.example.invalid",
    "host_key": "ssh-ed25519 <verified-public-key-base64>",
    "profile": "h2-plus-pc2",
    "model": "H2 Plus",
    "serial": "H2A123",
    "interface": "wlan0",
    "device_id": "123456abcdef"
  }
]
```

- Use the seven fields shown, all strings. `host_key` is the verified **public key line**. The preview displays its SHA-256 fingerprint. Use a stable per-unit DNS name or reserved IPv4 address.
- You can add `user` and `identity` to a job. Omit either field to use its saved profile default. Without that default, supply the field. In the profile, enter only the key filename. In JSON, `identity` must be the **absolute path** to a private, operator-owned file directly inside that operator's `~/.ssh` directory. Use the full path with no tilde, variables, symlinks or subfolders.
- Keep private key contents, API tokens, passwords, remote support credentials and customer data out of inventory. Keep real manifests, records and cards off GitHub and shared drives.

## Qualify the computer

1. Match the physical robot serial to its approved development computer or separate companion. Confirm the board role from vendor records or a local console. Never use a motion controller. For the [H2 Plus](https://www.unitree.com/H2plus/), choose the i7 PC2, with the expected hostname `unitree-h2-pc2`. The i5 PC1 is reserved for platform functions. Treat a different hostname as a reason to verify the hardware.
2. Obtain the computer's **public** Ed25519 SSH host key from a trusted source, such as the attached local console's `/etc/ssh/ssh_host_ed25519_key.pub` or an authenticated factory manifest. Save the single public line to a local file. Verify its fingerprint against the source with `ssh-keygen -lf`. Do not accept an unverified network key or copy a robot's private key.
3. Use an existing authorized SSH account with a private identity on the station. Its key file must belong to the operator with mode 0600 or 0400. Unlock a passphrase-protected key in the local SSH agent first. Installation requires root or existing noninteractive sudo rights to execute the installer. **Do not grant unrestricted passwordless Python access for this tool.** With no approved admin path, use a supervised local installation. A Wi-Fi connection or DWService account alone cannot authorize an SSH installation.
4. Verify the selected Wi-Fi interface and compare `device_id` against trusted inventory. Use the first 12 lowercase hex digits of SHA-256 of the source below. This check supplements the SSH key. Clones need unique host keys and machine IDs.
   - **Orin NX PC2** uses the Jetson hardware serial with trailing NUL, CR and LF removed. Hold older machine-ID receipts for review. Never export the raw serial.
   - **Other computers** use the exact bytes of `/etc/machine-id`, including the final newline if present.

For the H2 Plus i7 PC2 use `h2-plus-pc2`. For a [verified Orin NX PC2](G1.md#pc2-requirements) use `unitree-dev` and the physical model `G1 EDU` or `G1-D`. The [G1-D pilot](VALIDATION.md#physical-g1-d-pilot) is on hold for native hotspot setup. Use `unitree-dev` or `agibot-dev` only for qualified, vendor-permitted development computers. Use `unitree-companion` or `agibot-companion` for a dedicated external Linux computer. [AgiBot X2 restrictions](https://x2-aimdk.agibot.com/en/latest/quick_start/prerequisites.html) and [A3 restrictions](https://open.agibot.com/docs/en/aimdk/a3/v3_3/dev_guide/04-second_develop_constraints_overview) make those models companion candidates.

## Command line alternative

Use the verified portable kit. The default online bundle needs outbound HTTPS on the robot. To stage disconnected from the internet, add `--bundle dist/RoboStore-Viam-offline.pyz` to `once` or `watch`. Run the commands below from the folder containing `station.py`. Replace the sample values with verified details.

```sh
python3 station.py init
python3 station.py probe --host pc2-123.example.invalid --user technician \
  --identity "$HOME/.ssh/receiving" --host-key "$HOME/verified/H2A123.pub"
```

The probe runs on the pinned host without sudo and removes the temporary archive on exit. Match the reported CPU, hostname, device ID, Wi-Fi interface and AP support with your record. Stop if Viam already exists or the role is uncertain.

### Approve one robot

```sh
python3 station.py approve --host pc2-123.example.invalid --user technician \
  --identity "$HOME/.ssh/receiving" --host-key "$HOME/verified/H2A123.pub" \
  --profile h2-plus-pc2 --model 'H2 Plus' --serial H2A123 \
  --interface wlan0 --device-id 123456abcdef
python3 station.py once
```

### Run the queue

```sh
python3 station.py watch --interval 30
```

Keep the watcher running on the receiving workstation. Stop with Ctrl-C between jobs. All station commands accept `--root /absolute/private/directory`.

## Check the queue

Station files live in `~/.robostore-viam`. A changed SSH host key stops installation.

- `inbox/SERIAL.json` is the authority to install. Only approved operators or a trusted inventory integration should have write access. Unreachable hosts stay pending. The worker retries them.
- `done/SERIAL.json` records the original approval after a verified staging result. Completed serials cannot be approved again.
- `done/SERIAL.customer` ties a successful Ethernet test to the approval and private card. **Activity → Tested** records that check. Use the connected robot card for current status. **Review** means the record or matching card needs inspection. Keep both private.
- `cards/SERIAL.html` contains the secret hotspot QR and password. The station saves it at mode 0600. Print privately and remove the station copy under your retention policy after handoff. Removing the matching card prevents further local verification and changes **Tested** to **Review**. Never sync cards to the cloud.
- `held/` contains rejected jobs and a redacted reason file. Follow [recovery steps](HANDOFF.md#held-or-interrupted) before reapproval. An unchanged, staged installation can re-export the same card. Never delete a customer claim to retry. A single pass exits 0 on success or an empty inbox, 1 for new holds, or 2 for offline jobs only.

**Stage-only hotspot installs** leave the current connection alone. If Wi-Fi is connected, the installer records a hash of the active NetworkManager profile UUID. On later unclaimed boots with that profile active, the guard keeps the agent dormant. A disconnected radio has no such protection.

**Prepare for customer** uses the on-device test result as its startup condition. After a pass, even a boot on factory Wi-Fi can start provisioning. Interactive tests never run in the queue worker. Follow the [pilot and shipment checks](HANDOFF.md#before-any-shipment) away from the factory network.

## Inventory system integration

A trusted integration can run `station.py approve` or publish one complete job per `inbox/SERIAL.json`. The raw inbox requires **all nine fields** including `user` and `identity`. Write a private mode-0600 file with a non-JSON suffix, then publish atomically under the exact serial without overwriting existing jobs. Treat inbox write access as permission to install.

Each SSH invocation uses a temporary one-key known-hosts file, ignores SSH configuration files, disables password fallback and forwarding, and checks the transferred bundle's SHA-256 before execution. Verify the station build independently of this transfer check.
