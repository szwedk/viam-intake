# RoboStore Intake

Stage Viam Agent and a password-protected setup hotspot on an authorized Unitree or AgiBot development computer or a separate Linux companion. Each unit gets a private QR card. The buyer creates their own Viam account and machine. The kit includes no cloud account, remote support agent, robot driver or motion commands.

[Operator handoff](HANDOFF.md) · [New G1 EDU](G1.md) · [Batch receiving](STATION.md) · [MCP](MCP.md) · [Pilot results](VALIDATION.md)

## Download

| What you need | Latest release |
|---|---|
| Mac with Apple silicon | [Download the arm64 DMG](https://github.com/szwedk/viam-intake/releases/latest/download/RoboStore-Intake-macOS-arm64.dmg) |
| Intel Mac | [Download the x86_64 DMG](https://github.com/szwedk/viam-intake/releases/latest/download/RoboStore-Intake-macOS-x86_64.dmg) |
| macOS or Linux with Python 3.10+ | [Portable dashboard, station and offline kit](https://github.com/szwedk/viam-intake/releases/latest/download/RoboStore-Viam-Kit.zip) |
| Verified Unitree G1 EDU with Orin NX PC2 | [Offline USB setup ZIP](https://github.com/szwedk/viam-intake/releases/latest/download/G1-Setup.zip) |

Check the matching [SHA-256 file](https://github.com/szwedk/viam-intake/releases/latest) before opening a download. The DMGs are ad hoc signed pilot builds without Apple notarization. If your Mac blocks them, use your organization's software review process or the portable kit. GitHub’s automatic source archives require a build.

**First launch** — open the Mac app or run `python3 app.py` inside the extracted portable kit. Use the private page the app opens to create your local operator profile. Enter your name, email, station and a unique local password. Optional SSH defaults fill the username and key filename on subsequent checks. Return at [localhost](http://127.0.0.1:8731/) while the app is running. The app never needs a GitHub, Viam or DWService password.

GitHub hosts the source, build workflow and versioned downloads. Each receiving computer runs its own local dashboard and queue. No personal computer has to be online for a colleague to work. Keep station files, SSH credentials, unit records, Wi-Fi details and customer cards off GitHub.

## A G1 arrives tomorrow

**First check the edition.** [Unitree lists secondary development on G1 EDU](https://www.unitree.com/g1/). This onboard path supports an authorized EDU Orin NX PC2 with an appropriate Wi-Fi adapter. A standard G1 needs a separate qualified Linux companion for this workflow. Never use a motion controller.

1. Park the robot. Match the label and PC2 to the receiving record. Wi-Fi alone does not grant permission to install software.
2. For a new EDU without prepared SSH access, select **Open G1 setup**. Extract the ZIP, copy the whole folder to PC2 and open a terminal there. Run `sudo /usr/bin/python3 -I receive_g1.py`, scan the chassis serial, check the adapter and type `APPROVE`. See [G1 instructions](G1.md).
3. For an already authorized computer choose **Check a computer**. Provide the address and independently verified public host key. Review the returned identity, radio and serial before approval. The local worker processes approved jobs while running. It never searches a subnet or guesses passwords.
4. Wait for **staged**. Print the private setup card from PC2 or the SSH queue, match it to the unit and pack it inside the box. Follow the [shipment and support checklist](HANDOFF.md#before-any-shipment).

**Automatic arrivals** require preparation. A supplier can [seed an approved image](#supplier-image) to stage on the first receiving boot without any station. With existing key-based admin access, [pre-approve inventory](STATION.md#import-pre-approved-inventory) on a receiving station. Each approved job runs once its pinned computer becomes reachable. An unprepared robot needs the initial authorization step.

## Customer setup

While online, create a machine at [app.viam.com](https://app.viam.com/) and copy **Machine cloud credentials** from the part status menu. Power on away from the factory network, wait for the matching hotspot and scan the card to join it. Open [viam.setup](http://viam.setup/) or [10.42.0.1](http://10.42.0.1/), choose the customer's Wi-Fi, paste the machine credentials into **Device Config** and save. Return to the usual network and check **Live**. Keep the card and machine credentials private.

The QR joins the setup network. The buyer controls the [Viam provisioning flow](https://docs.viam.com/fleet/end-user-setup/). The [agent](https://docs.viam.com/reference/viam-agent/) downloads viam-server after configuration and internet access. A staged unit is enabled for a later boot. Receiving does not start the agent or reboot the robot. Qualify cold boot, phone association, registration and vendor networking on a dedicated pilot before shipping any new hardware configuration.

## Optional station tools

### Background processing on macOS

The dashboard checks approved jobs every 30 seconds while running. To process them even after the app quits, install the optional login worker from the portable kit. Run these commands as your normal user as needed. Use `stop` before replacing an installed worker. Stopping preserves cards and pending records.

```sh
python3 mac_station.py status
python3 mac_station.py start
python3 mac_station.py stop
```

The Mac copies the verified station runtime into `~/.robostore-viam/app`. It runs the offline kit at login, at inbox changes and at 30-second intervals. The station remains paused when logged out or asleep. Keep the inbox private. Use the logs in that directory's parent and check **held** if a card does not appear. A suspended or locked SSH identity may need to be unlocked in the operator's SSH agent.

### Console or DWService

Copy **Receive on PC2.sh** and the files inside **dist** into the same private directory on the approved H2 Plus i7 PC2. Check the transfer digest against your trusted original. From that directory run the following command.

```sh
sudo bash 'Receive on PC2.sh'
```

For another supported board, use the explicit commands below with values from the local probe and the physical label. The offline archive needs no pip packages or internet for staging. The smaller `RoboStore-Viam.pyz` downloads the pinned official binary from Viam over HTTPS.

```sh
sha256sum --check RoboStore-Viam-offline.pyz.sha256
python3 -I RoboStore-Viam-offline.pyz probe
sudo python3 -I RoboStore-Viam-offline.pyz install \
  --profile agibot-companion --model G2 --serial REPLACE_WITH_UNIT_SERIAL \
  --interface wlan0 --device-id REPLACE_WITH_PROBE_ID
```

### Supplier image

Use a **clean, offline** Linux development or companion image on a trusted Linux builder. Do not replace a vendor OS, modify a live root, or clone an already-staged unit. The supplier must arrange distinct machine IDs and host keys at first boot. Verify that the image already includes all prerequisites below. After copying this kit onto the builder, choose one profile and provide the mounted image directory.

```sh
sudo python3 -I first_boot.py seed /mnt/g1-edu-rootfs --profile unitree-dev --model 'G1 EDU'
# For an approved H2 Plus image
sudo python3 -I first_boot.py seed /mnt/approved-rootfs --profile h2-plus-pc2 --model 'H2 Plus'
# Or, for an approved separate companion computer
sudo python3 -I first_boot.py seed /mnt/companion-rootfs --profile agibot-companion --model G2
```

Supported pilot image profiles are **unitree-dev** (G1 EDU only), **h2-plus-pc2**, **unitree-companion**, and **agibot-companion**. Auto-selection requires exactly one usable AP-capable adapter. If needed, specify `--interface wlan0` with the approved interface name. Use a prepared image only on its intended hardware. Each device gets a unique password and randomized SSID on its first receiving boot. Its printed unit ID comes from the machine ID hash. Record the link to the chassis serial at packing.

On that first boot, check `systemctl status robostore-receive` and the root-only receipt, completion marker and card in `/var/lib/robostore-viam/`. A failed or incomplete boot requires inspection. A later boot away from the factory network starts customer setup. Do not ship the master image directly to a customer without the receiving boot and matching card. Image assembly was tested on a temporary mounted directory. The supplier boot path still needs a physical pilot.

## Compatibility and ownership

- Use 64-bit x86 or ARM Linux, Python 3.10+, systemd, NetworkManager 1.30+, nmcli, iproute2, dnsmasq, and a managed Wi-Fi adapter supporting AP mode. Viam uses 10.42.0.0/24, DNS/DHCP, TCP 80 and TCP 4772. The installer checks for conflicts and stops without replacing network management or installing OS packages.
- [Unitree H2 Plus](https://www.unitree.com/H2plus/) identifies the Intel i7 PC2 for user development. The specific profile checks the observed hostname, architecture and CPU. The i5 PC1 is reserved for platform functions. The generic development profiles require a verified, vendor-permitted host and radio. Board roles cannot be safely inferred for every model.
- On [AgiBot X2](https://x2-aimdk.agibot.com/en/latest/quick_start/prerequisites.html) and [A3](https://open.agibot.com/docs/en/aimdk/a3/v3_3/dev_guide/04-second_develop_constraints_overview), use an approved separate Linux companion. X2 EDU lacks development compute and newer X2 Ultra systems require containerized development. The companion hosts Viam, with robot integration a separate project. No physical AgiBot was qualified here.
- An unclaimed [Viam agent can start provisioning even on working Wi-Fi](https://github.com/viamrobotics/agent/blob/v1.3.1/subsystems/networking/networkmanager_linux.go#L1209-L1214). When staged on connected Wi-Fi, a systemd condition skips unclaimed startup on the same profile. Other boots wait up to 45 seconds for the profile to appear. A disconnected install has no protected profile. Once claimed the condition permits normal agent startup. An offline robot can re-enter hotspot mode after connectivity loss.
- The agent runs as root and changes NetworkManager provisioning settings when started. It can write shared DNS, connection checks and power-save defaults. It uses the selected Wi-Fi device and may expose shared networking. Qualify network isolation on the specific model before shipping. The installer disables Bluetooth provisioning, system configuration management, OS log forwarding and offline reboots in its defaults. The customer controls their subsequent Viam configuration and cloud versions.
- For a staging hold, from an authorized local console on an unclaimed, inactive unit use `sudo systemctl disable viam-agent.service`. This prevents the next automatic start. It does not erase credentials, remove packages or undo network changes. Preserve vendor configuration and use a qualified recovery path for any removal.

## Rebuild and verify

Use a Python 3.10+ environment outside cloud-synced storage. The installer follows the [Viam factory layout](https://docs.viam.com/fleet/provision-devices/). It verifies the unchanged v1.3.1 [x86_64](https://storage.googleapis.com/packages.viam.com/apps/viam-subsystems/viam-agent-v1.3.1-x86_64.json) and [aarch64](https://storage.googleapis.com/packages.viam.com/apps/viam-subsystems/viam-agent-v1.3.1-aarch64.json) releases against pinned SHA-256 values. Each archive includes the upstream agent license and source archive as well as Segno's license. The offline kit includes both binaries.

```sh
python3 -m venv /tmp/receiving-env
/tmp/receiving-env/bin/python -m pip install -r requirements.txt
/tmp/receiving-env/bin/python build.py
/tmp/receiving-env/bin/python build.py --offline
/tmp/receiving-env/bin/python -m unittest discover -s tests -v
/tmp/receiving-env/bin/python package.py
/tmp/receiving-env/bin/python -I .github/verify-kits.py
```

See the [validation notes](VALIDATION.md) for the H2 pilot, software checks and remaining release tests.

### Release from GitHub

Pushes and pull requests run the verification workflow. To publish a tested build, update the app and MCP version first. On GitHub select **Actions → Verify and package → Run workflow**, choose main and enter a new version matching the source. A blank version runs checks only. Linux builds both pinned installers and validates the extracted kits. Two macOS runners assemble, mount and smoke-test the disk images. Only the final manual release job has permission to publish. No station keys, robot credentials or live network access are required. See [macOS build details](packaging/README.md) for local builds.

Upgrading the station changes future installs. It does not replace software or credentials on robots that already have a Viam installation. Review upstream artifacts, source licenses, pins, compatibility and pilot results before changing agent versions.
