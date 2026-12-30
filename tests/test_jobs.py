import hashlib
import os

import pytest

from rufina import images, jobs, lowlevel, wim
from rufina.disks import Drive
from rufina.udf import UdfImage
from rufina.unattend import WindowsOptions

SIZE = 32 << 20


class FakeUDisks:
    """Stands in for the disk: a regular file, and a folder for the mount."""

    def __init__(self, tmp_path):
        self.disk = tmp_path / "disk"
        self.disk.write_bytes(b"\xff" * SIZE)
        self.target = tmp_path / "mnt"
        self.target.mkdir()
        self.calls = []

    def recheck(self, drive):
        self.calls.append("recheck")

    def release(self, drive):
        self.calls.append("release")

    def open_exclusive(self, block):
        self.calls.append("open")
        return os.open(self.disk, os.O_RDWR)

    def can_format(self, fs):
        return (fs != "ntfs", "mkfs.ntfs" if fs == "ntfs" else "")

    def format(self, block, scheme, fs, label):
        self.calls.append((scheme, fs, label))
        return "/p"

    def mount(self, block):
        return str(self.target)

    def unmount(self, block):
        self.calls.append("unmount")

    def finish(self, block):
        self.calls.append("finish")


@pytest.fixture
def fake(tmp_path):
    return FakeUDisks(tmp_path)


def drive(size=SIZE):
    return Drive("/b", "/dev/zz9", "Stick", "1", size, True)


def image(tmp_path, size=9_000_000):
    path = tmp_path / "x.img"
    path.write_bytes(os.urandom(size))
    return images.probe(str(path))


def test_raw_write(fake, tmp_path):
    info = image(tmp_path)
    jobs.run(fake, drive(), info, jobs.Job())
    disk = fake.disk.read_bytes()
    assert disk[:9_000_000] == (tmp_path / "x.img").read_bytes()
    assert disk[-jobs.GPT_TAIL :] == bytes(jobs.GPT_TAIL)  # stale backup GPT is gone
    assert fake.calls == ["recheck", "release", "open", "finish"]


def test_too_large_touches_nothing(fake, tmp_path):
    with pytest.raises(jobs.JobError, match="needs"):
        jobs.run(fake, drive(1 << 20), image(tmp_path), jobs.Job())
    assert fake.calls == []


def test_verify_catches_corruption(fake, tmp_path, monkeypatch):
    flush = lowlevel.flush

    def corrupt(fd):
        flush(fd)
        os.pwrite(fd, b"oops", 5_000_000)

    monkeypatch.setattr(lowlevel, "flush", corrupt)
    with pytest.raises(jobs.JobError, match="Verification failed"):
        jobs.run(fake, drive(), image(tmp_path), jobs.Job())


def test_cancel_before_opening(fake, tmp_path):
    job = jobs.Job()
    job.cancel()
    with pytest.raises(jobs.Cancelled):
        jobs.run(fake, drive(), image(tmp_path), job)
    assert "open" not in fake.calls


def test_missing_mkfs_is_reported_before_erasing(fake):
    with pytest.raises(jobs.JobError, match=r"mkfs\.ntfs"):
        jobs.format_drive(fake, drive(), jobs.Job(), scheme="gpt", fs="ntfs")
    assert fake.calls == []


def test_format(fake):
    jobs.format_drive(fake, drive(), jobs.Job(), scheme="dos", fs="vfat", label="my stick: é!")
    assert fake.calls[2:] == [("dos", "vfat", "MY STICK_ _")]


def test_windows_copy(fake, make_udf):
    files = {
        "efi/boot/bootx64.efi": b"boot",
        "sources/boot.wim": b"b" * 5_000_000,
        "sources/install.wim": b"i",
        "AutoUnattend.xml": b"old",
    }
    info = images.probe(str(make_udf(files)))
    big = drive(1 << 30)
    jobs.run(fake, big, info, jobs.Job(), options=WindowsOptions(bypass_requirements=True))
    assert (fake.target / "sources/boot.wim").read_bytes() == files["sources/boot.wim"]
    assert "AutoUnattend.xml" not in os.listdir(fake.target)
    assert b"BypassTPMCheck" in (fake.target / "autounattend.xml").read_bytes()
    assert fake.calls[-1] == "unmount"


def test_oversized_wim_is_split(make_udf, monkeypatch):
    monkeypatch.setattr(wim, "FAT_MAX", 3)
    monkeypatch.setattr(wim, "plan_split", lambda read, stem: [wim.Part(f"{stem}.swm", 1, [b"z"])])
    iso = make_udf({"sources/install.wim": b"large"})
    with open(iso, "rb") as fh:
        ((path, size, chunks),) = jobs.plan_files(fh, UdfImage(fh), jobs.Job())
        assert (path, size, b"".join(chunks())) == ("sources/install.swm", 1, b"z")


def test_other_oversized_file_is_refused(make_udf, monkeypatch):
    monkeypatch.setattr(wim, "FAT_MAX", 3)
    iso = make_udf({"big.bin": b"large"})
    with open(iso, "rb") as fh, pytest.raises(jobs.JobError, match="4 GiB"):
        jobs.plan_files(fh, UdfImage(fh), jobs.Job())


def test_labels():
    assert jobs.clean_label("CCCOMA_X64FRE_EN-US_DV9", "vfat") == "CCCOMA_X64F"
    assert jobs.clean_label("a\nb", "ext4") == "ab"


def test_hash_matches_hashlib(tmp_path):
    path = tmp_path / "f"
    path.write_bytes(b"q" * 100)
    fd = os.open(path, os.O_RDONLY)
    assert jobs._hash_fd(fd, 100, jobs.Job(), 0, 100) == hashlib.sha256(b"q" * 100).hexdigest()
    os.close(fd)


def test_odd_sizes_are_rounded_up_to_whole_sectors(fake, tmp_path):
    lines = []
    info = image(tmp_path, 5_000_001)
    jobs.run(fake, drive(), info, jobs.Job(log=lines.append))
    data = (tmp_path / "x.img").read_bytes()
    assert fake.disk.read_bytes()[:5_001_216] == data + bytes(1215)
    assert hashlib.sha256(data).hexdigest() in lines[1]  # of the image, for comparing
    assert "Verified" in lines[-1]
