# Receiving handoff

## Set up a station once

1. Download the [latest release](https://github.com/szwedk/viam-intake/releases/latest) and the matching SHA-256 file. On macOS use the DMG for your Mac. On macOS or Linux with Python 3.10+ use the assembled portable ZIP. Check the digest before opening it. Example on macOS from the downloads folder, using the matching filename.

   ```sh
   shasum -a 256 -c RoboStore-Intake-macOS-arm64.dmg.sha256
   ```

2. Open the disk image, drag **RoboStore Intake** to Applications and launch it. These internal pilot builds have an ad hoc signature and no Apple notarization. If macOS blocks the app, follow your organization's review process or use the verified portable kit. For the portable kit, open a terminal in the extracted folder containing `app.py` and run `python3 app.py`. The app opens a local page on port 8731. Leave it running for queued jobs.
3. Choose your name, station name, work email and a unique local password. Expand **SSH defaults** if you have an authorized username and key filename in your own `~/.ssh` folder. Your profile fills these fields on each check. Click your name to edit it. There is one profile per operating system user. Keep separate OS logins on shared computers.
4. To return, launch the app and sign in on [this computer](http://127.0.0.1:8731/). First registration requires the link opened by the app. With `--no-browser`, open the private `setup.html` in the station folder while the app is running. Never send the link to anyone. It expires on registration or shutdown. New sign-in, sign-out, shutdown or eight hours ends the current session. Sign-out leaves previously authorized jobs active.

The email identifies the local profile. There is no email verification, central identity provider or cloud password recovery. Viam and DWService logins happen on their own sites. The installer contains no store account. Never paste customer credentials, private key contents or service passwords into Intake. Protect the OS account and use disk encryption. Local administrators and processes running as that user can access station files. The app password gates browser access only.

## Choose one route

**A new G1 EDU with authorized PC2 console access** — select **Open G1 setup**. Download the kit, transfer the extracted folder to the development computer, run the displayed command on PC2, enter the label serial and approve. Print the root-only card from PC2. USB installs work independently of the station queue. See [the exact G1 procedure](G1.md). A standard G1 requires a separate approved Linux companion for this workflow.

**A computer with approved SSH access** — select **Check a computer**. Confirm its role, enter the model, serial, address and independently verified public host key. Match the reported computer ID and adapter before typing APPROVE. After staging select **Save private card**. Print privately, then remove extra copies, including in Downloads and the print queue, under your retention policy. Keep the robot parked and use the vendor's service procedure.

**Preapproved batches** — import a trusted manifest for each specific computer before delivery. Keep the worker running on a workstation with access to those computers. The station retries pending jobs every 30 seconds. Jobs are local to that station. See [the manifest fields and worker setup](STATION.md). For supplier-prepared images, use [first-boot staging](README.md#supplier-image).

## Held or interrupted

Keep the unit on hold. Inspect its private reason file in `~/.robostore-viam/held` and the authorized developer console. Check the host key, serial, board role, adapter, Viam state and root-owned receipt. A dropped connection can occur after a successful install. Preserve any claim or card. Never clear a claim or change a host pin to make a check pass. Resolve the cause, archive the held record outside the active queue under the same private permissions, and approve again only when the device state is understood. If a receipt exists, recover the original card from the computer.

## Before any shipment

- Confirm the model, firmware and radio combination passed a pilot. See [validation and open tests](VALIDATION.md). A staged receipt only confirms the preinstall.
- Match the card to the physical serial or recorded machine-ID cross-reference. Place it inside the correct box. Keep its password and QR private.
- Retire warehouse Wi-Fi credentials, temporary support accounts, SSH authorizations and any remote support enrollment through the approved vendor process. The intake tool leaves these untouched. Preserve vendor networking.
- Leave the unit unclaimed. The customer creates their own account and machine at [Viam](https://app.viam.com/). They join the card’s protected Wi-Fi, use [the local portal](http://viam.setup/) to supply Wi-Fi and their machine credentials, then check **Live**. The server downloads after setup. Robot-specific integrations require separate work.

## Updates and support

Use **Updates** to open GitHub Releases. Wait for active jobs to finish and check the queue before upgrading. Quit the station, verify the next download, then replace the app or extract a new kit into a separate directory. The profile, queue and cards stay in the private station folder. If you installed the optional login worker, stop it with `python3 mac_station.py stop` and start it again from the updated kit. Confirm the displayed version and queue before approving another unit.

For a forgotten local password, ask the OS account owner to quit the station, protect the queue and move only `operator.json` from the private station directory to a secure backup. Relaunch and create a new profile. This is a local reset and preserves all prior approvals and private cards. An operator change on shared equipment should use a new OS account and a reviewed handoff.

Use [MCP setup](MCP.md) for read-only station checks. Never put real cards, approval files, contact information, serials, IP addresses, logs, screenshots of sign-in pages or support credentials in public GitHub issues.
