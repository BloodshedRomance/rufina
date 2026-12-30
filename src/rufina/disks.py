"""What the disk layers for Linux and macOS have in common."""

from __future__ import annotations

import sys
from dataclasses import dataclass, field


class DiskError(Exception):
    pass


class NotAuthorized(DiskError):
    pass


@dataclass(frozen=True)
class Drive:
    block: str  # how the disk layer refers to the whole disk
    device: str  # what to show the user, such as /dev/sdb
    name: str
    serial: str
    size: int
    removable: bool  # False for USB hard drives and SSDs
    contents: tuple[str, ...] = field(default=(), compare=False)

    @property
    def title(self) -> str:
        return f"{self.name} ({human_size(self.size)}) [{self.device}]"


def human_size(n: float) -> str:
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1000:
            return f"{n:.0f} {unit}" if unit == "bytes" or n >= 100 else f"{n:.1f} {unit}"
        n /= 1000
    return f"{n:.1f} TB"


def drive_name(vendor: str, model: str) -> str:
    if model.lower().startswith(vendor.lower()):
        return model.strip() or "USB drive"
    return f"{vendor} {model}".strip()


def open_disks():
    """Connect to this system's disk layer. Not thread safe: use one per thread."""
    if sys.platform == "darwin":
        from .macos import MacDisks

        return MacDisks()
    from .udisks import UDisks

    return UDisks()


def filesystems() -> tuple[str, ...]:
    """The file systems this system can create."""
    return ("vfat", "exfat") if sys.platform == "darwin" else ("vfat", "exfat", "ntfs", "ext4")
