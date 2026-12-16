"""Read an operator's private allowlist. Payloads are never executed on the station."""
from contextlib import contextmanager
import hashlib
import json
import os
import re
import stat

import station

MAX_BYTES = 16 * 1024 * 1024
MAX_FILES = 32
MACHINES = {"aarch64": 183, "x86_64": 62}
NAME = re.compile(r"[a-z][a-z0-9_-]{0,39}")
REJECTED = "Tool unavailable or changed. Verify the catalog and refresh."
FAILED = "Tool transfer failed. Check access and the destination before retrying."


def _objects(pairs):
    values = dict(pairs)
    if len(values) != len(pairs):
        raise ValueError
    return values


def _read(folder, name, limit, modes):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(name, flags, dir_fd=folder), "rb") as source:
        st = os.fstat(source.fileno())
        if (not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_uid != os.getuid()
                or stat.S_IMODE(st.st_mode) not in modes or not 0 < st.st_size <= limit):
            raise ValueError
        data = source.read(limit + 1)
        if len(data) != st.st_size:
            raise ValueError
        return data


@contextmanager
def _directory(name, parent=None):
    fd = os.open(name, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW, dir_fd=parent)
    try:
        st = os.fstat(fd)
        if st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) != 0o700:
            raise ValueError
        yield fd
    finally:
        os.close(fd)


def _entries(root, arch, selected=None):
    if arch not in MACHINES:
        return
    with _directory(root) as parent, _directory("catalog", parent) as base:
        names = []
        with os.scandir(base) as listing:
            for entry in listing:
                if len(names) >= MAX_FILES:
                    return
                names.append(entry.name)
        for manifest in sorted(names):
            name = manifest.removesuffix(".json")
            if manifest == name or not NAME.fullmatch(name) or name not in names:
                continue
            try:
                raw = _read(base, manifest, 2048, (0o400, 0o600))
                item = json.loads(raw.decode("utf-8"), object_pairs_hook=_objects)
                if (type(item) is not dict or set(item) != {"name", "arch", "sha256"}
                        or item["name"] != name or item["arch"] != arch
                        or not re.fullmatch("[0-9a-f]{64}", item["sha256"])):
                    continue
                digest = item["sha256"]
                action = "tool-" + digest[:12] + hashlib.sha256(raw).hexdigest()[:12]
                if selected is not None and action != selected:
                    continue
                data = _read(base, name, MAX_BYTES, (0o500, 0o700))
                # Require a 64-bit little-endian ELF executable or PIE for this CPU.
                if (len(data) < 64 or data[:7] != b"\x7fELF\x02\x01\x01"
                        or int.from_bytes(data[16:18], "little") not in (2, 3)
                        or int.from_bytes(data[18:20], "little") != MACHINES[arch]
                        or hashlib.sha256(data).hexdigest() != digest):
                    continue
                yield action, name, data, digest
            except (OSError, ValueError, TypeError, RecursionError):
                continue


def available(root, arch):
    """Return only verified actions. A missing or inaccessible catalog is optional."""
    try:
        return {action: "Install " + name for action, name, _, _ in _entries(root, arch)}
    except (OSError, TypeError, ValueError):
        return {}


def install(root, job, arch, action_id):
    """Re-open the manifest and send exactly the bytes hashed on this request."""
    if not isinstance(action_id, str) or not re.fullmatch("tool-[0-9a-f]{24}", action_id):
        raise station.Rejected(REJECTED)
    try:
        matches = list(_entries(root, arch, action_id))
    except (OSError, TypeError, ValueError):
        raise station.Rejected(REJECTED) from None
    if len(matches) != 1:
        raise station.Rejected(REJECTED)
    _, name, data, digest = matches[0]
    try:
        status = station.send_tool(job, data, name, digest)
    except (station.Rejected, station.Offline, OSError, ValueError, KeyError, TypeError):
        raise station.Rejected(FAILED) from None
    if status == "already-installed":
        return name + " is already installed."
    if status != "installed":
        raise station.Rejected(FAILED)
    return "Installed " + name + " in ~/.local/share/robostore-tools/."
