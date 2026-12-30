"""Talk to UDisks2 over D-Bus.

All privileged work happens inside UDisks. The application itself never runs
as root; polkit asks the user for permission when it is needed.
"""

from __future__ import annotations

import os

from jeepney import DBusAddress, HeaderFields, MessageType, new_method_call
from jeepney.io.blocking import open_dbus_connection

from .disks import DiskError, Drive, NotAuthorized, drive_name, human_size

BUS = "org.freedesktop.UDisks2"
ROOT = "/org/freedesktop/UDisks2"
I_BLOCK = BUS + ".Block"
I_DRIVE = BUS + ".Drive"
I_FS = BUS + ".Filesystem"
I_TABLE = BUS + ".PartitionTable"
I_PART = BUS + ".Partition"
I_CRYPT = BUS + ".Encrypted"
I_LOOP = BUS + ".Loop"

GPT_BASIC_DATA = "ebd0a0a2-b9e5-4433-87c0-68b6b72699c7"
GPT_LINUX = "0fc63daf-8483-4772-8e79-3d69d8477de4"

# Anything mounted here belongs to the running system. Other places
# (/run/media, /media, /mnt, ...) are where people mount their own sticks.
SYSTEM_MOUNTS = ("/boot", "/efi", "/usr", "/var", "/home", "/etc", "/opt", "/srv", "/nix",
                 "/root", "/tmp", "/sysroot", "/ostree", "/run/archiso", "/run/live",
                 "/run/initramfs", "/cdrom", "/iso")  # fmt: skip


def is_system_mount(path: str) -> bool:
    return path == "/" or any(path == m or path.startswith(m + "/") for m in SYSTEM_MOUNTS)


def _path(raw: bytes) -> str:
    return os.fsdecode(raw.rstrip(b"\0"))


