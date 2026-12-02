"""Read-only status collection for the Mythra Storage Manager dashboard.

The dashboard deliberately uses fixed commands and fixed filesystem locations.
It does not invoke sudo, accept arbitrary paths, or modify Samba or storage.
"""

import json
import shutil
import socket
import subprocess


CONFIG_FILES = ("/etc/samba/smb.conf", "/etc/samba/shares.conf")
STORAGE_MOUNTS = (
    ("Users (parent export)", "/srv/mythra/users"),
    ("Cici (private export)", "/srv/mythra/users/ciarak"),
    ("David (private export)", "/srv/mythra/users/davidb"),
    ("Shared (parent export)", "/srv/mythra/shared"),
    ("Shared Photos (nested export)", "/srv/mythra/shared/shared-photos"),
    ("Public", "/srv/mythra/public"),
    ("Family", "/srv/mythra/family"),
)
COMMAND_TIMEOUT_SECONDS = 3
SYSTEM_EXECUTABLE_PATH = (
    "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
)


def _samba_binary_installed():
    """Find smbd in standard system and administrative executable paths."""
    return shutil.which("smbd", path=SYSTEM_EXECUTABLE_PATH) is not None


def _run_read_only(command):
    """Run a fixed, read-only system command with a strict timeout."""
    try:
        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            check=False,
            timeout=COMMAND_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.SubprocessError):
        return None


def parse_share_config(content):
    """Return named Samba shares and paths parsed from config text."""
    shares = []
    current = None
    ignored_sections = {"global", "homes", "printers", "print$"}

    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(("#", ";")):
            continue

        if line.startswith("[") and line.endswith("]"):
            if current and current.get("path"):
                shares.append(current)
            name = line[1:-1].strip()
            current = None if name.lower() in ignored_sections else {"name": name}
            continue

        if current is not None and "=" in line:
            key, value = (part.strip() for part in line.split("=", 1))
            if key.lower() == "path":
                current["path"] = value

    if current and current.get("path"):
        shares.append(current)

    return shares


def _read_share_inventory():
    shares_by_name = {}
    readable_files = 0
    errors = []

    for config_path in CONFIG_FILES:
        try:
            with open(config_path, "r", encoding="utf-8") as config_file:
                content = config_file.read()
            readable_files += 1
        except FileNotFoundError:
            # shares.conf is optional when all shares live in smb.conf.
            if config_path == CONFIG_FILES[0]:
                errors.append("Main Samba configuration is missing")
            continue
        except (OSError, UnicodeError):
            errors.append("A Samba configuration file could not be read")
            continue

        for share in parse_share_config(content):
            shares_by_name[share["name"]] = share

    if readable_files == 0:
        return {"status": "unavailable", "items": [], "message": "; ".join(errors)}

    items = sorted(shares_by_name.values(), key=lambda item: item["name"].lower())
    return {
        "status": "partial" if errors else "available",
        "items": items,
        "message": "; ".join(errors),
    }


def _get_service_status(unit_name):
    """Read a systemd unit state without escalating privileges."""
    if shutil.which("systemctl") is None:
        return "unknown"

    result = _run_read_only(["systemctl", "is-active", unit_name])
    if result is None:
        return "unknown"

    state = (result.stdout or "").strip().lower()
    known_states = {
        "active",
        "inactive",
        "failed",
        "activating",
        "deactivating",
        "reloading",
        "unknown",
    }
    return state if state in known_states else "unknown"


def _parse_findmnt_result(stdout):
    """Prefer the real NFS mount when findmnt also reports an autofs layer."""
    try:
        payload = json.loads(stdout)
        filesystems = payload.get("filesystems", [])
        if not filesystems:
            return None

        # systemd automounts can expose both an autofs record and the actual
        # NFS mount at the same target. Prefer NFS so health and capacity are
        # attributed to the storage filesystem rather than the automount stub.
        for filesystem in filesystems:
            fstype = filesystem.get("fstype", "")
            if isinstance(fstype, str) and fstype.lower().startswith("nfs"):
                return filesystem

        return filesystems[0]
    except (TypeError, ValueError, AttributeError):
        return None


