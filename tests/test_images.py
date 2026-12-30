import bz2
import gzip
import hashlib
import lzma
import zipfile

import pytest

from stickwright import images
from stickwright.images import ImageError, ImageStream, Mode, probe


def disk(size=1 << 20):
    data = bytearray(size)
    data[450] = 0x83
    data[510:512] = b"\x55\xaa"
    return bytes(data)


def test_plain_image(tmp_path):
    path = tmp_path / "a.img"
    path.write_bytes(disk())
    info = probe(str(path))
    assert (info.mode, info.size, info.warning) == (Mode.RAW, 1 << 20, "")


@pytest.mark.parametrize("kind", ["gzip", "xz", "bzip2", "zip"])
def test_compressed(tmp_path, kind):
    path = tmp_path / "a"
    if kind == "zip":
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("disk.img", disk())
    else:
        path.write_bytes({"gzip": gzip, "xz": lzma, "bzip2": bz2}[kind].compress(disk()))
    info = probe(str(path))
    assert (info.compression, info.size, info.warning) == (kind, None, "")
    with ImageStream(str(path)) as stream:
        assert stream.read(2 << 20) == disk()


def test_zstd(tmp_path):
    zstd = pytest.importorskip("compression.zstd")
    path = tmp_path / "a.zst"
    path.write_bytes(zstd.compress(disk()))
    with ImageStream(str(path)) as stream:
        assert stream.read(2 << 20) == disk()


@pytest.mark.parametrize("pack", [gzip.compress, lzma.compress, bz2.compress])
def test_truncated_compressed(tmp_path, pack):
    import random

    path = tmp_path / "a"
    data = pack(random.Random(1).randbytes(200_000))
    path.write_bytes(data[: len(data) // 2])
    with ImageStream(str(path)) as stream, pytest.raises(ImageError, match="damaged"):
        stream.read(1 << 20)


def test_unknown_data_warns(tmp_path):
    path = tmp_path / "a"
    path.write_bytes(bytes(100_000))
    assert probe(str(path)).warning


def test_tiny_file(tmp_path):
    path = tmp_path / "a"
    path.write_bytes(b"x")
    with pytest.raises(ImageError):
        probe(str(path))


def test_windows_iso(make_udf):
    iso = make_udf(
        {
            "efi/boot/bootaa64.efi": b"x",
            "sources/boot.wim": b"x",
            "sources/install.esd": b"x",
        }
    )
    info = probe(str(iso))
    assert info.windows
    assert (info.mode, info.arch, info.label) == (Mode.FILES, "arm64", "TESTISO")


def test_disc_only_iso_warns(make_udf):
    info = probe(str(make_udf({"readme.txt": b"x"})))
    assert info.mode is Mode.RAW
    assert "USB" in info.warning


def test_checksums(tmp_path):
    path = tmp_path / "a"
    path.write_bytes(b"abc")
    assert images.checksums(str(path))["sha256"] == hashlib.sha256(b"abc").hexdigest()
