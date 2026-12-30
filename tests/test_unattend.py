import xml.etree.ElementTree as ET

import pytest

from stickwright.unattend import WindowsOptions, build, username_problem

NS = "{urn:schemas-microsoft-com:unattend}"


def passes(opts, arch="amd64"):
    root = ET.fromstring(build(opts, arch).encode())
    return {s.get("pass"): s for s in root.iter(NS + "settings")}


def test_no_options_is_falsy():
    assert not WindowsOptions()
    assert WindowsOptions(local_user="ann")


def test_everything():
    found = passes(WindowsOptions(True, True, "Ann B", True, True), "arm64")
    assert set(found) == {"windowsPE", "specialize", "oobeSystem"}
    paths = [e.text for e in found["windowsPE"].iter(NS + "Path")]
    assert any("BypassTPMCheck" in p for p in paths)
    oobe = found["oobeSystem"]
    assert next(oobe.iter(NS + "Name")).text == "Ann B"
    assert next(oobe.iter(NS + "ProtectYourPC")).text == "3"
    archs = {c.get("processorArchitecture") for s in found.values() for c in s}
    assert archs == {"arm64"}


def test_only_what_was_asked():
    assert set(passes(WindowsOptions(no_bitlocker=True))) == {"oobeSystem"}


@pytest.mark.parametrize("name", ["", "ann", "Ann B", "Zoë", "a.b-c_d"])
def test_good_names(name):
    assert username_problem(name) is None


@pytest.mark.parametrize(
    "name", ["a" * 21, 'a"b', "a&b", "a%b", "a\nb", "Administrator", "COM1", "ann.", " ann", "-a"]
)
def test_bad_names(name):
    assert username_problem(name)
    with pytest.raises(ValueError):
        build(WindowsOptions(local_user=name))
