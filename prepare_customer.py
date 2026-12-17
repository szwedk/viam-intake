#!/usr/bin/env python3
"""Prepare one approved Unitree or AgiBot Linux computer over direct Ethernet."""
import argparse
import getpass
import ipaddress
import os
from pathlib import Path
import re
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import devices
import receive_g1
import station


G1_MODELS = ("G1 EDU", "G1-D")
PRIVATE_NETS = tuple(ipaddress.ip_network(cidr) for cidr in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16"))


def options():
    """The UI and installer use the same model and role policy."""
    return dict(models=receive_g1.MODEL_PRESETS, g1_host=receive_g1.PC2_ADDRESS)


def selection(fields):
    if not isinstance(fields, dict) or not all(isinstance(v, str) for v in fields.values()):
        raise station.Rejected("Check the model, computer and Ethernet address.")
    if set(fields) == {"model"} and fields["model"] in G1_MODELS:
        return fields["model"], "unitree-dev", receive_g1.PC2_ADDRESS
    if set(fields) != {"model", "profile", "host"} or fields["profile"] not in station.PROFILES:
        raise station.Rejected("Choose a model and approved computer.")
    model, profile, host = fields["model"].strip(), fields["profile"], fields["host"].strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._+-]{0,39}", model):
        raise station.Rejected("Check the model on the chassis label.")
    try:
        receive_g1.validate_profile(profile, model)
    except ValueError as exc:
        raise station.Rejected(str(exc)) from None
    if not station.link_local(host):
        try:
            ip = ipaddress.IPv4Address(host)
            if str(ip) != host or not any(ip in network for network in PRIVATE_NETS):
                raise ValueError
        except ValueError:
            raise station.Rejected("Enter the private IP of the computer on the Ethernet cable.") from None
    return model, profile, host


def cable_target(console, token, host=receive_g1.PC2_ADDRESS):
    profile = console.accounts.profile(token)["profile"]
    if not profile.get("key") or not profile.get("user"):
        raise station.Rejected("Save your SSH username and key filename in your operator profile first.")
    return station.validate(dict(host=host, user=profile["user"], host_key=station.trusted_cable_key(host),
                                 identity=str(Path.home()/".ssh"/profile["key"])), probe=True)


def prepare(console, fields, token):
    """One explicit action. No background job, hostname-based model guess, or Viam account."""
    console.accounts.authorize(token)
    model, profile, host = selection(fields)
    if not console.delivery.acquire(blocking=False):
        raise station.Rejected("Wait for the current transfer to finish.")
    try:
        return _prepare(console, model, profile, host, token)
    except station.Offline:
        raise station.Rejected("No response. Check the Ethernet cable and IP address.") from None
    finally:
        console.delivery.release()


def _prepare(console, model, profile, host, token):
    import intake

    target = cable_target(console, token, host)
    station.cable_interface(host)
    before = station.run_remote(target, console.online, probe=True, wired=True)
    if before.get("configured") is not False:
        raise station.Rejected("Viam ownership is already set or unknown. Nothing installed.")
    device = before.get("device_id")
    source = before.get("identity_source")
    jetson_required = profile == "unitree-dev" and (model in G1_MODELS or before.get("pc2_ethernet"))
    if (source not in ("jetson-serial", "machine-id") or (jetson_required and source != "jetson-serial")
            or not isinstance(device, str)
            or not re.fullmatch("[0-9a-f]{12}", device)):
        raise station.Rejected("Could not verify the computer ID. Nothing installed.")
    radios = receive_g1.eligible(before) if isinstance(before.get("wifi"), list) else []
    if len(radios) != 1:
        raise station.Rejected("Expected one available Wi-Fi adapter with hotspot support.")
    job = dict(target, model=model, profile=profile, serial="ID-" + device.upper(),
               interface=radios[0]["interface"], device_id=device)
    # A previously enrolled unit keeps its inventory label. Never borrow another
    # device's identity just because it was connected at the same factory IP.
    for paired, _ in devices.records(console.root):
        if paired["host_key"] == job["host_key"] and paired["device_id"] != device:
            raise station.Rejected("The SSH key belongs to a different paired computer.")
        if paired["device_id"] == device:
            if dict(paired, host=job["host"], serial=job["serial"]) != job:
                raise station.Rejected("This hardware ID has a different pairing. Check the label and approved key.")
            job["serial"] = paired["serial"]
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
    parser.add_argument("--model", required=True, help="Exact chassis model, such as G1 EDU or G2")
    parser.add_argument("--profile", choices=station.PROFILES, help="Approved development computer or companion")
    parser.add_argument("--host", help="Trusted direct Ethernet IP. G1 EDU and G1-D default to their PC2.")
    args = parser.parse_args()
    fields = {"model": args.model}
    if args.host is not None or args.profile is not None:
        fields.update(host=args.host, profile=args.profile)
    try:
        selection(fields)
    except station.Rejected as exc:
        parser.error(str(exc) + " Use both --profile and --host for other computers.")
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
        print("Preparing Viam. Keep Ethernet connected.", flush=True)
        result = prepare(console, fields, session["token"])
        print(result["model"], result["serial"], result["message"])
        print("Private card", console.root / "cards" / (result["serial"] + ".html"))
    except (station.Rejected, AccountError) as exc:
        parser.exit(1, f"Stopped. {exc}\n")
    except (OSError, ValueError, KeyError, EOFError):
        parser.exit(1, "Stopped. Verify the release, local station and authorized SSH key.\n")


if __name__ == "__main__":
    main()