def _parse_df_usage(stdout):
    """Parse byte counts from df output; return None for incomplete output."""
    lines = (stdout or "").strip().splitlines()
    if len(lines) < 2:
        return None

    values = lines[-1].split()
    if len(values) < 4:
        return None

    try:
        total = int(values[0])
        used = int(values[1])
        available = int(values[2])
        percent_used = float(values[3].rstrip("%"))
    except (TypeError, ValueError):
        return None

    return {
        "total_bytes": total,
        "used_bytes": used,
        "available_bytes": available,
        "percent_used": percent_used,
    }


def _get_mount_status(name, path):
    result = _run_read_only(
        [
            "findmnt",
            "--kernel",
            "--json",
            "--mountpoint",
            path,
            "--output",
            "TARGET,SOURCE,FSTYPE,OPTIONS",
        ]
    )

    if result is None or result.returncode != 0:
        return {
            "name": name,
            "path": path,
            "status": "unavailable",
            "source": None,
            "filesystem": None,
            "total_bytes": None,
            "used_bytes": None,
            "available_bytes": None,
            "percent_used": None,
        }

    record = _parse_findmnt_result(result.stdout)
    if not record:
        return {
            "name": name,
            "path": path,
            "status": "unknown",
            "source": None,
            "filesystem": None,
            "total_bytes": None,
            "used_bytes": None,
            "available_bytes": None,
            "percent_used": None,
        }

    filesystem = record.get("fstype")
    is_nfs = isinstance(filesystem, str) and filesystem.startswith("nfs")
    usage = None
    if is_nfs:
        usage_result = _run_read_only(
            ["df", "-B1", "--output=size,used,avail,pcent", path]
        )
        if usage_result is not None and usage_result.returncode == 0:
            usage = _parse_df_usage(usage_result.stdout)
    if usage is None:
        total = used = available = percent_used = None
    else:
        total = usage["total_bytes"]
        used = usage["used_bytes"]
        available = usage["available_bytes"]
        percent_used = usage["percent_used"]

    return {
        "name": name,
        "path": path,
        "status": "mounted" if is_nfs else "unexpected-filesystem",
        "source": record.get("source"),
        "filesystem": filesystem,
        "total_bytes": total,
        "used_bytes": used,
        "available_bytes": available,
        "percent_used": percent_used,
    }


def _count_json_items(value):
    if isinstance(value, (list, dict)):
        return len(value)
    return None


def _get_smb_sessions():
    """Read session count from smbstatus JSON; never return a fake zero."""
    if shutil.which("smbstatus") is None:
        return {"status": "unavailable", "count": None}

    result = _run_read_only(["smbstatus", "--json"])
    if result is None or result.returncode != 0:
        return {"status": "unavailable", "count": None}

    try:
        payload = json.loads(result.stdout or "")
    except (TypeError, ValueError):
        return {"status": "unknown", "count": None}

    count = _count_json_items(payload.get("sessions"))
    if count is None:
        return {"status": "unknown", "count": None}

    return {"status": "available", "count": count}


def _get_uptime_seconds():
    try:
        with open("/proc/uptime", "r", encoding="ascii") as uptime_file:
            return int(float(uptime_file.read().split()[0]))
    except (OSError, ValueError, IndexError):
        return None


def get_dashboard_data():
    """Collect read-only dashboard data for Mythra and its NFS mounts."""
    samba_installed = _samba_binary_installed()
    smbd_status = _get_service_status("smbd") if samba_installed else "not-installed"
    nmbd_status = _get_service_status("nmbd") if samba_installed else "not-installed"

    mounts = [_get_mount_status(name, path) for name, path in STORAGE_MOUNTS]
    mounted_count = sum(1 for mount in mounts if mount["status"] == "mounted")
    shares = _read_share_inventory()

    return {
        "host": socket.gethostname(),
        "uptime_seconds": _get_uptime_seconds(),
        "samba": {
            "installed": samba_installed,
            "smbd": smbd_status,
            "nmbd": nmbd_status,
        },
        "shares": shares,
        "share_count": len(shares["items"]),
        "sessions": _get_smb_sessions(),
        "storage": {
            "status": "available" if mounted_count == len(mounts) else "partial",
            "mounted_count": mounted_count,
            "mount_count": len(mounts),
            "mounts": mounts,
        },
        "activity": {
            "status": "not-configured",
            "message": (
                "Application audit history will appear here after audit logging is implemented."
            ),
        },
    }
