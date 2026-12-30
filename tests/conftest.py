import shutil
import subprocess

import pytest


@pytest.fixture
def make_udf(tmp_path):
    """Build a UDF ISO from {path: bytes}; needs mkisofs or genisoimage."""
    tool = shutil.which("mkisofs") or shutil.which("genisoimage")
    if not tool:
        pytest.skip("mkisofs or genisoimage is not installed")

    def make(files, label="TESTISO"):
        tree = tmp_path / "tree"
        for name, data in files.items():
            (tree / name).parent.mkdir(parents=True, exist_ok=True)
            (tree / name).write_bytes(data)
        out = tmp_path / "test.iso"
        subprocess.run(
            [tool, "-quiet", "-udf", "-V", label, "-o", out, tree],
            check=True,
            stderr=subprocess.DEVNULL,
        )
        return out

    return make
