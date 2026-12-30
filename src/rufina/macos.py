"""The macOS disk layer, built on Apple's diskutil and authopen.

Rufina doesn't run as root here either. diskutil formats removable drives for
the logged-in user, and authopen asks for permission and hands back an open
descriptor when an image has to be written to the raw device.
"""

from __future__ import annotations

import os
import plistlib
import socket
import subprocess
import time

from .disks import DiskError, Drive, NotAuthorized, drive_name, human_size

DISKUTIL = "/usr/sbin/diskutil"
AUTHOPEN = "/usr/libexec/authopen"
FORMATS = {"vfat": "FAT32", "exfat": "ExFAT"}
COULD_NOT_OPEN = "-69877"  # diskutil's error number
BUSY_TRIES = 6
SCHEMES = {"gpt": "GPT", "dos": "MBR"}


def _run(*args: str) -> bytes:
    try:
        done = subprocess.run([DISKUTIL, *args], capture_output=True, stdin=subprocess.DEVNULL)
    except OSError as exc:
        raise DiskError(f"Cannot run diskutil: {exc}") from exc
    if done.returncode:
        text = (done.stderr or done.stdout).decode(errors="replace").strip()
        raise DiskError(text or f"diskutil {args[0]} failed")
    return done.stdout


def _plist(*args: str) -> dict:
    try:
        return plistlib.loads(_run(*args))
    except plistlib.InvalidFileException as exc:
        raise DiskError("diskutil gave an unexpected answer") from exc


class MacDisks:
    # Built-in card readers report "Secure Digital". Everything else is hidden.
    buses = ("USB", "Secure Digital")
    allow_virtual = False  # only the tests use disk images

    def close(self) -> None:
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # -- drives

    def drives(self, hard_drives: bool = False) -> list[Drive]:
        """USB sticks and memory cards that are safe to offer."""
        tree = _plist("list", "-plist")["AllDisksAndPartitions"]
        busy = system_disks(tree)
        found = []
        for disk in tree:
            name = disk["DeviceIdentifier"]
            if name in busy or disk.get("APFSPhysicalStores"):
                continue
            try:
                info = _plist("info", "-plist", name)
            except DiskError:
                continue  # unplugged in the meantime
            drive = self._describe(disk, info, hard_drives)
            if drive:
                found.append(drive)
        return sorted(found, key=lambda d: (len(d.device), d.device))

    def _describe(self, disk: dict, info: dict, hard_drives: bool) -> Drive | None:
        bus = info.get("BusProtocol")
        if bus not in self.buses or not info.get("WholeDisk") or not info.get("WritableMedia"):
            return None
        if info.get("VirtualOrPhysical") == "Virtual" and not self.allow_virtual:
            return None
        # Apple Silicon and other built-in storage must never appear.
        if info.get("Internal") and bus != "Secure Digital":
            return None
        if info.get("OpticalDeviceType") or not info.get("Size"):
            return None
        removable = bool(info.get("RemovableMedia") or bus == "Secure Digital")
        if not removable and not hard_drives:
            return None
        return Drive(
            block=disk["DeviceIdentifier"],
            device=info["DeviceNode"],
            name=drive_name("", info.get("MediaName") or "USB drive"),
            # diskutil has no serial number. The registry path names the port and device.
            serial=info.get("DeviceTreePath", ""),
            size=info["Size"],
            removable=removable,
            contents=_contents(disk),
        )

    def recheck(self, drive: Drive) -> None:
        """Make sure the device still belongs to the drive the user chose."""
        if drive not in self.drives(hard_drives=True):
            raise DiskError(
                f"{drive.title} was unplugged, replaced or taken into use. Nothing was written."
            )

    def release(self, drive: Drive) -> None:
        """Unmount everything on the drive."""
        try:
            _run("unmountDisk", drive.block)
        except DiskError as exc:
            raise DiskError(f"The stick is in use. Close programs using it. ({exc})") from exc

    # -- changes

    def open_exclusive(self, block: str) -> int:
        """Open the raw device for reading and writing and return a descriptor."""
        path = f"/dev/r{block}"
        try:
            return os.open(path, os.O_RDWR | os.O_CLOEXEC)
        except PermissionError:
            return authopen(path)

    def format(self, block: str, scheme: str, fs: str, label: str) -> str:
        """Fill the disk with one formatted partition and return its identifier."""
        before = _identity(block)
        for attempt in range(BUSY_TRIES):
            try:
                _run(
                    "partitionDisk",
                    block,
                    "1",
                    SCHEMES[scheme],
                    FORMATS[fs],
                    label or "USB",
                    "100%",
                )
                break
            except DiskError as exc:
                # macOS may still be looking at the disk just after unmounting it.
                if COULD_NOT_OPEN not in str(exc) or attempt == BUSY_TRIES - 1:
                    raise
            time.sleep(2)
            if _identity(block) != before:
                raise DiskError("The stick was unplugged or replaced. Nothing was written.")
            _run("unmountDisk", block)
        for disk in _plist("list", "-plist", block)["AllDisksAndPartitions"]:
            if disk["DeviceIdentifier"] == block and disk.get("Partitions"):
                # With GPT, diskutil puts an EFI partition in front of ours.
                return disk["Partitions"][-1]["DeviceIdentifier"]
        raise DiskError("The new partition did not appear.")

    def mount(self, block: str) -> str:
        path = _plist("info", "-plist", block).get("MountPoint")
        if not path:
            _run("mount", block)
            path = _plist("info", "-plist", block).get("MountPoint")
        if not path:
            raise DiskError("macOS did not mount the new partition.")
        return path

    def unmount(self, block: str) -> None:
        _run("unmount", block)

    def finish(self, block: str) -> None:
        """Eject, so that macOS doesn't offer to initialise a stick it can't read."""
        try:
            _run("eject", block)
        except DiskError:
            pass  # everything is already written

    def can_format(self, fs: str) -> tuple[bool, str]:
        return fs in FORMATS, "support for it in macOS"


