"""The long-running operations: write an image, copy an installer, format."""

from __future__ import annotations

import hashlib
import os
import threading
from collections.abc import Callable

from . import unattend, wim
from .images import CHUNK, ImageInfo, ImageStream, Mode
from .udf import UdfFile, UdfImage
from .udisks import DiskError, Drive, UDisks, human_size

SYNC_EVERY = 64 << 20
GPT_TAIL = 1 << 20

FILESYSTEMS = {
    "vfat": ("FAT32", 11),
    "exfat": ("exFAT", 15),
    "ntfs": ("NTFS", 32),
    "ext4": ("ext4", 16),
}
GPT_BASIC_DATA = "ebd0a0a2-b9e5-4433-87c0-68b6b72699c7"
GPT_LINUX = "0fc63daf-8483-4772-8e79-3d69d8477de4"
SCHEMES = {"gpt": "GPT", "dos": "MBR"}


class Cancelled(Exception):
    pass


class JobError(Exception):
    pass


class Job:
    """Progress reporting and cancellation, shared by all operations."""

    def __init__(
        self,
        progress: Callable[[str, int, int], None] = lambda phase, done, total: None,
        log: Callable[[str], None] = lambda text: None,
    ):
        self.progress = progress  # total == 0 means "unknown"
        self.log = log
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def check(self) -> None:
        if self._cancel.is_set():
            raise Cancelled


class _Writer:
    """Write to a descriptor, flushing often.

    Without the regular flush the page cache takes gigabytes at once and the
    progress bar reaches 100 % long before the stick is done.
    """

    def __init__(self, fd: int):
        self.fd = fd
        self.done = 0
        self._dirty = 0

    def write(self, data: bytes) -> None:
        view = memoryview(data)
        while view:
            n = os.write(self.fd, view)
            view = view[n:]
        self.done += len(data)
        self._dirty += len(data)
        if self._dirty >= SYNC_EVERY:
            os.fdatasync(self.fd)
            self._dirty = 0


def clean_label(text: str, fs: str) -> str:
    limit = FILESYSTEMS[fs][1]
    if fs == "vfat":
        text = "".join(c if c.isascii() and (c.isalnum() or c in " _-") else "_" for c in text)
        text = text.upper()
    return "".join(c for c in text if c.isprintable())[:limit].strip()


def run(
    udisks: UDisks,
    drive: Drive,
    image: ImageInfo,
    job: Job,
    *,
    scheme: str = "gpt",
    label: str = "",
    verify: bool = True,
    options: unattend.WindowsOptions | None = None,
) -> None:
    if image.mode is Mode.RAW:
        write_raw(udisks, drive, image, job, verify=verify)
    else:
        write_files(
            udisks, drive, image, job,
            scheme=scheme, label=label, verify=verify, options=options,
        )  # fmt: skip


# -- raw images


def write_raw(
    udisks: UDisks, drive: Drive, image: ImageInfo, job: Job, *, verify: bool = True
) -> None:
    if image.size is not None and image.size > drive.size:
        raise JobError(
            f"The image needs {human_size(image.size)} but the stick has {human_size(drive.size)}."
        )
    with ImageStream(image.path) as stream:
        udisks.recheck(drive)
        udisks.release(drive)
        job.check()
        job.log(f"Opening {drive.device}")
        fd = udisks.open_exclusive(drive.block)
        try:
            size, digest = _copy_raw(stream, fd, drive.size, image.file_size, job)
            job.log(f"Wrote {human_size(size)}, SHA-256 {digest}")
            if verify:
                _verify_raw(fd, size, digest, job)
        finally:
            os.close(fd)
    udisks.rescan(drive.block)


def _copy_raw(stream, fd: int, capacity: int, file_size: int, job: Job) -> tuple[int, str]:
    actual = os.lseek(fd, 0, os.SEEK_END)
    if actual != capacity:
        raise JobError("The device changed size. Nothing was written.")
    # Remove a stale backup GPT, which could resurrect the old partitions.
    os.lseek(fd, max(0, capacity - GPT_TAIL), os.SEEK_SET)
    os.write(fd, bytes(min(GPT_TAIL, capacity)))
    os.lseek(fd, 0, os.SEEK_SET)

    writer, sha = _Writer(fd), hashlib.sha256()
    while True:
        job.check()
        data = stream.read(CHUNK)
        if not data:
            break
        if writer.done + len(data) > capacity:
            raise JobError("The unpacked image is larger than the stick.")
        writer.write(data)
        sha.update(data)
        job.progress("Writing", stream.position, file_size)
    job.progress("Flushing", 0, 0)
    os.fsync(fd)
    return writer.done, sha.hexdigest()


def _verify_raw(fd: int, size: int, digest: str, job: Job) -> None:
    # Drop cached pages so that the data really comes from the stick.
    os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
    os.lseek(fd, 0, os.SEEK_SET)
    if _hash_fd(fd, size, job, 0, size) != digest:
        raise JobError(
            "Verification failed: the stick returned different data than was written. "
            "It may be worn out or have a fake capacity."
        )
    job.log("Verified: the stick matches the image")


def _hash_fd(fd: int, size: int, job: Job, base: int, total: int) -> str:
    sha, done = hashlib.sha256(), 0
    while done < size:
        job.check()
        data = os.read(fd, min(CHUNK, size - done))
        if not data:
            break
        sha.update(data)
        done += len(data)
        job.progress("Verifying", base + done, total)
    return sha.hexdigest()


