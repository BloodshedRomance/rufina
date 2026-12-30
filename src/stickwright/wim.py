"""Split a Windows .wim into .swm parts that fit on FAT32.

UEFI firmware is only required to read FAT, and FAT32 files stop at 4 GiB,
while install.wim is usually larger. Windows Setup accepts a split image
(install.swm, install2.swm, ...), which is what `dism /Split-Image` makes.

Compressed resources are copied unchanged, so splitting is a pure copy: a
plan is computed first, then every part can be streamed front to back.
"""

from __future__ import annotations

import struct
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

HEADER = 208
ENTRY = 50
FLAG_SPANNED = 0x8
RES_FREE, RES_METADATA, RES_SOLID = 0x01, 0x02, 0x10
FAT_MAX = (4 << 30) - 1
DEFAULT_PART = 3800 << 20
MAX_TABLE = 512 << 20

ReadAt = Callable[[int, int], Iterator[bytes]]


class WimError(Exception):
    pass


@dataclass
class _Res:
    size: int
    flags: int
    offset: int
    original: int

    @classmethod
    def parse(cls, raw: bytes, at: int) -> _Res:
        packed, offset, original = struct.unpack_from("<QQQ", raw, at)
        return cls(packed & (1 << 56) - 1, packed >> 56, offset, original)

    def pack(self) -> bytes:
        return struct.pack("<QQQ", self.size | self.flags << 56, self.offset, self.original)


@dataclass
class Part:
    name: str
    size: int = 0
    # literal bytes, or (offset, length) copied from the source WIM
    segments: list[bytes | tuple[int, int]] = field(default_factory=list)

    def stream(self, read_at: ReadAt) -> Iterator[bytes]:
        for seg in self.segments:
            if isinstance(seg, bytes):
                yield seg
            else:
                yield from read_at(*seg)


def plan_split(read_at: ReadAt, stem: str = "install", limit: int = DEFAULT_PART) -> list[Part]:
    def get(offset: int, length: int) -> bytes:
        return b"".join(read_at(offset, length))

    head = get(0, HEADER)
    if head[:8] != b"MSWIM\0\0\0" or struct.unpack_from("<I", head, 8)[0] != HEADER:
        raise WimError("This is not a WIM file")
    flags = struct.unpack_from("<I", head, 16)[0]
    if struct.unpack_from("<HH", head, 40) != (1, 1):
        raise WimError("The WIM is already split")
    table, xml, boot = (_Res.parse(head, at) for at in (48, 72, 96))
    if table.size > MAX_TABLE or xml.size > MAX_TABLE or table.size % ENTRY:
        raise WimError("The WIM has a damaged lookup table")

    raw = get(table.offset, table.size)
    entries = []
    for at in range(0, len(raw), ENTRY):
        res = _Res.parse(raw, at)
        if res.flags & RES_SOLID:
            raise WimError(
                "This image uses solid (ESD) compression and is over 4 GiB, "
                "so it cannot be split for FAT32"
            )
        if not res.flags & RES_FREE:
            entries.append((res, raw[at + 26 : at + ENTRY]))
    # Setup looks for all image metadata in part one. Sorting is stable, so
    # metadata stays in image order.
    entries.sort(key=lambda e: (0, 0) if e[0].flags & RES_METADATA else (1, e[0].offset))

    groups: list[list] = [[]]
    used = HEADER + xml.size
    for res, tail in entries:
        need = res.size + ENTRY
        if groups[-1] and used + need > limit and not res.flags & RES_METADATA:
            groups.append([])
            used = HEADER + xml.size
        groups[-1].append((res, tail))
        used += need
        if used > FAT_MAX:
            raise WimError("A single item in the image is too large for FAT32")

    xml_data = get(xml.offset, xml.size)
    parts = []
    for number, group in enumerate(groups, 1):
        part = Part(f"{stem}.swm" if number == 1 else f"{stem}{number}.swm")
        offset = HEADER
        lookup = bytearray()
        new_boot = _Res(0, 0, 0, 0)
        for res, tail in group:
            moved = _Res(res.size, res.flags, offset, res.original)
            if boot.size and res.offset == boot.offset:
                new_boot = moved
            lookup += moved.pack() + struct.pack("<H", number) + tail
            part.segments.append((res.offset, res.size))
            offset += res.size
        out = bytearray(head)
        struct.pack_into("<I", out, 16, flags | FLAG_SPANNED)
        struct.pack_into("<HH", out, 40, number, len(groups))
        size = len(lookup)
        out[48:72] = _Res(size, table.flags, offset, size).pack()
        out[72:96] = _Res(xml.size, xml.flags, offset + size, xml.original).pack()
        out[96:120] = new_boot.pack()
        out[124:148] = bytes(24)  # the integrity table is optional; drop it
        part.segments = [bytes(out), *part.segments, bytes(lookup), xml_data]
        part.size = offset + size + xml.size
        parts.append(part)
    return parts
