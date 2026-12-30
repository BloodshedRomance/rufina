"""Work out what an image file is and how it should be written."""

from __future__ import annotations

import bz2
import gzip
import hashlib
import io
import lzma
import os
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum

from .udf import UdfError, UdfImage

CHUNK = 4 << 20
SUFFIXES = ["iso", "img", "raw", "bin", "wic", "usb", "dd", "gz", "xz", "bz2", "zst", "zip"]


class ImageError(Exception):
    pass


class Mode(Enum):
    RAW = "Write the image as it is (DD)"
    FILES = "Copy the files to a FAT32 partition (UEFI)"


@dataclass
class ImageInfo:
    path: str
    file_size: int
    mode: Mode
    description: str
    size: int | None  # bytes that land on the stick; None if compressed
    label: str = ""
    compression: str = ""
    warning: str = ""
    windows: bool = False
    arch: str = "amd64"


def _compression(head: bytes) -> str:
    for magic, name in (
        (b"\x1f\x8b", "gzip"),
        (b"\xfd7zXZ\0", "xz"),
        (b"BZh", "bzip2"),
        (b"\x28\xb5\x2f\xfd", "zstd"),
        (b"PK\x03\x04", "zip"),
    ):
        if head.startswith(magic):
            return name
    return ""


class ImageStream:
    """Sequential reader over an image, unpacking it if needed.

    `position` is how far into the file on disk we are, which gives usable
    progress even when the unpacked size is unknown.
    """

    def __init__(self, path: str):
        self._raw = open(path, "rb")
        try:
            self.compression = _compression(self._raw.read(8))
            self._raw.seek(0)
            self._fh = self._unpacked()
        except BaseException:
            self._raw.close()
            raise

    def _unpacked(self):
        kind = self.compression
        if kind == "gzip":
            return gzip.GzipFile(fileobj=self._raw)
        if kind == "xz":
            return lzma.LZMAFile(self._raw)
        if kind == "bzip2":
            return bz2.BZ2File(self._raw)
        if kind == "zstd":
            try:
                from compression import zstd
            except ImportError:
                raise ImageError(
                    "Reading .zst images needs Python 3.14 or newer. "
                    "Unpack the image first with: unzstd FILE"
                ) from None
            return zstd.ZstdFile(self._raw)
        if kind == "zip":
            try:
                archive = zipfile.ZipFile(self._raw)
            except zipfile.BadZipFile as exc:
                raise ImageError("The zip file is damaged") from exc
            members = [m for m in archive.infolist() if not m.is_dir()]
            if len(members) != 1:
                raise ImageError("The zip file must contain exactly one disk image")
            return archive.open(members[0])
        return self._raw

    @property
    def position(self) -> int:
        return self._raw.tell()

    def read(self, n: int) -> bytes:
        """Return exactly n bytes, or fewer only at the end."""
        out = bytearray()
        try:
            while len(out) < n:
                data = self._fh.read(n - len(out))
                if not data:
                    break
                out += data
        except (EOFError, lzma.LZMAError, zipfile.BadZipFile, ValueError) as exc:
            raise ImageError(f"The compressed image is damaged: {exc}") from exc
        except OSError as exc:
            if self.compression and exc.errno is None:
                raise ImageError(f"The compressed image is damaged: {exc}") from exc
            raise
        except Exception as exc:
            if type(exc).__name__ in ("ZstdError", "error"):
                raise ImageError(f"The compressed image is damaged: {exc}") from exc
            raise
        return bytes(out)

    def close(self) -> None:
        self._fh.close()
        self._raw.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def _has_partitions(head: bytes) -> bool:
    if head[510:512] != b"\x55\xaa":
        return False
    return any(head[446 + 16 * i + 4] for i in range(4))


def probe(path: str) -> ImageInfo:
    file_size = os.path.getsize(path)
    if not os.path.isfile(path):
        raise ImageError("Choose a regular file")
    with ImageStream(path) as stream:
        compression = stream.compression
        head = stream.read(64 << 10)
    if len(head) < 512:
        raise ImageError("The file is too small to be a disk image")

    bootable = _has_partitions(head)
    is_iso = head[32769:32774] == b"CD001"
    label = head[32808:32840].decode("ascii", "replace").strip("\0 ") if is_iso else ""
    info = ImageInfo(
        path,
        file_size,
        Mode.RAW,
        "",
        None if compression else file_size,
        label,
        compression,
    )

    if not bootable and not compression:
        with open(path, "rb") as fh:
            if UdfImage.detect(fh):
                try:
                    udf = UdfImage(fh)
                except UdfError as exc:
                    raise ImageError(f"Cannot read this ISO: {exc}") from exc
                if _describe_udf(info, udf):
                    return info

    if is_iso and bootable:
        info.description = "Hybrid ISO image"
    elif is_iso:
        info.description = "ISO image without USB boot support"
        info.warning = (
            "This ISO was made for optical discs and has no USB boot data, so the stick "
            "will probably not start a computer."
        )
        if compression:
            info.warning += " If it is a Windows ISO, unpack it first."
    elif bootable:
        info.description = "Disk image"
    else:
        info.description = "Unknown data"
        info.warning = "No partition table was found. This may not be a disk image."
    if compression:
        info.description += f", {compression} compressed"
    return info


def _describe_udf(info: ImageInfo, udf: UdfImage) -> bool:
    for name, arch in (("x64", "amd64"), ("aa64", "arm64"), ("ia32", "x86")):
        if udf.find(f"efi/boot/boot{name}.efi"):
            info.arch = arch
            break
    else:
        return False
    info.windows = bool(
        udf.find("sources/boot.wim")
        and any(udf.find(f"sources/install.{ext}") for ext in ("wim", "esd", "swm"))
    )
    info.mode = Mode.FILES
    info.size = sum(f.size for f in udf.files.values())
    info.label = udf.label
    kind = "Windows installer" if info.windows else "UEFI boot ISO"
    info.description = f"{kind} ({info.arch})"
    return True


def checksums(
    path: str,
    progress: Callable[[int, int], None] = lambda done, total: None,
    names: tuple[str, ...] = ("md5", "sha1", "sha256", "sha512"),
) -> dict[str, str]:
    hashes = {n: hashlib.new(n, usedforsecurity=False) for n in names}
    total, done = os.path.getsize(path), 0
    with io.FileIO(path) as fh:
        while data := fh.read(CHUNK):
            for h in hashes.values():
                h.update(data)
            done += len(data)
            progress(done, total)
    return {n: h.hexdigest() for n, h in hashes.items()}