def _identity(block: str) -> tuple:
    info = _plist("info", "-plist", block)
    return tuple(info.get(key) for key in ("DeviceTreePath", "MediaName", "Size"))


def _mounts(disk: dict) -> list[str]:
    entries = [disk, *disk.get("Partitions", []), *disk.get("APFSVolumes", [])]
    return [e["MountPoint"] for e in entries if e.get("MountPoint")]


def system_disks(tree: list[dict]) -> set[str]:
    """Whole disks the running system lives on, including the disks under APFS."""
    parents = {
        p["DeviceIdentifier"]: d["DeviceIdentifier"] for d in tree for p in d.get("Partitions", [])
    }
    busy = set()
    for disk in tree:
        # macOS puts drives that people plug in under /Volumes, and itself elsewhere.
        if all(m.startswith("/Volumes/") for m in _mounts(disk)):
            continue
        busy.add(disk["DeviceIdentifier"])
        for store in disk.get("APFSPhysicalStores", []):
            name = store["DeviceIdentifier"]
            busy.add(parents.get(name, name))
    return busy


def _contents(disk: dict) -> tuple[str, ...]:
    out = []
    for part in disk.get("Partitions") or [disk]:
        label = f'"{part["VolumeName"]}" ' if part.get("VolumeName") else ""
        if part.get("Content") or label:
            out.append(f"{label}{part.get('Content') or 'unknown'}, {human_size(part['Size'])}")
    return tuple(out)


def authopen(path: str) -> int:
    """Have macOS ask for permission and pass back an open descriptor."""
    ours, theirs = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    with ours:
        with theirs:
            process = subprocess.Popen(
                [AUTHOPEN, "-stdoutpipe", "-o", str(os.O_RDWR), path],
                stdin=subprocess.DEVNULL,
                stdout=theirs,
                stderr=subprocess.PIPE,
            )
        try:
            _, fds, _, _ = socket.recv_fds(ours, 1024, 1)
        except OSError:
            fds = []
        error = process.communicate()[1].decode(errors="replace").strip()
    error = error.removeprefix("authopen: ")
    if not fds:
        if error and "cancel" not in error.lower() and "auth" not in error.lower():
            raise DiskError(f"macOS did not open the stick: {error}")
        raise NotAuthorized(
            "Permission was not granted, so nothing was written. If you did allow it, open "
            "System Settings, Privacy & Security, Files and Folders, and let Rufina use "
            "removable volumes."
        )
    os.set_inheritable(fds[0], False)
    return fds[0]
