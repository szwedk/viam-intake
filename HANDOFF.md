# Receiving handoff · 1.2.0

## Receive one robot

Park the robot. Follow the vendor’s service procedure, confirm the chassis model and select the authorized development PC2. Verify Intel i7 for H2 Plus or Jetson Orin NX for G1 EDU and G1-D. Never use PC1 or a motion controller.

With trusted SSH access, [set up a station](#set-up-a-station-once), pair the computer and [prepare it for the customer](#prepare-for-customer). For the [pilot G1-D](VALIDATION.md#physical-g1-d-pilot), use the existing network and preserve Unitree Upgrade.

### Offline hotspot installer

1. Confirm a fresh PC2 meets the [native hotspot requirements](README.md#compatibility-and-ownership) with one eligible Wi-Fi adapter. This route needs no station, SSH key, GitHub login or Intake profile.
2. Download [Robot-Setup.zip](https://github.com/szwedk/viam-intake/releases/latest/download/Robot-Setup.zip) and [Robot-Setup.zip.sha256](https://github.com/szwedk/viam-intake/releases/latest/download/Robot-Setup.zip.sha256) into the same folder. Check the download there. On macOS run the command below. On Linux use `sha256sum --check Robot-Setup.zip.sha256`.

   ```sh
   shasum -a 256 -c Robot-Setup.zip.sha256
   ```

3. After verification, transfer the full extracted folder to PC2 by controlled USB or authorized admin session. In `Robot-Setup` **on PC2**, run only the matching command and approve the administrator prompt.
   - **G1-D** with verified Orin NX PC2 — `bash Receive.sh --g1-d`
   - **G1 EDU or H2 Plus** — `bash Receive.sh`

4. Wait for **staged** or **already-staged**. Wi-Fi stays connected. Viam starts on a later eligible boot. Direct installs stay off the dashboard.
5. Record the displayed unit ID beside the chassis serial in private inventory. Orin NX PC2 uses a hash of the Jetson hardware serial. H2 Plus uses the Linux machine ID hash. Print the matching HTML file from `~/RoboStore-Cards/` on PC2. The root-only original is `/var/lib/robostore-viam/customer-card.html`. A root session without a sudo user gets only the original. Follow the [shipment checklist](#before-any-shipment).

To enter a chassis serial or select a radio on a fresh EDU, use [guided G1 setup](G1.md). A standard G1 requires an approved companion. [Check AgiBot requirements](README.md#compatibility-and-ownership).

## Set up a station once

1. Choose the [Mac DMG or portable kit](README.md#optional-downloads). Check the matching release checksum as above, using the downloaded filename.
2. Drag **RoboStore Intake** to Applications and launch it. The DMGs are ad hoc signed without Apple notarization. If blocked, follow your organization's review process or use the verified portable ZIP. For the portable kit, run `python3 app.py` from the extracted folder with Python 3.10+.
3. Use the private page that opens to enter your name, station, work email and a unique local password of at least 12 characters. Under **SSH defaults**, optionally enter your approved username and the filename of your key in `~/.ssh`. Click your name to edit them later.
4. Start at **Connected robots**. Choose a pairing method for an unclaimed computer.
   - **Connect by cable** for a [G1-D or G1 EDU](G1.md#connect-by-cable). Use direct wired Ethernet, saved SSH defaults and a verified public host key. Selecting the physical model pairs the PC2 and installs nothing.
   - **More options → Check a computer → Pair only** for an approved SSH host. Match the public key, board role and physical model. Leave the serial blank to use the generated unit ID.
5. Match the PC2 ID in **Run intake check** to private inventory. For ongoing use, leave the station awake. Paired computers refresh every 15 seconds while the hub is visible. If the same computer appears over both links, expect one entry.

For batches of fresh hotspot-compatible computers use **More options → Import approved robots** and [review the list](STATION.md#import-pre-approved-inventory). Queue confirmation authorizes automatic installation on those computers. The worker checks every 30 seconds. The separate **Check computer** and `APPROVE` path also queues a hotspot installation.

Return at [localhost](http://127.0.0.1:8731/) while the app is running. First registration requires the private launch link. With `--no-browser`, open `setup.html` in the station folder. Never share it. It expires on registration or shutdown. A new sign-in, sign-out, shutdown or eight hours ends the session. **Signing out leaves approved jobs active.**

Each OS user has one profile. Use separate OS logins and disk encryption. The app password gates browser access only. Local administrators and processes running as the operator can access station files. There is no email verification, central identity provider or cloud reset. Keep Viam and DWService logins on their own sites. Never enter service passwords, private key contents or customer credentials into Intake.

## Prepare for customer

Read the preview on the verified computer. **Prepare for customer** sends the available standard items in one operation. Keep the connection open until the per-item results appear.

| What you see | Operator action |
|---|---|
| Agent and hotspot available | Send both in the same operation. Once staged, use **Activity → Save private card**, print it privately and match the unit ID to the physical serial. |
| Only the agent is available for installation | Confirm that the customer can use local administrator access. The new installation waits for credentials, preserves OS-managed Wi-Fi and includes `/var/lib/robostore-viam/claim_local.py`. Provide the [existing-network guide](G1.md#customer-setup-without-a-hotspot). |
| Viam already installed and waiting for credentials | Check the guard, agent version and inactive state. Leave the installation in place. An older guarded computer can use the separate verified customer helper from the portable kit. |
| Existing setup unclear or **Read only** | Stop changes. Preserve previous ownership and configuration. Local service status alone cannot establish Viam **Live** status. |

For manual delivery, select items and click **Send to robot**. Selecting **Viam hotspot** adds its required agent. The hub only offers that combination on fresh compatible computers. **Prepare for customer** uses its own preview regardless of manual selections. Send [optional tools](CATALOG.md) manually.

The **Intake report** and **Setup guide** are available for eligible non-root SSH accounts. A successful transfer verifies the content and saves each file privately under `~/RoboStore/<content-hash>/` on the computer. An identical repeat reuses the verified file. Give the customer access to their guide and device ID before retiring temporary accounts. A guide that says to pause requires review.

Check each result. **Staged** means the software is installed and waiting. **Verified** means a document or selected tool arrived intact. If verification fails after staging, remaining transfers can be **skipped**. Recheck the installation before sending any missing items. Never enter machine credentials during receiving.

## Held or interrupted

Keep the unit on hold. Older Orin NX receipts using the Linux machine ID require review against the Jetson hardware identity. Never rewrite a receipt or erase a prior installation to bypass this check. For a queue job, check the private reason in `~/.robostore-viam/held/`. At the authorized console, check `/var/lib/robostore-viam/receipt.json` for hotspot staging or `/var/lib/robostore-viam/agent-only.json` for a new agent-only install. Interactive hotspot failures go to **Held** for review. A dropped connection or failed print copy can follow a successful install. Verify the board, serial, adapter, existing Viam state and any SSH host key. Preserve claims, receipts and cards. Never change a host pin to make a check pass.

For hotspot installs, recover the original card from the verified, unclaimed computer. A direct rerun can re-export an intact matching installation. If a queue job needs reapproval, resolve the cause first and archive the held record privately outside the queue.

## Before any shipment

- Qualify the exact model, firmware and network path on a dedicated pilot. Check a cold boot, vendor network isolation, server download and **Live** in Viam. Never claim a sale unit during QA. [Review open tests](VALIDATION.md).
- **Existing network** — Verify the agent is inactive and guarded while unclaimed. Confirm the customer can access the correct guide, device ID and local setup helper. Leave vendor services in place. No hotspot card is required.
- **Native hotspot** — On the pilot, verify a physical phone can join away from receiving Wi-Fi, use the portal and complete the transition to customer Wi-Fi. On sale units, match the private card to the physical serial or recorded unit ID. Remove extra copies under your retention policy. Keep real cards off reusable media.
- Retire saved warehouse Wi-Fi credentials, temporary support accounts, SSH authorizations and remote support enrollment through the vendor-approved process. Intake leaves them untouched.
- Leave each sale unit unclaimed. The buyer uses [their own Viam account and machine](README.md#customer-setup). Robot-specific drivers and controls require separate work.

## Updates and support

Use **Updates** to open GitHub Releases. Finish active jobs, check the queue and quit. Stop any login worker with `python3 mac_station.py stop`. Verify and replace the app or extract a fresh kit. Restart the worker from the updated kit and check the version and queue. Profiles, jobs and cards stay in the station folder.

To reset a forgotten password, the OS account owner should quit, secure the queue and move only `~/.robostore-viam/operator.json` to a private backup. Relaunch and create a profile. Prior approvals and cards remain. Use a new OS account for a different operator.

Use [MCP setup](MCP.md) for read-only station checks. Never put real cards, approval files, contact information, serials, IP addresses, logs, screenshots of sign-in pages or support credentials in public GitHub issues.
