#!/usr/bin/env python3
"""Prepare one parked, authorized Unitree PC2 over direct Ethernet from a receiving station."""
import argparse
import getpass
import os
from pathlib import Path
import re
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import devices
import receive_g1
import station


MODELS = ("G1 EDU", "G1-D")


def cable_target(console, token):
    profile = console.accounts.profile(token)["profile"]
    if not profile.get("key") or not profile.get("user"):
        raise station.Rejected("Save your SSH username and key filename in your operator profile first.")
    host = receive_g1.PC2_ADDRESS
    return station.validate(dict(host=host, user=profile["user"], host_key=station.trusted_cable_key(host),
                                 identity=str(Path.home()/".ssh"/profile["key"])), probe=True)


def prepare(console, fields, token):
    """One explicit action. No background job, hostname-based model guess, or Viam account."""
    if not isinstance(fields, dict) or set(fields) != {"model"} or fields["model"] not in MODELS:
        raise station.Rejected("Choose the G1 EDU or G1-D label on the parked robot.")
    console.accounts.authorize(token)
    if not console.delivery.acquire(blocking=False):
        raise station.Rejected("Wait for the current transfer to finish.")
    try:
        return _prepare(console, fields["model"], token)
    except station.Offline:
        raise station.Rejected("No response from PC2. Check the direct Ethernet cable and station address.") from None
    finally:
        console.delivery.release()


def _prepare(console, model, token):
    import intake

    target = cable_target(console, token)
    before = station.run_remote(target, console.online, probe=True, wired=True)
    if before.get("configured") is not False:
        raise station.Rejected("This PC2 has a Viam configuration or its status is unknown. Nothing installed.")
    device = before.get("device_id")
    if (before.get("identity_source") != "jetson-serial" or not isinstance(device, str)
            or not re.fullmatch("[0-9a-f]{12}", device)):
        raise station.Rejected("Could not verify the Jetson hardware identity. Nothing installed.")
    try:
        receive_g1.validate_g1(before, model, hardware_only=True)
    except ValueError as exc:
        raise station.Rejected(str(exc)) from None
    radios = receive_g1.eligible(before) if isinstance(before.get("wifi"), list) else []
    if len(radios) != 1:
        raise station.Rejected("Expected one available Wi-Fi adapter with hotspot support on PC2.")
    job = dict(target, model=model, profile="unitree-dev", serial="ID-" + device.upper(),
               interface=radios[0]["interface"], device_id=device)
    # A previously enrolled unit keeps its inventory label. Never borrow another
    # device's identity just because it was connected at the same factory IP.
    for paired, _ in devices.records(console.root):
        if paired["device_id"] == device:
            if dict(paired, host=job["host"], serial=job["serial"]) != job:
                raise station.Rejected("This hardware ID has a different pairing. Check the label and approved key.")
            job["serial"] = paired["serial"]
            break
    station.validate(job)
    try:
        intake.validate(job, before)
    except ValueError as exc:
        raise station.Rejected(str(exc)) from None
    match = job, before, "Ethernet", job["host"]
    decision = devices.customer_state(console.root, match)
    if decision["enabled"]:
        if console.stage_bundle(job, token, customer_info=before) != "customer-ready":
            raise station.Rejected("No verified customer handoff. Hold this robot.")
    elif decision["status"] != "customer-ready":
        raise station.Rejected(decision["detail"])

    console.accounts.authorize(token)
    card = station.confirmed_customer_card(console.root, job)
    if not card:
        raise station.Rejected("No matching hotspot test and setup card. Hold this robot.")
    # Existing cards from older releases can still be reprinted via Activity.
    # They cannot count as evidence for the new Viam-only preparation.
    station.validated_card(job, card)
    if not re.search(r"<dd>" + re.escape(intake.customer_ssid_prefix(model)) + r"[0-9a-f]{12}</dd>", card):
        raise station.Rejected("This unit has an older setup card. Review it in Activity.")
    return dict(id=device, serial=job["serial"], model=model, status="customer-ready",
                unclaimed=True, hotspot_test="passed", next_boot="armed",
                message="Viam hotspot tested. Pack the matching private card. Setup starts on the next boot.")


def main():
    import app
    from accounts import AccountError
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, choices=MODELS, help="Match the chassis label")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        app.checked(app.ONLINE)
        sys.path.append(str(app.ONLINE))
        station.init(station.DEFAULT_ROOT)
        console = app.Console(station.DEFAULT_ROOT)
        if not console.accounts.registered:
            raise station.Rejected("Open the Intake app and set up your local operator profile first.")
        session = console.accounts.login(dict(email=input("Station email: ").strip(),
                                              password=getpass.getpass("Local station password: ")))
        print("Checking PC2 and preparing Viam. Leave Ethernet connected until the check finishes.", flush=True)
        result = prepare(console, {"model": args.model}, session["token"])
        print(result["model"], result["serial"], result["message"])
        print("Private card", console.root / "cards" / (result["serial"] + ".html"))
    except (station.Rejected, AccountError) as exc:
        parser.exit(1, f"Stopped. {exc}\n")
    except (OSError, ValueError, KeyError, EOFError):
        parser.exit(1, "Stopped. Verify the release, local station and authorized SSH key.\n")


if __name__ == "__main__":
    main()
