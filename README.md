# RoboStore Intake hub · 1.4.0

[Download for Apple silicon](https://github.com/szwedk/viam-intake/releases/latest/download/RoboStore-Intake-macOS-arm64.dmg) · [Intel Mac](https://github.com/szwedk/viam-intake/releases/latest/download/RoboStore-Intake-macOS-x86_64.dmg) · [Open the running hub](http://127.0.0.1:8731/)

Install Viam Agent over Ethernet, test Viam’s own hotspot and setup page, and leave the computer unclaimed. Customers use their own Viam accounts. Keep customer credentials out of the hub.

## One click on a G1

1. [Set up the station](HANDOFF.md#ethernet-shortcut) with authorized SSH access. Connect one parked, eligible G1 EDU or G1-D development PC2 directly to Ethernet.
2. Under **Customer setup**, click **Prepare G1 EDU** or **Prepare G1-D** to match the physical label. The app transfers the verified installer from the Mac. PC2 needs no shop Wi-Fi. Keep Ethernet connected while the test temporarily takes over Wi-Fi.
3. Look for **Ready for customer setup** and **Tested**. Download the private QR card, match the ID to the box and [complete the shipment checks](HANDOFF.md#before-any-shipment). Power down per the manufacturer’s instructions.

The shortcut skips pairing and queue entry. For the same action from a terminal, use the [portable script](HANDOFF.md#ethernet-shortcut). The original G1-D pilot image cannot run this native flow. See [compatibility](G1.md#pc2-requirements).

**First customer startup** — While online, [create a machine in Viam and copy its cloud credentials](#customer-setup). Scan the card to join the robot, enter Wi-Fi, paste the credentials in **Device Config** and tap **Save**. Restoring Wi-Fi on an already claimed robot skips the initial claim.

## Receive one robot

Use this alternate route for other approved development computers or when you want to pair first.

1. Park the robot and verify the physical model and authorized development computer. [Set up a station](HANDOFF.md#set-up-a-station-once) and sign in locally.
2. In **Connected robots**, choose [Connect by cable](G1.md#connect-by-cable) for a G1-D or G1 EDU. Selecting the model only pairs the computer. For an approved SSH host on Wi-Fi or Ethernet, use **More options → Check a computer → Pair only**. A paired PC appears once even when both links work.
3. Select **Run intake check** and match the device ID against private inventory. On a fresh, eligible PC connected directly by Ethernet, click [**Prepare for customer**](HANDOFF.md#prepare-for-customer) once. Leave the cable connected. Wi-Fi may drop while the hub tests the private hotspot.
4. Wait for **Ready for customer handoff**, then **Save private card**. Print privately and match it to the box. The agent is stopped, unclaimed and enabled for the next boot. Intake leaves the robot powered on. Complete the [shipment checklist](HANDOFF.md#before-any-shipment).

| Computer state | What to expect |
|---|---|
| Fresh, hotspot compatible, paired over Ethernet | **Prepare for customer** installs Viam Agent, tests the access point and local portal, restores the prior Wi-Fi state and rechecks PC2 over Ethernet. An independent recovery timer runs on PC2 if the session drops. |
| Fresh, hotspot unavailable | Under **Individual installs & internal tools**, select only **Viam Agent** and click **Send to robot**. The customer runs the [local setup helper](G1.md#customer-setup-without-a-hotspot) on the existing network. No hotspot card is created. |
| Existing verified, inactive agent with a startup guard | The agent stays in place. Eligible accounts can receive the report and guide. Use the [existing network](G1.md#customer-setup-without-a-hotspot). |
| Customer configuration detected | An already paired computer becomes **Read only**. Preserve its configuration and check online status in Viam. |

**Choose the workflow before installing.** Under **Individual installs & internal tools**, **Send standard set** delivers the available standard items. **Send to robot** delivers selected tiles, including [private catalog tools](CATALOG.md). Selecting **Viam hotspot** includes **Viam Agent**. Manual installs, imported approvals, supplier images and USB kits stage software only. They skip the automatic hotspot test and cannot be converted in place with **Prepare for customer**.

**Read the result.** In **Activity**, **Tested** records a successful on-device hotspot check. **Staged** still needs hotspot verification. **Verified** on a document confirms a file transfer. A [separate pilot](VALIDATION.md) must confirm cold boot, phone setup, customer Wi-Fi and **Live** in Viam before shipment.

**G1-D exception.** The [pilot reached Live](VALIDATION.md#physical-g1-d-pilot) through its existing network. NetworkManager 1.22.10 and Unitree Upgrade on TCP 80 block native provisioning on that image. Intake also blocks unattended testing with the `8852bu` Wi-Fi driver. Preserve Unitree networking, the updater and any existing claim.

## Offline hotspot installer

Use this alternative on a fresh, [hotspot-compatible](#compatibility-and-ownership) computer without station access.

1. Park the robot and confirm you have administrator access to the **development PC2**. Verify the board and one eligible hotspot adapter. Use an Intel i7 for H2 Plus or a [Jetson Orin NX for G1 EDU and G1-D](G1.md). Never use PC1 or a motion controller. A standard G1 needs a separate approved companion for this workflow.
2. Download [Robot-Setup.zip](https://github.com/szwedk/viam-intake/releases/latest/download/Robot-Setup.zip) and [its SHA-256 file](https://github.com/szwedk/viam-intake/releases/latest/download/Robot-Setup.zip.sha256). [Verify the ZIP](HANDOFF.md#offline-hotspot-installer), then copy the complete extracted `Robot-Setup` folder to PC2.
3. In that folder **on PC2**, run the command for the physical model and approve the administrator prompt. The installer works offline without an Intake, GitHub or Viam login.
   - **G1-D** on a [qualified Orin NX PC2](G1.md#pc2-requirements) only — `bash Receive.sh --g1-d`
   - **G1 EDU or H2 Plus** — `bash Receive.sh`

4. Wait for **staged** or **already-staged**. Record the displayed unit ID against the chassis serial. Print the matching card from `~/RoboStore-Cards/` on PC2, then follow the [shipment checklist](HANDOFF.md#before-any-shipment). The original stays at `/var/lib/robostore-viam/customer-card.html` with root-only access.

Staging leaves the current Wi-Fi connected and enables the agent for a later boot. It does not start the agent, reboot the unit or add a job to a station. If a check fails, [hold the unit](HANDOFF.md#held-or-interrupted). See [compatibility](#compatibility-and-ownership) for AgiBot and companion computers.

## Automatic arrivals

Connecting a new robot to Wi-Fi alone cannot install software. For repeat deliveries of fresh hotspot-compatible units, choose one of these methods. Both stage the agent and hotspot. Pairing alone never queues a job.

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

**Existing network** — For an agent-only installation or a verified legacy guard, use [customer setup without a hotspot](G1.md#customer-setup-without-a-hotspot). New agent-only installations include a local helper that the customer runs explicitly on the development computer. The dashboard never runs the claim helper.

**Private hotspot** — Use the following steps only with a verified hotspot and matching private card.

1. While online, sign in or create an account at [app.viam.com](https://app.viam.com/). Create an empty machine in your own organization and location. Copy **Machine cloud credentials** from its part status menu on the device you will use for setup.
2. Power on away from the receiving network. Allow about two minutes, then scan the card to join the matching hotspot. Stay connected if the phone says “No internet.”
3. In your browser, open [viam.setup](http://viam.setup/) or [10.42.0.1](http://10.42.0.1/). Enter home Wi-Fi details if prompted. Paste the complete machine credentials JSON into **Device Config** when shown and choose **Save**. Clear the clipboard. Never enter your Viam account password on this page.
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

For a qualified companion or development board, open an authorized local console or supervised admin session. From the portable kit’s `dist` directory, use the profile and values verified for this unit. The example is for a separate AgiBot companion. The offline bundle needs no pip packages or internet access for staging. The smaller `RoboStore-Viam.pyz` downloads the pinned official binary from Viam over HTTPS. The example stages a hotspot. For existing-network setup on a fresh computer, substitute `agent-only` for `install` using the same verified fields.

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
- **Existing network** — The agent-only installer enables the service to wait for a nonempty `/etc/viam.json` and leaves networking under OS control. The customer helper supports Python 3.8+ on verified Linux computers. It starts only Viam Agent after local credential installation.
- **Native hotspot** — Use 64-bit x86 or ARM Linux, Python 3.10+, systemd, NetworkManager 1.30+, nmcli, iproute2, dnsmasq, and a managed Wi-Fi adapter supporting AP mode. Viam uses 10.42.0.0/24, DNS/DHCP, TCP 80 and TCP 4772. The installer checks for conflicts and stops without replacing network management or installing OS packages.
- [Unitree H2 Plus](https://www.unitree.com/H2plus/) identifies the Intel i7 PC2 for user development. The specific profile checks the observed hostname, architecture and CPU. The i5 PC1 is reserved for platform functions. The generic development profiles require a verified, vendor-permitted host and radio. Board roles cannot be safely inferred for every model.
- On [AgiBot X2](https://x2-aimdk.agibot.com/en/latest/quick_start/prerequisites.html) and [A3](https://open.agibot.com/docs/en/aimdk/a3/v3_3/dev_guide/04-second_develop_constraints_overview), use an approved separate Linux companion. X2 EDU lacks development compute and newer X2 Ultra systems require containerized development. The companion hosts Viam, with robot integration a separate project. No physical AgiBot was qualified here.
- An unclaimed [Viam agent can start provisioning even on working Wi-Fi](https://github.com/viamrobotics/agent/blob/v1.3.1/subsystems/networking/networkmanager_linux.go#L1209-L1214). **Prepare for customer** gates startup on a successful on-device test. Once it passes, the next boot can start setup even on factory Wi-Fi. Remove warehouse access before shipment.
- **Stage-only hotspot installs** on connected Wi-Fi record a systemd condition that skips unclaimed startup on the same profile. Other boots wait up to 45 seconds for the profile to appear. A disconnected install has no protected profile. Once claimed the condition permits normal agent startup. An offline robot can re-enter hotspot mode after connectivity loss.
- With hotspot support enabled, the agent runs as root and changes NetworkManager provisioning settings when started. It can write shared DNS, connection checks and power-save defaults. It uses the selected Wi-Fi device and may expose shared networking. Qualify network isolation on the specific model before shipping. The installer disables Bluetooth provisioning, system configuration management, OS log forwarding and offline reboots in its defaults. The customer controls their subsequent Viam configuration and cloud versions.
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
