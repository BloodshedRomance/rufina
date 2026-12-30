import io
import random

import pytest

from stickwright.udf import UdfError, UdfImage


def test_reads_tree(make_udf):
    big = random.Random(1).randbytes(300_001)
    files = {"a.txt": b"hello", "empty": b"", "sub/deep/Big File.bin": big}
    files |= {f"many/file{i:03}": bytes([i]) * i for i in range(200)}
    with open(make_udf(files), "rb") as fh:
        assert UdfImage.detect(fh)
        udf = UdfImage(fh)
        assert udf.label == "TESTISO"
        assert {f.path for f in udf.files.values()} == set(files)
        assert set(udf.dirs) == {"sub", "sub/deep", "many"}
        for name, data in files.items():
            assert udf.find(name).read_all(fh) == data
        entry = udf.find("SUB/DEEP/big file.BIN")
        assert entry.read_all(fh, 2047, 5000) == big[2047:7047]
        with pytest.raises(UdfError):
            entry.read_all(fh, 300_000, 2)


def test_damage_never_escapes_as_other_errors(make_udf):
    good = make_udf({"a": b"x" * 5000, "d/b": b"y"}).read_bytes()
    rng = random.Random(2)
    for _ in range(300):
        bad = bytearray(good)
        for _ in range(20):
            bad[rng.randrange(256 * 2048, min(len(bad), 300 * 2048))] = rng.randrange(256)
        fh = io.BytesIO(bytes(bad))
        try:
            for entry in UdfImage(fh).files.values():
                entry.read_all(fh)
        except UdfError:
            pass


def test_truncated(make_udf):
    data = make_udf({"a": b"x"}).read_bytes()[: 257 * 2048]
    with pytest.raises(UdfError):
        UdfImage(io.BytesIO(data))
