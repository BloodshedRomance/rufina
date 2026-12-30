import random
import shutil
import subprocess

import pytest

from stickwright import wim


def reader(path):
    data = path.read_bytes()
    return lambda offset, length: iter([data[offset : offset + length]])


@pytest.fixture
def source(tmp_path):
    if not shutil.which("wimlib-imagex"):
        pytest.skip("wimlib-imagex is not installed")
    tree = tmp_path / "tree"
    tree.mkdir()
    rng = random.Random(3)
    for i in range(40):
        (tree / f"f{i}").write_bytes(rng.randbytes(rng.randrange(1, 200_000)))
    out = tmp_path / "in.wim"

    def make(*extra):
        for cmd in ("capture", "append"):  # two images: two metadata resources
            (tree / cmd).write_bytes(cmd.encode())
            subprocess.run(["wimlib-imagex", cmd, tree, out, cmd, *extra], check=True,
                           capture_output=True)  # fmt: skip
        return tree, out

    return make


def test_split_verifies_and_extracts(source, tmp_path):
    tree, path = source("--compress=LZX", "--check")
    read = reader(path)
    parts = wim.plan_split(read, limit=1_000_000)
    assert len(parts) > 2
    assert [p.name for p in parts[:3]] == ["install.swm", "install2.swm", "install3.swm"]
    for part in parts:
        data = b"".join(part.stream(read))
        assert len(data) == part.size <= 1_000_000
        (tmp_path / part.name).write_bytes(data)
    first, ref = tmp_path / "install.swm", f"--ref={tmp_path}/install*.swm"
    subprocess.run(["wimlib-imagex", "verify", first, ref], check=True)
    subprocess.run(["wimlib-imagex", "apply", first, "2", tmp_path / "out", ref], check=True)
    for f in tree.iterdir():
        assert (tmp_path / "out" / f.name).read_bytes() == f.read_bytes()


def test_solid_is_refused(source):
    _, path = source("--solid")
    with pytest.raises(wim.WimError, match="solid"):
        wim.plan_split(reader(path))


def test_not_a_wim():
    with pytest.raises(wim.WimError):
        wim.plan_split(lambda offset, length: iter([bytes(length)]))
