"""Stage Viam offline on an authorized development computer or dedicated Linux companion."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import pwd
import re
import stat
import subprocess
import sys
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
if __name__ == "__main__":
    sys.path.append(str(HERE))  # The isolated interpreter needs the sibling transfer helper.
import receive_g1 as g1


def check(ok, message):
    if not ok:
        raise ValueError(message)


def selection(g1_d, profile, model):
    check((profile is None) == (model is None), "Supply --profile and --model together.")
    if profile is not None:
        check(not g1_d, "Use --g1-d alone or give both --profile and --model.")
        check(profile.strip() and model.strip(), "Specify the verified profile and model.")


def identify(info, *, g1_d=False, profile=None, model=None):
    selection(g1_d, profile, model)
    radios = g1.eligible(info)
    check(len(radios) == 1, "Expected one usable hotspot adapter. Review the radio assignment.")
    device = info.get("device_id")
    check(isinstance(device, str) and re.fullmatch(r"[0-9a-f]{12}", device), "Invalid computer ID.")
    if profile is not None:
        host = info.get("hostname", "").split(".")[0]
        check(re.fullmatch(r"[a-zA-Z0-9_-]+", host), "Verify the development computer hostname.")
        check(not re.search(r"pc[-_ ]?1|mcu|mdu|motion|controller|sport", host + " " + model, re.I),
              "Platform or motion computer excluded.")
        other_vendor = "unitree" if profile.startswith("agibot-") else "agibot"
        check(other_vendor not in re.sub("[^a-z0-9]", "", (host + " " + model).lower()),
              "Manufacturer conflicts with selected profile.")
    elif g1_d or g1.g1_d_host(info.get("hostname", "")):
        profile, model = "unitree-dev", "G1-D"
        g1.validate_g1(info, model)
    elif info.get("arch") == "x86_64":
        profile, model = "h2-plus-pc2", "H2 Plus"
    else:
        g1.validate_g1(info)
        profile, model = "unitree-dev", "G1 EDU"
    if profile == "h2-plus-pc2":
        check(info.get("hostname", "").lower().split(".")[0] == "unitree-h2-pc2"
              and re.search(r"\bi7-\d", info.get("cpu", ""), re.I) and not info.get("pc2_ethernet"),
              "Expected the H2 Plus Intel i7 development PC2.")
    return dict(profile=profile, model=model, serial="ID-" + device.upper(),
                device_id=device, interface=radios[0]["interface"])


def private(path, mode, owner, directory=False):
    st = path.lstat()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    check(kind(st.st_mode) and st.st_uid == owner and stat.S_IMODE(st.st_mode) == mode
          and (directory or st.st_nlink == 1), "Unexpected owner, permissions or file link.")


def receipt(api, arch):
    private(api.STATE, 0o700, 0, directory=True)
    private(api.RECEIPT, 0o600, 0)
    check(api.RECEIPT.stat().st_size < 32768, "Unexpected receipt size.")
    record = json.loads(api.RECEIPT.read_bytes())
    # The normal installer checks each recorded hash. Require the complete expected set too.
    required = {
        api.CARD: 0o600, api.DEFAULTS: 0o600, api.SERVICE: 0o644,
        api.DROPIN / "50-robostore.conf": 0o644,
        api.STATE / "guard.py": 0o600, api.STATE / "viam-agent.LICENSE": 0o644,
        api.STATE / "viam-agent-source.tar.gz": 0o644,
        api.VIAM / "cache" / ("viam-agent-factory-" + arch): 0o755,
    }
    files = record["files"]
    check(set(files) == {str(p) for p in required}, "Incomplete or unexpected receipt manifest.")
    for path, mode in required.items():
        check(files[str(path)]["mode"] == mode, "Receipt mode mismatch.")
        private(path, mode, 0)
    return record


def receive(api, bundle, *, g1_d=False, profile=None, model=None):
    """Call only inside the shared installer lock, using the verified offline zipapp."""
    info = api.inventory()
    expected = identify(info, g1_d=g1_d, profile=profile, model=model)
    api.validate(expected, info)
    arch = info["arch"]
    check(f"viam-agent-v{api.VERSION}-{arch}" in bundle.namelist(), "Missing offline payload.")
    check(not api.obstacles(), "Existing Viam configuration or claim. Left untouched.")
    if info["has_viam"] is True:
        check(api.present(api.RECEIPT), "Existing Viam setup has no local staging receipt.")
        prior = receipt(api, arch)
        job = prior["job"]
        api.validate(job, info)
        check(set(job) == set(expected) and all(job[k] == expected[k] for k in
              ("profile", "device_id", "interface")), "Receipt belongs to a different unit or adapter.")
        if profile is not None:
            check(job["model"] == model, "Selected model differs from the original receipt.")
        elif expected["profile"] == "unitree-dev":
            prior_model = re.sub("[^a-z0-9]", "", job["model"].lower()).removeprefix("unitree")
            check(prior_model == ("g1d" if expected["model"] == "G1-D" else "g1edu"),
                  "G1 model differs from the original receipt. Check the label and launch option.")
        status = "already-staged"
    else:
        check(info["has_viam"] is False and not api.present(api.STATE), "Uncertain prior Viam state.")
        job = expected
        status, prior = api.stage(job, info, bundle, viam_only=True)
    # Never restage to recover a card. Recheck the local service, installed binary and all files.
    check(receipt(api, arch) == prior == api.verify(job, arch), "Staging record changed.")
    data = api.CARD.read_bytes()
    check(api.digest(data) == prior["files"][str(api.CARD)]["sha256"] and not api.obstacles(),
          "Card or Viam claim changed. Export stopped.")
    return status, job, data


def save_card(home, unit, data):
    folder = home / "RoboStore-Cards"
    folder.mkdir(mode=0o700, exist_ok=True)
    private(folder, 0o700, os.geteuid(), directory=True)
    path = folder / (unit + ".html")
    if os.path.lexists(path):
        private(path, 0o600, os.geteuid())
        check(path.read_bytes() == data, "Existing print copy differs. No file replaced.")
        return
    with tempfile.NamedTemporaryFile(dir=folder) as temp:
        temp.write(data)
        temp.flush()
        os.fsync(temp.fileno())
        os.link(temp.name, path)


def arguments(argv=None):
    options = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    options.add_argument("--g1-d", action="store_true", help="Select a physically verified G1-D PC2")
    options.add_argument("--profile", help="Verified role: unitree-dev, agibot-dev, unitree-companion, "
                         "agibot-companion or h2-plus-pc2. Omit both options for H2 Plus or G1 EDU PC2.")
    options.add_argument("--model", help="Exact robot model from its label, required with --profile")
    options.add_argument("--save-card", action="store_true", help="Privately copy the card to the sudo user's home")
    args = options.parse_args(argv)
    selection(args.g1_d, args.profile, args.model)
    return args


def main():
    args = arguments()
    check(sys.platform == "linux" and sys.version_info >= (3, 10) and sys.flags.isolated
          and os.geteuid() == 0, "Run bash Receive.sh on the authorized Linux host with Python 3.10+.")
    os.umask(0o077)
    os.environ.update(PATH="/usr/sbin:/usr/bin:/sbin:/bin", LC_ALL="C", SYSTEMD_PAGER="cat")
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="receive-") as work:
        snapshot = g1.verified_copy(HERE, Path(work))
        with zipfile.ZipFile(snapshot) as bundle, open("/run/robostore-viam.lock", "a") as lock:
            check(bundle.read("receive_g1.py") == (HERE / "receive_g1.py").read_bytes(),
                  "Mismatched receiver and installer. Use one complete release.")
            sys.path.insert(0, str(snapshot))
            import intake
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            status, job, data = receive(intake, bundle, g1_d=args.g1_d, profile=args.profile, model=args.model)
    unit = job["serial"]
    print(f"{job['model']}  ·  {unit}  ·  {status}. Private original at {g1.CARD}")
    uid = int(os.environ.get("SUDO_UID", "0"))
    if args.save_card and uid > 0:
        # Finish every privileged operation first. No root writes into a user-controlled folder.
        user = pwd.getpwuid(uid)
        os.setgroups([])
        os.setgid(user.pw_gid)
        os.setuid(uid)
        save_card(Path(user.pw_dir), unit, data)
        print(f"Private print copy at ~/RoboStore-Cards/{unit}.html. Remove the copy after printing.")


if __name__ == "__main__":
    try:
        main()
    except ValueError as exc:
        sys.exit(f"Intake stopped. {exc}")
    except (OSError, TypeError, KeyError, AttributeError, ImportError, subprocess.SubprocessError, zipfile.BadZipFile):
        sys.exit("Check the release, receipt, service and file permissions. Preserve existing customer data.")
