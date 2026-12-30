"""Which drives the macOS layer offers. Runs on any system."""

import pytest

from rufina import macos
from rufina.macos import MacDisks


def tree(mount="/Volumes/STICK"):
    return [
        {
            "DeviceIdentifier": "disk0",
            "Content": "GUID_partition_scheme",
            "Size": 500,
            "Partitions": [{"DeviceIdentifier": "disk0s2", "Content": "Apple_APFS", "Size": 499}],
        },
        {
            "DeviceIdentifier": "disk3",
            "Size": 499,
            "APFSPhysicalStores": [{"DeviceIdentifier": "disk0s2"}],
            "APFSVolumes": [{"DeviceIdentifier": "disk3s1", "MountPoint": "/", "Size": 9}],
        },
        {
            "DeviceIdentifier": "disk4",
            "Content": "FDisk_partition_scheme",
            "Size": 16_000_000_000,
            "Partitions": [
                {
                    "DeviceIdentifier": "disk4s1",
                    "Content": "DOS_FAT_32",
                    "VolumeName": "STICK",
                    "MountPoint": mount,
                    "Size": 16_000_000_000,
                }
            ],
        },
    ]


def info(name, **changes):
    base = {
        "BusProtocol": "USB" if name == "disk4" else "Apple Fabric",
        "DeviceNode": f"/dev/{name}",
        "DeviceTreePath": "IODeviceTree:/usb@1",
        "Internal": name != "disk4",
        "MediaName": "Ultra",
        "RemovableMedia": name == "disk4",
        "Size": 16_000_000_000,
        "VirtualOrPhysical": "Physical",
        "WholeDisk": True,
        "WritableMedia": True,
    }
    return base | (changes if name == "disk4" else {})


@pytest.fixture
def listed(monkeypatch):
    def run(disks=None, hard=False, **changes):
        monkeypatch.setattr(
            macos,
            "_plist",
            lambda verb, _, name="": (
                info(name, **changes)
                if verb == "info"
                else {"AllDisksAndPartitions": disks or tree()}
            ),
        )
        return MacDisks().drives(hard)

    return run


def test_only_the_stick_is_offered(listed):
    (drive,) = listed(hard=True)
    assert (drive.device, drive.name) == ("/dev/disk4", "Ultra")
    assert drive.contents == ('"STICK" DOS_FAT_32, 16.0 GB',)


@pytest.mark.parametrize(
    "changes",
    [
        {"BusProtocol": "PCI-Express"},
        {"Internal": True},
        {"WritableMedia": False},
        {"Size": 0},
        {"BusProtocol": "Disk Image", "VirtualOrPhysical": "Virtual"},
    ],
)
def test_other_drives_are_hidden(listed, changes):
    assert listed(hard=True, **changes) == []


def test_hard_drives_need_the_switch(listed):
    assert listed(RemovableMedia=False) == []
    assert len(listed(hard=True, RemovableMedia=False)) == 1


def test_built_in_card_reader_is_offered(listed):
    assert len(listed(BusProtocol="Secure Digital", Internal=True, RemovableMedia=False)) == 1


def test_system_on_a_usb_drive_is_hidden(listed):
    assert listed(tree("/"), hard=True) == []
    assert listed(tree("/System/Volumes/Data"), hard=True) == []
    moved = tree()
    moved[1]["APFSPhysicalStores"] = [{"DeviceIdentifier": "disk4s1"}]
    assert listed(moved, hard=True) == []
