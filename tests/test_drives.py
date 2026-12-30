"""Which drives are offered: the rule that protects people's data."""

import pytest

pytest.importorskip("jeepney")  # only installed on Linux

from rufina import disks, udisks  # noqa: E402
from rufina.udisks import I_BLOCK, I_DRIVE, I_FS, I_PART, DiskError, UDisks  # noqa: E402


def block(dev, drive, **kw):
    base = {"Device": dev.encode() + b"\0", "Drive": drive, "HintSystem": False,
            "ReadOnly": False, "Size": 16 * 10**9, "IdUsage": "", "IdType": "",
            "IdLabel": ""}  # fmt: skip
    return base | kw


def make_tree(mounts=(), block_kw=None, drive_kw=None):
    drive = {"ConnectionBus": "usb", "Optical": False, "MediaRemovable": True,
             "Vendor": "Acme", "Model": "Stick", "Serial": "1"}  # fmt: skip
    return {
        "/d": {I_DRIVE: drive | (drive_kw or {})},
        "/b": {I_BLOCK: block("/dev/zz9", "/d", **(block_kw or {}))},
        "/b1": {
            I_BLOCK: block("/dev/zz91", "/d", IdType="vfat", IdLabel="DATA", IdUsage="filesystem"),
            I_PART: {"Table": "/b"},
            I_FS: {"MountPoints": [m.encode() + b"\0" for m in mounts]},
        },
    }


@pytest.fixture
def listed(monkeypatch):
    def run(tree, hard=False):
        client = UDisks.__new__(UDisks)
        client.objects = lambda: tree
        return client.drives(hard)

    monkeypatch.setattr(udisks, "_swap_devices", set)
    return run


def test_stick_is_offered_once_with_contents(listed):
    (drive,) = listed(make_tree(["/run/media/me/DATA"]))
    assert drive.device == "/dev/zz9"
    assert drive.contents == ('"DATA" vfat, 16.0 GB',)


@pytest.mark.parametrize("mount", ["/", "/boot/efi", "/home", "/var/lib/x", "/run/archiso/bootmnt"])
def test_running_system_is_hidden(listed, mount):
    assert listed(make_tree([mount]), hard=True) == []


@pytest.mark.parametrize(
    "tree",
    [
        make_tree(drive_kw={"ConnectionBus": ""}),
        make_tree(drive_kw={"Optical": True}),
        make_tree(block_kw={"HintSystem": True}),
        make_tree(block_kw={"ReadOnly": True}),
        make_tree(block_kw={"Size": 0}),
    ],
)
def test_other_drives_are_hidden(listed, tree):
    assert listed(tree, hard=True) == []


def test_hard_drives_need_the_switch(listed):
    tree = make_tree(drive_kw={"MediaRemovable": False})
    assert listed(tree) == []
    assert len(listed(tree, hard=True)) == 1


def test_swap_is_hidden(listed, monkeypatch):
    monkeypatch.setattr(udisks, "_swap_devices", lambda: {"zz91"})
    assert listed(make_tree()) == []


def test_recheck_notices_a_swapped_stick(listed):
    (drive,) = listed(make_tree())
    client = UDisks.__new__(UDisks)
    client.objects = lambda: make_tree(drive_kw={"Serial": "2"})
    with pytest.raises(DiskError, match="Nothing was written"):
        client.recheck(drive)


def test_drive_names():
    assert disks.drive_name("QEMU", "QEMU HARDDISK") == "QEMU HARDDISK"
    assert disks.drive_name("SanDisk", "Ultra") == "SanDisk Ultra"
    assert disks.drive_name("", "") == "USB drive"
