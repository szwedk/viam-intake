# RoboStore Intake hub · 1.1.0

[Download for Apple silicon](https://github.com/szwedk/viam-intake/releases/latest/download/RoboStore-Intake-macOS-arm64.dmg) · [Intel Mac](https://github.com/szwedk/viam-intake/releases/latest/download/RoboStore-Intake-macOS-x86_64.dmg) · [Open the running hub](http://127.0.0.1:8731/)

Sign in locally. **Connected robots** shows paired computers once, even when Ethernet and Wi-Fi both work. Select **Run intake check**, **Install Viam + hotspot** on eligible units or a tool from your station’s [private catalog](CATALOG.md). The hub verifies the computer again before each action.

For a new unit, open **More options**. Choose **Receive by cable** for an approved G1 PC2, **Check a computer → Pair only** to remember a verified computer without installing, or **Import approved robots** for automatic arrivals. Nearby devices without a trusted login are never targeted.

Stage Viam Agent and a protected setup hotspot on an authorized development computer or Linux companion. The customer gets **one private setup card** and uses their own Viam account. The kit contains no cloud account, remote support agent, robot driver or motion commands.

## Receive one robot

**G1-D pilot on hold.** The [inspected G1-D](VALIDATION.md#physical-g1-d-pilot) has NetworkManager 1.22.10 and Python 3.8.10. Unitree Upgrade already uses TCP 80. Keep its vendor network intact. See [customer setup without a hotspot](G1.md#customer-setup-without-a-hotspot).

1. Park the robot and confirm you have administrator access to the **development PC2**. Verify the board and one eligible hotspot adapter. Use an Intel i7 for H2 Plus or a [Jetson Orin NX for G1 EDU and G1-D](G1.md). Never use PC1 or a motion controller. A standard G1 needs a separate approved companion for this workflow.
2. Download [Robot-Setup.zip](https://github.com/szwedk/viam-intake/releases/latest/download/Robot-Setup.zip) and [its SHA-256 file](https://github.com/szwedk/viam-intake/releases/latest/download/Robot-Setup.zip.sha256). [Verify the ZIP](HANDOFF.md#receive-one-robot), then copy the complete extracted `Robot-Setup` folder to PC2.
3. In that folder **on PC2**, run the command for the physical model and approve the administrator prompt. The installer works offline without an Intake, GitHub or Viam login.
   - **G1-D** on a [qualified Orin NX PC2](G1.md#pc2-requirements) only — `bash Receive.sh --g1-d`
   - **G1 EDU or H2 Plus** — `bash Receive.sh`

4. Wait for **staged** or **already-staged**. Record the displayed unit ID against the chassis serial. Print the matching card from `~/RoboStore-Cards/` on PC2, then follow the [shipment checklist](HANDOFF.md#before-any-shipment). The original stays at `/var/lib/robostore-viam/customer-card.html` with root-only access.

Staging leaves the current Wi-Fi connected and enables the agent for a later boot. It does not start the agent, reboot the unit or add a job to a station. If a check fails, [hold the unit](HANDOFF.md#held-or-interrupted). See [compatibility](#compatibility-and-ownership) for AgiBot and companion computers.

The dashboard opens on **Connected robots**. For a fresh G1-D or G1 EDU with trusted SSH access, [Receive by cable](G1.md#receive-by-cable) uses a direct Ethernet connection and your saved SSH defaults. Selecting the model authorizes installation.

## Automatic arrivals

Connecting a new robot to Wi-Fi alone cannot install software. Choose one preparation method for repeat deliveries.

- **Approved SSH access** — [set up a local station](HANDOFF.md#set-up-a-station-once), sign in and choose **Import approved robots**. [Import the receiving list](STATION.md#import-pre-approved-inventory) before delivery. Leave the station awake and running. It checks approved computers every 30 seconds and stages each when reachable. It never scans the network or guesses passwords.
- **Supplier image** — have the supplier [prepare an approved image](#supplier-image) to stage on the first receiving boot. Match and print each card before shipment.

GitHub hosts releases and builds. Each colleague can run an independent station. Keep profiles, keys, queues, robot records and cards off GitHub and shared storage.

## Optional downloads

| Task | Latest release |
|---|---|
| Run a station on Apple silicon | [Mac arm64 DMG](https://github.com/szwedk/viam-intake/releases/latest/download/RoboStore-Intake-macOS-arm64.dmg) |
| Run a station on an Intel Mac | [Mac x86_64 DMG](https://github.com/szwedk/viam-intake/releases/latest/download/RoboStore-Intake-macOS-x86_64.dmg) |
| Run locally on macOS or Linux with Python 3.10+ | [Portable dashboard, station and offline kit](https://github.com/szwedk/viam-intake/releases/latest/download/RoboStore-Viam-Kit.zip) |
| Enter a G1 EDU chassis serial or select an adapter manually | [G1-Setup.zip](https://github.com/szwedk/viam-intake/releases/latest/download/G1-Setup.zip) · [Instructions](G1.md) |

Verify each download against its [release checksum](https://github.com/szwedk/viam-intake/releases/latest). The DMGs are ad hoc signed pilot builds without Apple notarization. Use your organization's software review process or the portable kit if macOS blocks them. GitHub’s source archives require a build.

Open the Mac app or run `python3 app.py` inside the portable kit. Create a local operator profile on the private page that opens. Return at [localhost](http://127.0.0.1:8731/) while running. See [operator handoff](HANDOFF.md), [station guide](STATION.md) and [read-only MCP](MCP.md).

## Customer setup

Use these steps only with a verified hotspot and matching private card.

1. While online, sign in or create an account at [app.viam.com](https://app.viam.com/). Create a machine. Copy **Machine cloud credentials** from its part status menu on the device you will use for setup.
2. Power on away from the receiving network. Allow about two minutes, then scan the card to join the matching hotspot. Stay connected if the phone says “No internet.”
3. Open [viam.setup](http://viam.setup/) or [10.42.0.1](http://10.42.0.1/). Enter home Wi-Fi details if prompted. Paste the machine credentials into **Device Config** when shown and choose **Save**. Never enter your Viam account password on this page.
4. Reconnect to your usual Wi-Fi and allow a few minutes. Check [Machines](https://app.viam.com/fleet/machines) for **Live**. If the hotspot returns, rejoin and check the Wi-Fi password. Keep the card and credentials private.

The QR joins Wi-Fi. The [agent](https://docs.viam.com/reference/viam-agent/) downloads viam-server after [customer setup](https://docs.viam.com/fleet/end-user-setup/) and internet access. Validate cold boot, phone connection, registration and vendor networking on a designated pilot before shipping a new hardware configuration. See [validation and open tests](VALIDATION.md).

## Optional station tools

### Background processing on macOS

The dashboard checks approved jobs every 30 seconds while running. To process them even after the app quits, install the optional login worker from the portable kit. Run these commands as your normal user as needed. Use `stop` before replacing an installed worker. Stopping preserves cards and pending records.

```sh
python3 mac_station.py status
python3 mac_station.py start
python3 mac_station.py stop
```

The Mac copies the verified station runtime into `~/.robostore-viam/app`. It runs the offline kit at login, at inbox changes and at 30-second intervals. The station remains paused when logged out or asleep. Keep the inbox private. Use the logs in that directory's parent and check **held** if a card does not appear. A suspended or locked SSH identity may need to be unlocked in the operator's SSH agent.

### Other approved Linux computers

For a qualified companion or development board, open an authorized local console or supervised admin session. From the portable kit’s `dist` directory, use the profile and values verified for this unit. The example is for a separate AgiBot companion. The offline bundle needs no pip packages or internet access for staging. The smaller `RoboStore-Viam.pyz` downloads the pinned official binary from Viam over HTTPS.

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

Supported pilot image profiles are **unitree-dev** (G1 EDU only), **h2-plus-pc2**, **unitree-companion**, and **agibot-companion**. Auto-selection requires exactly one usable AP-capable adapter. If needed, specify `--interface wlan0` with the approved interface name. Use a prepared image only on its intended hardware. Each device gets a unique password and randomized SSID on its first receiving boot. The unit ID uses a Jetson hardware serial hash on Orin NX PC2 and a machine ID hash elsewhere. Record the link to the chassis serial at packing.

On that first boot, check `systemctl status robostore-receive` and the root-only receipt, completion marker and card in `/var/lib/robostore-viam/`. A failed or incomplete boot requires inspection. A later boot away from the factory network starts customer setup. Do not ship the master image directly to a customer without the receiving boot and matching card. Image assembly was tested on a temporary mounted directory. The supplier boot path still needs a physical pilot.

## Compatibility and ownership

- On Orin NX PC2, verify the [Jetson serial hash](G1.md#pc2-requirements) against inventory. Hold older machine-ID receipts for review. Preserve the existing install and claim.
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

See the [validation notes](VALIDATION.md) for the H2 Plus and G1-D pilots, software checks and remaining release tests.

### Release from GitHub

Pushes and pull requests run the verification workflow. To publish a tested build, update the app and MCP version first. On GitHub select **Actions → Verify and package → Run workflow**, choose main and enter a new version matching the source. A blank version runs checks only. Linux builds both pinned installers and validates the extracted kits. Two macOS runners assemble, mount and smoke-test the disk images. Only the final manual release job has permission to publish. No station keys, robot credentials or live network access are required. See [macOS build details](packaging/README.md) for local builds.

Upgrading the station changes future installs. It does not replace software or credentials on robots that already have a Viam installation. Review upstream artifacts, source licenses, pins, compatibility and pilot results before changing agent versions.
