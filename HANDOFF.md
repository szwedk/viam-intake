# Receiving handoff · 1.4.0

## Receive one robot

Park the robot. Follow the vendor’s service procedure, confirm the chassis model and select the authorized development PC2. Verify Intel i7 for H2 Plus or Jetson Orin NX for G1 EDU and G1-D. Never use PC1 or a motion controller.

For an eligible G1, use the [Ethernet shortcut](#ethernet-shortcut). For other fresh, qualified computers, [set up a station](#set-up-a-station-once), pair and choose [**Prepare for customer**](#prepare-for-customer) over direct Ethernet. For the [pilot G1-D](VALIDATION.md#physical-g1-d-pilot), use the existing network and preserve Unitree Upgrade.

## Ethernet shortcut

**Before receiving a batch** — Set up a local operator profile using steps 1–3 [below](#set-up-a-station-once). Save the authorized SSH username and key filename. Use a dedicated station Ethernet adapter on `192.168.123.0/24` with no gateway. [Check PC2 access and trust](G1.md#connect-by-cable) in advance. Each computer needs its own trusted host key and a working approved SSH admin path. Keep keys and inventory private. The installer never adds SSH access.

**For each robot**

1. Check the model label and connect only its approved PC2. In **Customer setup**, press **Prepare G1 EDU** or **Prepare G1-D** once. No pairing, serial entry, separate software selection or Wi-Fi login is required. Keep the Mac awake and the cable attached.
2. Wait for **Ready for customer setup**. A fresh Ethernet session verifies the computer after the [hotspot test](#prepare-for-customer). A hold means stop and [review](#held-or-interrupted). A second press on a confirmed, unchanged unit retrieves the same card.
3. Click **Download private setup card**. Match its ID to the chassis in private inventory and pack one printed copy. Complete the [shipment checklist](#before-any-shipment) and use the vendor shutdown procedure. The next boot can start setup. Intake never reboots the robot.

**Command line** — From the extracted [portable kit](https://github.com/szwedk/viam-intake/releases/latest/download/RoboStore-Viam-Kit.zip), select only the matching command. Run it on the station, with the same OS login as the app. It prompts for the local station email and password and prints the private card path after verification.

```sh
python3 -I prepare_customer.py --model "G1 EDU"
python3 -I prepare_customer.py --model "G1-D"
```

**Customer** — Before switching networks, sign in at [Viam](https://app.viam.com), create a machine and copy its **Machine cloud credentials** from the part status menu. On startup, join the hotspot using the QR code and open [viam.setup](http://viam.setup/) if needed. Choose Wi-Fi, enter the Wi-Fi password, paste the credentials into **Device Config** and tap **Save**. Check for **Live** in Viam. Keep the account password out of the portal. The QR contains only the robot’s Wi-Fi details.

### Offline hotspot installer

1. Confirm a fresh PC2 meets the [native hotspot requirements](README.md#compatibility-and-ownership) with one eligible Wi-Fi adapter. This route needs no station, SSH key, GitHub login or Intake profile.
2. Download [Robot-Setup.zip](https://github.com/szwedk/viam-intake/releases/latest/download/Robot-Setup.zip) and [Robot-Setup.zip.sha256](https://github.com/szwedk/viam-intake/releases/latest/download/Robot-Setup.zip.sha256) into the same folder. Check the download there. On macOS run the command below. On Linux use `sha256sum --check Robot-Setup.zip.sha256`.

   ```sh
   shasum -a 256 -c Robot-Setup.zip.sha256
   ```

3. After verification, transfer the full extracted folder to PC2 by controlled USB or authorized admin session. In `Robot-Setup` **on PC2**, run only the matching command and approve the administrator prompt.
   - **G1-D** with verified Orin NX PC2 — `bash Receive.sh --g1-d`
   - **G1 EDU or H2 Plus** — `bash Receive.sh`

4. Wait for **staged** or **already-staged**. Wi-Fi stays connected. Viam starts on a later eligible boot. Direct installs stay off the dashboard and skip the automatic hotspot test.
5. Record the displayed unit ID beside the chassis serial in private inventory. Orin NX PC2 uses a hash of the Jetson hardware serial. H2 Plus uses the Linux machine ID hash. Print the matching HTML file from `~/RoboStore-Cards/` on PC2. The root-only original is `/var/lib/robostore-viam/customer-card.html`. A root session without a sudo user gets only the original. Follow the [shipment checklist](#before-any-shipment).

To enter a chassis serial or select a radio on a fresh EDU, use [guided G1 setup](G1.md). A standard G1 requires an approved companion. [Check AgiBot requirements](README.md#compatibility-and-ownership).

## Set up a station once

1. Choose the [Mac DMG or portable kit](README.md#optional-downloads). Check the matching release checksum as above, using the downloaded filename.
2. Drag **RoboStore Intake** to Applications and launch it. The DMGs are ad hoc signed without Apple notarization. If blocked, follow your organization's review process or use the verified portable ZIP. For the portable kit, run `python3 app.py` from the extracted folder with Python 3.10+.
3. Use the private page that opens to enter your name, station, work email and a unique local password of at least 12 characters. Under **SSH defaults**, optionally enter your approved username and the filename of your key in `~/.ssh`. Click your name to edit them later.
4. For the [Ethernet shortcut](#ethernet-shortcut), start at **Customer setup** and skip pairing. Otherwise start at **Connected robots** and choose a pairing method for an unclaimed computer.
   - **Connect by cable** for a [G1-D or G1 EDU](G1.md#connect-by-cable). Use direct wired Ethernet, saved SSH defaults and a verified public host key. Selecting the physical model pairs the PC2 and installs nothing.
   - **More options → Check a computer → Pair only** for an approved SSH host. Match the public key, board role and physical model. Leave the serial blank to use the generated unit ID.
5. Match the PC2 ID in **Run intake check** to private inventory. For ongoing use, leave the station awake. Paired computers refresh every 15 seconds while the hub is visible. If the same computer appears over both links, expect one entry.

For batches of fresh hotspot-compatible computers use **More options → Import approved robots** and [review the list](STATION.md#import-pre-approved-inventory). Queue confirmation authorizes automatic staging on those computers. The worker checks every 30 seconds. The separate **Check computer** and `APPROVE` path also queues staging. Neither queue route runs the hotspot test.

Return at [localhost](http://127.0.0.1:8731/) while the app is running. First registration requires the private launch link. With `--no-browser`, open `setup.html` in the station folder. Never share it. It expires on registration or shutdown. A new sign-in, sign-out, shutdown or eight hours ends the session. **Signing out leaves approved jobs active.**

Each OS user has one profile. Use separate OS logins and disk encryption. The app password gates browser access only. Local administrators and processes running as the operator can access station files. There is no email verification, central identity provider or cloud reset. Keep Viam and DWService logins on their own sites. Never enter service passwords, private key contents or customer credentials into Intake.

## Prepare for customer

1. Match the paired computer ID and Wi-Fi adapter. Use direct Ethernet and leave the robot parked. Select **Prepare for customer** once. Keep the station awake and the cable attached. Wi-Fi may drop during the test.
2. PC2 installs the unclaimed agent, sets a startup condition and schedules an independent recovery timer before starting a temporary test agent. It checks the access point, password, DHCP and DNS listeners, and local setup page. It then stops the test agent and restores the previous Wi-Fi state. If the session drops, the timer can start recovery 145 seconds after it was scheduled. Recovery may take longer.
3. PC2 enables setup for the next boot only after the local checks and recovery pass. The station opens a fresh Ethernet session to verify the inactive, unclaimed installation and checks the private card. Intake never forces a reboot. A subsequent boot can start the hotspot even on factory Wi-Fi.
4. Wait for **Ready for customer handoff** and **Tested** in **Activity**. Choose **Save private card**, print privately and match the unit ID to the chassis serial. Follow the [shipment checklist](#before-any-shipment). The customer enters their own machine credentials in the [browser setup page](README.md#customer-setup).

**Stop on a block or failed check.** Wi-Fi-only connections, configured machines, legacy guards and ordinary staged installs cannot start this workflow. The pilot G1-D has NetworkManager 1.22.10 and Unitree Upgrade on port 80. The unattended test excludes unknown drivers and `8852bu`. It also stops if Viam would override a disabled device auto-connect setting. Leave vendor services, network policy and prior ownership intact.

### Individual installs & internal tools

Open this section on the robot card if you need manual staging, documents or tools. **Send standard set** sends the available standard items together. It excludes optional tools and skips the live hotspot test. Choose this path only if you plan to verify the installation separately.

| What you see | Operator action |
|---|---|
| Agent and hotspot available | Stage both in the same operation. Use **Activity → Save private card**, print privately and match the unit ID to the physical serial. Arrange a separate hotspot check. |
| Only the agent is available for installation | Confirm that the customer can use local administrator access. The new installation waits for credentials, preserves OS-managed Wi-Fi and includes `/var/lib/robostore-viam/claim_local.py`. Provide the [existing-network guide](G1.md#customer-setup-without-a-hotspot). |
| Viam already installed and waiting for credentials | Check the guard, agent version and inactive state. Leave the installation in place. An older guarded computer can use the separate verified customer helper from the portable kit. |
| Existing setup unclear or **Read only** | Stop changes. Preserve previous ownership and configuration. Local service status alone cannot establish Viam **Live** status. |

For individual delivery, select items and click **Send to robot**. Selecting **Viam hotspot** adds its required agent. The hub only offers that combination on fresh compatible computers. Send [optional tools](CATALOG.md) manually. **Prepare for customer** ignores these selections.

The **Intake report** and **Setup guide** are available for eligible non-root SSH accounts. A successful transfer verifies the content and saves each file privately under `~/RoboStore/<content-hash>/` on the computer. An identical repeat reuses the verified file. Give the customer access to their guide and device ID before retiring temporary accounts. A guide that says to pause requires review.

Check each result. **Staged** means the software is installed and waiting. **Verified** means a document or selected tool arrived intact. If verification fails after staging, remaining transfers can be **skipped**. Recheck the installation before sending any missing items. Never enter machine credentials during receiving.

## Held or interrupted

After an interrupted Ethernet test, keep the robot parked and powered with the cable attached. Allow the recovery timer to run, then verify Wi-Fi, Ethernet and the inactive service. **Held** or **Review** requires inspection. The worker never retries the test. After resolving the cause, use **Prepare for customer** again only if offered for the same computer, approval and handoff mode. Preserve the original card. Never create a startup marker by hand.

Keep the unit on hold. Older Orin NX receipts using the Linux machine ID require review against the Jetson hardware identity. Never rewrite a receipt or erase a prior installation to bypass this check. For a queue job, check the private reason in `~/.robostore-viam/held/`. At the authorized console, check `/var/lib/robostore-viam/receipt.json` for hotspot staging or `/var/lib/robostore-viam/agent-only.json` for a new agent-only install. Interactive hotspot failures go to **Held** for review. A dropped connection or failed print copy can follow a successful install. Verify the board, serial, adapter, existing Viam state and any SSH host key. Preserve claims, receipts and cards. Never change a host pin to make a check pass.

For stage-only hotspot installs, recover the original card from the verified, unclaimed computer. A direct rerun can re-export an intact matching installation. If a queue job needs reapproval, resolve the cause first and archive the held record privately outside the queue.

## Before any shipment

- Qualify the exact model, firmware and network path on a dedicated pilot using a private test account. **Tested** records local checks only. Confirm cold boot, vendor network isolation, server download and **Live** in Viam. Never claim a sale unit during QA. [Review open tests](VALIDATION.md).
- **Existing network** — Verify the agent is inactive and guarded while unclaimed. Confirm the customer can access the correct guide, device ID and local setup helper. Leave vendor services in place. No hotspot card is required.
- **Native hotspot** — On the pilot, verify a physical phone can join away from receiving Wi-Fi, use the portal and complete the transition to customer Wi-Fi. On sale units, match the private card to the physical serial or recorded unit ID. Remove extra copies under your retention policy. Keep real cards off reusable media.
- Retire saved warehouse Wi-Fi credentials, temporary support accounts, SSH authorizations and remote support enrollment through the vendor-approved process. Intake leaves them untouched.
- Leave each sale unit unclaimed. The buyer uses [their own Viam account and machine](README.md#customer-setup). Robot-specific drivers and controls require separate work.

## Updates and support

Use **Updates** to open GitHub Releases. Finish active jobs, check the queue and quit. Stop any login worker with `python3 mac_station.py stop`. Verify and replace the app or extract a fresh kit. Restart the worker from the updated kit and check the version and queue. Profiles, jobs and cards stay in the station folder.

To reset a forgotten password, the OS account owner should quit, secure the queue and move only `~/.robostore-viam/operator.json` to a private backup. Relaunch and create a profile. Prior approvals and cards remain. Use a new OS account for a different operator.

Use [MCP setup](MCP.md) for read-only station checks. Never put real cards, approval files, contact information, serials, IP addresses, logs, screenshots of sign-in pages or support credentials in public GitHub issues.
