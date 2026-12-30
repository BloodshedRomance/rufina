"""Minimal read-only UDF reader.

Windows install images keep their real contents in a UDF 1.02 file system.
Reading it directly means the ISO never has to be mounted, which would need
a loop device and an extra administrator prompt.

Only the subset used by such images is supported: 2048-byte sectors and a
type 1 (physical) partition map. Anything else raises UdfError.
"""

from __future__ import annotations

import struct
from collections.abc import Iterator
from dataclasses import dataclass, field

SECTOR = 2048
MAX_DEPTH = 64
MAX_DIR_BYTES = 64 << 20


class UdfError(Exception):
    pass


@dataclass
class UdfFile:
    path: str  # relative, "/" separated, spelled as in the image
    size: int
    # (absolute byte offset or None for a hole, length)
    extents: list[tuple[int | None, int]] = field(default_factory=list)
    inline: bytes | None = None

    def read(self, fh, offset: int = 0, length: int | None = None) -> Iterator[bytes]:
        """Yield the bytes of [offset, offset + length) in chunks."""
        if length is None:
            length = self.size - offset
        if offset < 0 or length < 0 or offset + length > self.size:
            raise UdfError(f"read outside {self.path}")
        if self.inline is not None:
            yield self.inline[offset : offset + length]
            return
        for start, size in self.extents:
            if length == 0:
                return
            if offset >= size:
                offset -= size
                continue
            take = min(size - offset, length)
            length -= take
            if start is not None:
                fh.seek(start + offset)
            offset = 0
            while take:
                n = min(take, 4 << 20)
                data = bytes(n) if start is None else fh.read(n)
                if len(data) != n:
                    raise UdfError("The image is truncated")
                yield data
                take -= n
        if length:
            raise UdfError(f"{self.path}: extents are shorter than the file size")

    def read_all(self, fh, offset: int = 0, length: int | None = None) -> bytes:
        return b"".join(self.read(fh, offset, length))