class UDisks:
    """One connection. Not thread safe: create one per thread."""

    def __init__(self):
        try:
            self._conn = open_dbus_connection(bus="SYSTEM", enable_fds=True)
        except OSError as exc:
            raise DiskError(f"Cannot reach the system D-Bus: {exc}") from exc

    def close(self) -> None:
        self._conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def call(self, path: str, iface: str, method: str, sig: str = "", args: tuple = ()):
        address = DBusAddress(path, bus_name=BUS, interface=iface)
        # No timeout: this includes the time the user takes to type a password.
        reply = self._conn.send_and_get_reply(new_method_call(address, method, sig, args))
        if reply.header.message_type == MessageType.error:
            name = reply.header.fields.get(HeaderFields.error_name, "")
            text = str(reply.body[0]) if reply.body else name
            if "NotAuthorized" in name:
                raise NotAuthorized("Permission was not granted, so nothing further was done.")
            if "ServiceUnknown" in name or "NameHasNoOwner" in name:
                raise DiskError("UDisks2 is not running. Install the udisks2 package.")
            raise DiskError(text)
        return reply.body[0] if len(reply.body) == 1 else reply.body

    def objects(self) -> dict[str, dict[str, dict]]:
        tree = self.call(ROOT, "org.freedesktop.DBus.ObjectManager", "GetManagedObjects")
        return {
            path: {i: {k: v[1] for k, v in props.items()} for i, props in ifaces.items()}
            for path, ifaces in tree.items()
        }

    # -- drives

    def drives(self, hard_drives: bool = False) -> list[Drive]:
        """USB sticks and memory cards that are safe to offer."""
        tree = self.objects()
        swaps = _swap_devices()
        found = []
        for path, ifaces in tree.items():
            block = ifaces.get(I_BLOCK)
            if not block or I_PART in ifaces or I_LOOP in ifaces:
                continue
            drive = tree.get(block["Drive"], {}).get(I_DRIVE)
            if not drive or drive["ConnectionBus"] not in ("usb", "sdio"):
                continue
            # HintSystem covers built-in eMMC, which also reports "sdio".
            if block["HintSystem"] or block["ReadOnly"] or drive["Optical"] or not block["Size"]:
                continue
            removable = bool(drive["MediaRemovable"] or drive["ConnectionBus"] == "sdio")
            if not removable and not hard_drives:
                continue
            if self._used_by_system(tree, path, swaps):
                continue
            name = drive_name(drive["Vendor"], drive["Model"])
            found.append(
                Drive(path, _path(block["Device"]), name, drive["Serial"], block["Size"],
                      removable, _contents(tree, path))
            )  # fmt: skip
        return sorted(found, key=lambda d: d.device)

    def _used_by_system(self, tree: dict, disk: str, swaps: set[str]) -> bool:
        names = {_path(tree[disk][I_BLOCK]["Device"]).rsplit("/", 1)[-1]}
        names |= {
            _path(i[I_BLOCK]["Device"]).rsplit("/", 1)[-1]
            for i in tree.values()
            if I_PART in i and I_BLOCK in i and i[I_PART]["Table"] == disk
        }
        # Follow device mapper, RAID and so on up from the partitions.
        todo = list(names)
        while todo:
            try:
                above = os.listdir(f"/sys/class/block/{todo.pop()}/holders")
            except OSError:
                continue
            todo += [n for n in above if n not in names]
            names.update(above)
        if names & swaps:
            return True
        for ifaces in tree.values():
            if I_BLOCK in ifaces and _path(ifaces[I_BLOCK]["Device"]).rsplit("/", 1)[-1] in names:
                mounts = ifaces.get(I_FS, {}).get("MountPoints", [])
                if any(is_system_mount(_path(m)) for m in mounts):
                    return True
        return False

    def recheck(self, drive: Drive) -> None:
        """Make sure the device node still belongs to the drive the user chose."""
        if drive not in self.drives(hard_drives=True):
            raise DiskError(
                f"{drive.title} was unplugged, replaced or taken into use. Nothing was written."
            )

    def release(self, drive: Drive) -> None:
        """Unmount and lock everything on the drive."""
        tree = self.objects()
        members = [
            p for p, i in tree.items()
            if p == drive.block or i.get(I_PART, {}).get("Table") == drive.block
        ]  # fmt: skip
        for path in members:
            clear = tree[path].get(I_CRYPT, {}).get("CleartextDevice", "/")
            if clear != "/":
                self._unmount_all(clear, tree)
                self.call(path, I_CRYPT, "Lock", "a{sv}", ({},))
            self._unmount_all(path, tree)

    def _unmount_all(self, path: str, tree: dict) -> None:
        # A file system can be mounted several times; each call drops one.
        for _ in tree.get(path, {}).get(I_FS, {}).get("MountPoints", []):
            try:
                self.call(path, I_FS, "Unmount", "a{sv}", ({},))
            except NotAuthorized:
                raise
            except DiskError as exc:
                raise DiskError(f"The stick is in use. Close programs using it. ({exc})") from exc

    # -- changes

    def open_exclusive(self, block: str) -> int:
        """Open the raw device for reading and writing and return a descriptor."""
        options = {"flags": ("i", os.O_EXCL | os.O_CLOEXEC)}
        fd = self.call(block, I_BLOCK, "OpenDevice", "sa{sv}", ("rw", options))
        return fd.to_raw_fd()

    def format(self, block: str, scheme: str, fs: str, label: str) -> str:
        """Fill the disk with one formatted partition and return its object path."""
        self.call(block, I_BLOCK, "Format", "sa{sv}", (scheme, {}))
        if scheme == "gpt":
            part_type = GPT_LINUX if fs == "ext4" else GPT_BASIC_DATA
        else:
            part_type = {"vfat": "0x0c", "ext4": "0x83"}.get(fs, "0x07")
        options = {"label": ("s", label)}
        if fs == "ext4":
            options["take-ownership"] = ("b", True)
        return self.call(
            block, I_TABLE, "CreatePartitionAndFormat", "ttssa{sv}sa{sv}",
            (1 << 20, 0, part_type, "", {}, fs, options),
        )  # fmt: skip

    def mount(self, block: str) -> str:
        return self.call(block, I_FS, "Mount", "a{sv}", ({},))

    def unmount(self, block: str) -> None:
        self.call(block, I_FS, "Unmount", "a{sv}", ({},))

    def finish(self, block: str) -> None:
        """Make the system notice what was written."""
        self.call(block, I_BLOCK, "Rescan", "a{sv}", ({},))

    def can_format(self, fs: str) -> tuple[bool, str]:
        """Return whether UDisks can create fs, and the missing program if not."""
        ok, missing = self.call(ROOT + "/Manager", BUS + ".Manager", "CanFormat", "s", (fs,))
        return ok, missing


def _contents(tree: dict, disk: str) -> tuple[str, ...]:
    """Describe what is on the disk, for the confirmation dialog."""
    out = []
    for path, ifaces in sorted(tree.items()):
        block = ifaces.get(I_BLOCK)
        if not block:
            continue
        if ifaces.get(I_PART, {}).get("Table") == disk or (path == disk and block["IdUsage"]):
            kind = block["IdType"] or "unknown"
            label = f'"{block["IdLabel"]}" ' if block["IdLabel"] else ""
            out.append(f"{label}{kind}, {human_size(block['Size'])}")
    return tuple(out)


def _swap_devices() -> set[str]:
    try:
        with open("/proc/swaps") as fh:
            lines = fh.read().splitlines()[1:]
    except OSError:
        return set()
    return {os.path.realpath(line.split()[0]).rsplit("/", 1)[-1] for line in lines if line}
