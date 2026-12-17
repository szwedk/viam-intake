# Receiving handoff · 1.5.0

## Receive one robot

Park the robot. Match the label to the approved development computer or separate Linux companion. Never install on a motion or platform controller. [Qualify the computer](STATION.md#qualify-the-computer) before the first batch.

## Ethernet shortcut

**Once per station** — [Sign in locally](#set-up-a-station-once) and save the authorized SSH username and key filename under **SSH defaults**. Use an approved account with noninteractive administrator access. Verify each computer’s unique Ed25519 host key independently and provision it in `~/.ssh/known_hosts` for its direct address. If several approved computers use one address, the station matches the connected key against those entries. It never accepts an unknown key automatically.

**For each robot**

1. Connect just the approved computer by Ethernet. In **Install Viam**, pick the brand, exact model and computer. Use **Other model** with a separate Linux companion for an unlisted product.
2. Confirm the private Ethernet IP from the receiving record. Only [G1 EDU and G1-D development PC2](G1.md#connect-by-cable) have a preset address. Select **Prepare robot**. Leave the cable connected and the station awake while Wi-Fi switches for the test.
3. After **Hotspot tested**, select **Download private card**. Match the printed ID to the chassis in private inventory. [Complete shipment checks](#before-any-shipment) and use the vendor’s shutdown procedure. If held, [review the cause](#held-or-interrupted).

The station transfers the verified installer over SSH. It needs no robot internet connection, prior pairing or customer login. An existing claim blocks installation. Repeating a successful preparation on the same unchanged computer retrieves its card.

**Optional command line** — From the [portable kit](https://github.com/szwedk/viam-intake/releases/latest/download/RoboStore-Viam-Kit.zip), run the matching example as the station operator. Replace sample IPs with approved wired addresses. The script prompts for the local station login.

```sh
python3 -I prepare_customer.py --model "G1 EDU"
python3 -I prepare_customer.py --model "G1-D"
python3 -I prepare_customer.py --profile agibot-dev --model G2 --host 192.168.5.7
python3 -I prepare_customer.py --profile unitree-companion --model Go2 --host 192.168.5.8
```

**Customer** — While online, create a machine in [Viam](https://app.viam.com/) and copy its **Machine cloud credentials**. At startup scan the card, open [viam.setup](http://viam.setup/) if needed, enter Wi-Fi, paste the credentials into **Device Config** and tap **Save**. Check for **Live**. [Full instructions](README.md#customer-setup).

### Offline hotspot installer

1. On a fresh [eligible computer](README.md#compatibility-and-ownership), use one approved access point adapter. Download [Robot-Setup.zip](https://github.com/szwedk/viam-intake/releases/latest/download/Robot-Setup.zip) and [its checksum](https://github.com/szwedk/viam-intake/releases/latest/download/Robot-Setup.zip.sha256). Verify with `shasum -a 256 -c Robot-Setup.zip.sha256` on macOS or `sha256sum --check Robot-Setup.zip.sha256` on Linux.
2. Transfer the complete extracted folder. In `Robot-Setup` on the approved Linux computer, run the matching command with administrator authorization.

| Computer | Example |
|---|---|
| G1 EDU Orin NX PC2 or H2 Plus i7 PC2 | `bash Receive.sh` |
| Eligible G1-D Orin NX PC2 | `bash Receive.sh --g1-d` |
| Approved Unitree development computer | `bash Receive.sh --profile unitree-dev --model H1` |
| Approved AgiBot development computer | `bash Receive.sh --profile agibot-dev --model G2` |
| Separate Unitree companion | `bash Receive.sh --profile unitree-companion --model G1` |
| Separate AgiBot companion | `bash Receive.sh --profile agibot-companion --model 'X2 Ultra'` |

3. **Staged** or **already-staged** still requires a hotspot test. Print the matching file in `~/RoboStore-Cards/` and record the unit ID privately against the chassis serial. The root-only original is `/var/lib/robostore-viam/customer-card.html`. A direct root session only gets the original. This route stays off the dashboard and leaves Wi-Fi connected.

## Set up a station once

1. Choose the [Mac DMG or portable kit](README.md#optional-downloads). Check the matching release checksum as above, using the downloaded filename.
2. Drag **RoboStore Intake** to Applications and launch it. The DMGs are ad hoc signed without Apple notarization. If blocked, follow your organization's review process or use the verified portable ZIP. For the portable kit, run `python3 app.py` from the extracted folder with Python 3.10+.
3. Use the private page that opens to enter your name, station, work email and a unique local password of at least 12 characters. Under **SSH defaults**, optionally enter your approved username and the filename of your key in `~/.ssh`. Click your name to edit them later.
4. For the [Ethernet shortcut](#ethernet-shortcut), start at **Install Viam** and skip pairing. Otherwise start at **Paired robots** and choose a pairing method for an unclaimed computer.
   - **Station tools → Pair G1 by cable** for a [G1-D or G1 EDU](G1.md#connect-by-cable). Use direct wired Ethernet, saved SSH defaults and a verified public host key. Selecting the physical model pairs the PC2 and installs nothing.
   - **Pair robot → Pair only** for an approved SSH host. Match the public key, board role and physical model. Leave the serial blank to use the generated unit ID.
5. Match the PC2 ID in **Check** to private inventory. For ongoing use, leave the station awake. Paired computers refresh every 15 seconds while the hub is visible. If the same computer appears over both links, expect one entry.

For batches of fresh hotspot-compatible computers use **Station tools → Import approved robots** and [review the list](STATION.md#import-pre-approved-inventory). Queue confirmation authorizes automatic staging on those computers. The worker checks every 30 seconds. The separate **Check for staging** and `APPROVE` path also queues staging. Neither queue route runs the hotspot test.

Return at [localhost](http://127.0.0.1:8731/) while the app is running. First registration requires the private launch link. With `--no-browser`, open `setup.html` in the station folder. Never share it. It expires on registration or shutdown. A new sign-in, sign-out, shutdown or eight hours ends the session. **Signing out leaves approved jobs active.**

Each OS user has one profile. Use separate OS logins and disk encryption. The app password gates browser access only. Local administrators and processes running as the operator can access station files. There is no email verification, central identity provider or cloud reset. Keep Viam and DWService logins on their own sites. Never enter service passwords, private key contents or customer credentials into Intake.

## Prepare for customer

1. If paired, match the computer ID and Wi-Fi adapter. Use direct Ethernet and leave the robot parked. Select **Prepare robot** once. Keep the station awake and the cable attached. Wi-Fi may drop during the test.
2. PC2 installs the unclaimed agent, sets a startup condition and schedules an independent recovery timer before starting a temporary test agent. It checks the access point, password, DHCP and DNS listeners, and local setup page. It then stops the test agent and restores the previous Wi-Fi state. If the session drops, the timer can start recovery 145 seconds after it was scheduled. Recovery may take longer.
3. PC2 enables setup for the next boot only after the local checks and recovery pass. The station opens a fresh Ethernet session to verify the inactive, unclaimed installation and checks the private card. Intake never forces a reboot. A subsequent boot can start the hotspot even on factory Wi-Fi.
4. Wait for **Hotspot tested** and **Tested** in **Activity**. Choose **Download card**, print privately and match the unit ID to the chassis serial. Follow the [shipment checklist](#before-any-shipment). The customer enters their own machine credentials in the [browser setup page](README.md#customer-setup).

**Stop on a block or failed check.** Wi-Fi-only connections, configured machines, legacy guards and ordinary staged installs cannot start this workflow. The pilot G1-D has NetworkManager 1.22.10 and Unitree Upgrade on port 80. The unattended test excludes unknown drivers and `8852bu`. It also stops if Viam would override a disabled device auto-connect setting. Leave vendor services, network policy and prior ownership intact.

### Software & tools

Open this section on the robot card if you need manual staging, documents or tools. **Send standard set** sends the available standard items together. It excludes optional tools and skips the live hotspot test. Choose this path only if you plan to verify the installation separately.

| What you see | Operator action |
|---|---|
| Agent and hotspot available | Stage both in the same operation. Use **Activity → Download card**, print privately and match the unit ID to the physical serial. Arrange a separate hotspot check. |
| Only the agent is available for installation | Confirm that the customer can use local administrator access. The new installation waits for credentials, preserves OS-managed Wi-Fi and includes `/var/lib/robostore-viam/claim_local.py`. Provide the [existing-network guide](G1.md#customer-setup-without-a-hotspot). |
| Viam already installed and waiting for credentials | Check the guard, agent version and inactive state. Leave the installation in place. An older guarded computer can use the separate verified customer helper from the portable kit. |
| Existing setup unclear or **Read only** | Stop changes. Preserve previous ownership and configuration. Local service status alone cannot establish Viam **Live** status. |

For individual delivery, select items and click **Send to robot**. Selecting **Viam hotspot** adds its required agent. The hub only offers that combination on fresh compatible computers. Send [optional tools](CATALOG.md) manually. **Prepare robot** ignores these selections.

The **Intake report** and **Setup guide** are available for eligible non-root SSH accounts. A successful transfer verifies the content and saves each file privately under `~/RoboStore/<content-hash>/` on the computer. An identical repeat reuses the verified file. Give the customer access to their guide and device ID before retiring temporary accounts. A guide that says to pause requires review.

Check each result. **Staged** means the software is installed and waiting. **Verified** means a document or selected tool arrived intact. If verification fails after staging, remaining transfers can be **skipped**. Recheck the installation before sending any missing items. Never enter machine credentials during receiving.

## Held or interrupted

After an interrupted Ethernet test, keep the robot parked and powered with the cable attached. Allow the recovery timer to run, then verify Wi-Fi, Ethernet and the inactive service. **Held** or **Review** requires inspection. The worker never retries the test. After resolving the cause, use **Prepare robot** again only if offered for the same computer, approval and handoff mode. Preserve the original card. Never create a startup marker by hand.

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