def _dstring(raw: bytes) -> str:
    if not raw:
        return ""
    if raw[0] == 8:
        return raw[1:].decode("latin-1")
    if raw[0] == 16:
        return raw[1 : 1 + (len(raw) - 1) // 2 * 2].decode("utf-16-be", "replace")
    raise UdfError("unknown character set in a UDF name")


class UdfImage:
    def __init__(self, fh):
        self.fh = fh
        self.label = ""
        self.files: dict[str, UdfFile] = {}  # keyed by lower-case path
        self.dirs: list[str] = []
        try:
            root = self._read_volume()
            self._walk(root, "", 0, set())
        except (struct.error, IndexError) as exc:
            raise UdfError("damaged UDF structure") from exc

    @staticmethod
    def detect(fh) -> bool:
        """True if the volume recognition sequence announces UDF."""
        for sector in range(16, 48):
            fh.seek(sector * SECTOR + 1)
            if fh.read(5) in (b"NSR02", b"NSR03"):
                return True
        return False

    def find(self, path: str) -> UdfFile | None:
        return self.files.get(path.lower())

    # -- volume structure

    def _at(self, offset: int, length: int) -> bytes:
        self.fh.seek(offset)
        data = self.fh.read(length)
        if len(data) != length:
            raise UdfError("The image is truncated")
        return data

    def _tagged(self, offset: int, length: int = SECTOR) -> tuple[int, bytes]:
        data = self._at(offset, length)
        if sum(data[:4] + data[5:16]) & 0xFF != data[4]:
            raise UdfError("bad UDF descriptor checksum")
        return struct.unpack_from("<H", data)[0], data

    def _read_volume(self) -> int:
        tag, anchor = self._tagged(256 * SECTOR)
        if tag != 2:
            raise UdfError("no UDF anchor")
        length, location = struct.unpack_from("<II", anchor, 16)
        partitions: dict[int, int] = {}
        volume = None
        for i in range(min(length // SECTOR, 64)):
            tag, desc = self._tagged((location + i) * SECTOR)
            if tag == 5:
                number = struct.unpack_from("<H", desc, 22)[0]
                partitions[number] = struct.unpack_from("<I", desc, 188)[0]
            elif tag == 6:
                volume = desc
            elif tag == 8:
                break
        if volume is None:
            raise UdfError("no UDF logical volume")
        if struct.unpack_from("<I", volume, 212)[0] != SECTOR:
            raise UdfError("unsupported UDF block size")
        raw = volume[84:212]
        self.label = _dstring(raw[: raw[127]]).strip("\0 ") if raw[127] else ""
        map_type, _, _, number = struct.unpack_from("<BBHH", volume, 440)
        if map_type != 1 or number not in partitions:
            raise UdfError("unsupported UDF partition type")
        self._base = partitions[number] * SECTOR
        fsd_block = struct.unpack_from("<I", volume, 252)[0]
        tag, fsd = self._tagged(self._base + fsd_block * SECTOR)
        if tag != 256:
            raise UdfError("no UDF file set")
        return struct.unpack_from("<I", fsd, 404)[0]

    def _entry(self, block: int, path: str) -> tuple[bool, UdfFile]:
        tag, fe = self._tagged(self._base + block * SECTOR)
        if tag == 261:
            ea_len, ad_len = struct.unpack_from("<II", fe, 168)
            pos = 176 + ea_len
        elif tag == 266:
            ea_len, ad_len = struct.unpack_from("<II", fe, 208)
            pos = 216 + ea_len
        else:
            raise UdfError("unexpected UDF descriptor")
        is_dir = fe[27] == 4
        size = struct.unpack_from("<Q", fe, 56)[0]
        ad_type = struct.unpack_from("<H", fe, 34)[0] & 7
        out = UdfFile(path, size)
        ads = fe[pos : pos + ad_len]
        if ad_type == 3:
            out.inline = ads[:size]
            if len(out.inline) != size:
                raise UdfError("damaged embedded file")
            return is_dir, out
        if ad_type not in (0, 1):
            raise UdfError("unsupported UDF allocation type")
        step = 8 if ad_type == 0 else 16
        total, chained, i = 0, 0, 0
        while total < size and i + step <= len(ads):
            raw_len, lbn = struct.unpack_from("<II", ads, i)
            i += step
            kind, length = raw_len >> 30, raw_len & 0x3FFFFFFF
            if length == 0:
                break
            where = self._base + lbn * SECTOR
            if kind == 3:  # descriptors continue in another block
                chained += 1
                if chained > 10000:
                    raise UdfError("endless UDF allocation chain")
                tag, aed = self._tagged(where)
                if tag != 258:
                    raise UdfError("damaged UDF allocation chain")
                ads, i = aed[24 : 24 + struct.unpack_from("<I", aed, 20)[0]], 0
                continue
            length = min(length, size - total)
            out.extents.append((where if kind == 0 else None, length))
            total += length
        if total != size:
            raise UdfError(f"{path or '/'}: damaged UDF allocation")
        return is_dir, out

    def _walk(self, block: int, prefix: str, depth: int, seen: set[int]) -> None:
        if depth > MAX_DEPTH or block in seen:
            raise UdfError("damaged UDF directory tree")
        seen.add(block)
        is_dir, entry = self._entry(block, prefix)
        if not is_dir or entry.size > MAX_DIR_BYTES:
            raise UdfError("damaged UDF directory")
        data = entry.read_all(self.fh)
        pos = 0
        while pos + 38 <= len(data):
            if struct.unpack_from("<H", data, pos)[0] != 257:
                raise UdfError("damaged UDF directory")
            flags, name_len = data[pos + 18], data[pos + 19]
            child = struct.unpack_from("<I", data, pos + 24)[0]
            use_len = struct.unpack_from("<H", data, pos + 36)[0]
            start = pos + 38 + use_len
            raw = data[start : start + name_len]
            pos += (38 + use_len + name_len + 3) & ~3
            if flags & 0x0C:  # deleted, or the parent entry
                continue
            name = _dstring(raw)
            # Names become paths on the stick, so never trust them.
            if name in ("", ".", "..") or "/" in name or "\0" in name:
                raise UdfError(f"unsafe file name in the image: {name!r}")
            path = f"{prefix}/{name}" if prefix else name
            if flags & 2:
                self.dirs.append(path)
                self._walk(child, path, depth + 1, seen)
            else:
                self.files[path.lower()] = self._entry(child, path)[1]
