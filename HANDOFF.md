# Receiving handoff · 1.1.0

## Receive one robot

Use an authorized **development PC2** with one eligible Wi-Fi adapter. Verify Intel i7 for H2 Plus or Jetson Orin NX for G1 EDU and G1-D. No station, SSH key, GitHub login or Intake profile required.

1. Park the robot. Follow the vendor’s service procedure and verify the chassis serial and [PC2 requirements](README.md#compatibility-and-ownership). Never use PC1 or a motion controller. **Hold the [pilot G1-D](VALIDATION.md#physical-g1-d-pilot)** for review. Its software and port conflicts prevent native hotspot setup.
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
4. Start at **Connected robots**. Choose the route that matches your unit.
   - **Receive by cable** for a [fresh G1-D or G1 EDU](G1.md#receive-by-cable). Use direct wired Ethernet on `192.168.123.0/24`, saved SSH defaults and a verified key for `192.168.123.164` in `~/.ssh/known_hosts`. Selecting the model authorizes automatic staging.
   - **Import approved robots** for a [verified list](STATION.md#import-pre-approved-inventory).
   - **Manual setup options → Check a computer** for one SSH host. Confirm the verified key, board, model, serial, ID and adapter before typing `APPROVE`.
5. Keep the station awake and running. When the queue shows **staged**, select **Save private card**. Print it privately and match it to the box.

Return at [localhost](http://127.0.0.1:8731/) while the app is running. First registration requires the private launch link. With `--no-browser`, open `setup.html` in the station folder. Never share it. It expires on registration or shutdown. A new sign-in, sign-out, shutdown or eight hours ends the session. **Signing out leaves approved jobs active.**

Each OS user has one profile. Use separate OS logins and disk encryption. The app password gates browser access only. Local administrators and processes running as the operator can access station files. There is no email verification, central identity provider or cloud reset. Keep Viam and DWService logins on their own sites. Never enter service passwords, private key contents or customer credentials into Intake.

## Held or interrupted

Keep the unit on hold. Older Orin NX receipts using the Linux machine ID require review against the Jetson hardware identity. Never rewrite a receipt or erase a prior installation to bypass this check. For a queue job, check the private reason in `~/.robostore-viam/held/`. For either route, inspect the authorized console and `/var/lib/robostore-viam/receipt.json`. A dropped connection or failed print copy can follow a successful install. Verify the board, serial, adapter, existing Viam state and any SSH host key. Preserve claims, receipts and cards. Never change a host pin to make a check pass.

Recover the original card from the verified, unclaimed computer. A direct rerun can re-export an intact matching installation. If a queue job needs reapproval, resolve the cause first and archive the held record privately outside the queue.

## Before any shipment

Skip hotspot instructions for incompatible systems. See the [existing-network alternative](G1.md#customer-setup-without-a-hotspot).

- Confirm the model, firmware and radio passed a dedicated pilot, including a cold boot away from receiving Wi-Fi, a physical phone joining the hotspot, customer Wi-Fi setup, a test machine reaching **Live**, and vendor network isolation. [Review open tests](VALIDATION.md). A staged receipt confirms the preinstall only. Never claim a sale unit during QA.
- Retire saved warehouse Wi-Fi credentials, temporary support accounts, SSH authorizations and remote support enrollment through the vendor-approved process. Intake leaves them untouched. Preserve vendor networking.
- Match the card to the physical serial or recorded unit ID and place **only the private setup card** in the box for Viam onboarding. Remove extra copies from Downloads, print folders and queues under your retention policy. Never put cards on reusable installer media.
- Leave the robot unclaimed. The buyer uses [their own Viam account and machine](README.md#customer-setup). The QR joins the hotspot, and the local page accepts machine credentials. The server downloads after setup. Robot-specific integrations require separate work.

## Updates and support

Use **Updates** to open GitHub Releases. Finish active jobs, check the queue and quit. Stop any login worker with `python3 mac_station.py stop`. Verify and replace the app or extract a fresh kit. Restart the worker from the updated kit and check the version and queue. Profiles, jobs and cards stay in the station folder.

To reset a forgotten password, the OS account owner should quit, secure the queue and move only `~/.robostore-viam/operator.json` to a private backup. Relaunch and create a profile. Prior approvals and cards remain. Use a new OS account for a different operator.

Use [MCP setup](MCP.md) for read-only station checks. Never put real cards, approval files, contact information, serials, IP addresses, logs, screenshots of sign-in pages or support credentials in public GitHub issues.