# -- formatting


def _prepare(udisks: UDisks, drive: Drive, scheme: str, fs: str, label: str, job: Job) -> str:
    ok, missing = udisks.can_format(fs)
    if not ok:
        name = FILESYSTEMS[fs][0]
        raise JobError(f"Cannot create {name}: {missing or 'a required program'} is not installed.")
    label = clean_label(label, fs)
    udisks.recheck(drive)
    udisks.release(drive)
    job.check()
    job.progress("Partitioning", 0, 0)
    job.log(f"Creating the partition table on {drive.device}: {SCHEMES[scheme]}")
    udisks.create_table(drive.block, scheme)
    if scheme == "gpt":
        part_type = GPT_LINUX if fs == "ext4" else GPT_BASIC_DATA
    else:
        part_type = {"vfat": "0x0c", "ext4": "0x83"}.get(fs, "0x07")
    job.progress("Formatting", 0, 0)
    job.log(f"Formatting the partition as {FILESYSTEMS[fs][0]}")
    return udisks.create_partition(drive.block, part_type, fs, label)


def format_drive(
    udisks: UDisks, drive: Drive, job: Job, *, scheme: str, fs: str, label: str = ""
) -> None:
    _prepare(udisks, drive, scheme, fs, label, job)


# -- installers copied file by file


def write_files(
    udisks: UDisks,
    drive: Drive,
    image: ImageInfo,
    job: Job,
    *,
    scheme: str = "gpt",
    label: str = "",
    verify: bool = True,
    options: unattend.WindowsOptions | None = None,
) -> None:
    with open(image.path, "rb") as fh:
        udf = UdfImage(fh)
        # Plan everything first: a problem here must not cost the user their data.
        plan = plan_files(fh, udf, job)
        if options and image.windows:
            text = unattend.build(options, image.arch).encode()
            plan = [p for p in plan if p[0].lower() != "autounattend.xml"]
            plan.append(("autounattend.xml", len(text), lambda: iter([text])))
        total = sum(size for _, size, _ in plan)
        needed = total + (32 << 20) + len(plan) * (32 << 10)
        if needed > drive.size:
            raise JobError(
                f"This needs a stick of at least {human_size(needed)}; "
                f"the selected one has {human_size(drive.size)}."
            )

        partition = _prepare(udisks, drive, scheme, "vfat", label or image.label, job)
        target = udisks.mount(partition)
        job.log(f"Copying {len(plan)} files to {target}")
        try:
            for name in udf.dirs:
                os.makedirs(os.path.join(target, name), exist_ok=True)
            copy_plan(plan, target, total, job, verify)
        except BaseException:
            try:
                udisks.unmount(partition)
            except DiskError:
                pass  # the original error matters more
            raise
        job.progress("Flushing", 0, 0)
        udisks.unmount(partition)


Plan = list[tuple[str, int, Callable]]


def plan_files(fh, udf: UdfImage, job: Job) -> Plan:
    """List (path, size, chunks) for everything that goes on the stick."""

    def whole(entry: UdfFile):
        return lambda: entry.read(fh)

    plan: Plan = []
    for entry in udf.files.values():
        if entry.size <= wim.FAT_MAX:
            plan.append((entry.path, entry.size, whole(entry)))
            continue
        folder, _, name = entry.path.rpartition("/")
        stem, _, ext = name.rpartition(".")
        if ext.lower() not in ("wim", "esd"):
            raise JobError(f"{entry.path} is over 4 GiB, which FAT32 cannot hold.")

        def read_at(offset: int, length: int, entry: UdfFile = entry):
            return entry.read(fh, offset, length)

        parts = wim.plan_split(read_at, stem)
        job.log(f"{entry.path} is {human_size(entry.size)}; splitting it into {len(parts)} parts")
        for part in parts:
            path = f"{folder}/{part.name}" if folder else part.name
            if udf.find(path):
                raise JobError(f"The image already contains {path}.")
            plan.append((path, part.size, lambda part=part: part.stream(read_at)))
    return plan


def copy_plan(plan: Plan, target: str, total: int, job: Job, verify: bool) -> None:
    hashes, done = {}, 0
    for name, size, chunks in plan:
        path = os.path.join(target, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        sha = hashlib.sha256()
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o644)
        try:
            writer = _Writer(fd)
            for data in chunks():
                job.check()
                writer.write(data)
                sha.update(data)
                job.progress("Copying", done + writer.done, total)
            if writer.done != size:
                raise JobError(f"{name}: expected {size} bytes, got {writer.done}")
            if size >= CHUNK:
                os.fsync(fd)
        finally:
            os.close(fd)
        hashes[name] = sha.hexdigest()
        done += size
    job.progress("Flushing", 0, 0)
    fd = os.open(target, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    if not verify:
        return
    done = 0
    for name, size, _ in plan:
        fd = os.open(os.path.join(target, name), os.O_RDONLY | os.O_CLOEXEC)
        try:
            os.fsync(fd)
            os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
            if _hash_fd(fd, size, job, done, total) != hashes[name]:
                raise JobError(f"Verification failed: {name} differs on the stick.")
        finally:
            os.close(fd)
        done += size
    job.log(f"Verified {len(plan)} files")
