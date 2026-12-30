"""End-to-end check of the macOS disk layer on disk images. Never touches a real drive.

Usage: mac_e2e.py HYBRID.iso UEFI.iso OUTDIR
"""

import os
import subprocess
import sys
import time

from rufina import images, jobs
from rufina.disks import DiskError
from rufina.macos import MacDisks, _plist, authopen

HYBRID, UEFI, OUT = sys.argv[1:]


class ImageDisks(MacDisks):
    """Sees disk images, and only the one under test."""

    buses = ("Disk Image",)
    allow_virtual = True
    only = ""

    def drives(self, hard_drives=False):
        return [d for d in super().drives(True) if d.block == self.only]


def attach(name, megabytes):
    path = os.path.join(OUT, name)
    with open(path, "wb") as fh:
        fh.truncate(megabytes << 20)
    out = subprocess.check_output(
        ["hdiutil", "attach", "-nomount", "-imagekey", "diskimage-class=CRawDiskImage", path],
        text=True,
    )
    disks = ImageDisks()
    disks.only = out.split()[0].removeprefix("/dev/")
    (drive,) = disks.drives()
    print("attached", drive, flush=True)
    return path, disks, drive


def detach(disks):
    subprocess.run(["hdiutil", "detach", "-force", disks.only], capture_output=True)


started = time.time()
job = jobs.Job(log=lambda text: print(f"  {time.time() - started:5.1f}s {text}", flush=True))

print("real drives offered:", MacDisks().drives(True))
assert not any(d.block == "disk0" for d in MacDisks().drives(True))

_, disks, drive = attach("format.img", 600)
print({k: v for k, v in _plist("info", "-plist", drive.block).items() if "Disk" in k or "Med" in k})
assert drive not in MacDisks().drives(True), "disk images must not be offered to users"
for scheme in ("gpt", "dos"):
    for fs in ("vfat", "exfat"):
        jobs.format_drive(disks, drive, job, scheme=scheme, fs=fs, label="my stick")
        (drive,) = disks.drives()
        part = disks.format(drive.block, scheme, fs, "MYSTICK")
        with open(os.path.join(disks.mount(part), "x"), "w") as fh:
            fh.write("hi")
        (drive,) = disks.drives()
        print(scheme, fs, drive.contents, flush=True)
        assert '"MYSTICK"' in drive.contents[-1]
if os.geteuid() != 0 and subprocess.run(["sudo", "-n", "true"]).returncode == 0:
    disks.release(drive)
    code = (
        f"from rufina.macos import authopen; import os; os.close(authopen('/dev/r{drive.block}'))"
    )
    env = f"PYTHONPATH={os.pathsep.join(p for p in sys.path if p)}"
    subprocess.run(["sudo", "env", env, sys.executable, "-c", code], check=True)
    print("authopen passed a descriptor")
try:
    authopen("/dev/rdisk99")
except DiskError as exc:
    print("authopen on a missing disk:", exc)
else:
    raise AssertionError("authopen opened a disk that doesn't exist")
detach(disks)

path, disks, drive = attach("raw.img", 600)
info = images.probe(HYBRID)
jobs.run(disks, drive, info, job)
detach(disks)
with open(path, "rb") as a, open(HYBRID, "rb") as b:
    while chunk := b.read(4 << 20):
        assert a.read(len(chunk)) == chunk, "the written stick differs from the image"
print("raw image is identical")

for scheme in ("dos", "gpt"):
    _, disks, drive = attach(f"files-{scheme}.img", 900)
    info = images.probe(UEFI)
    print(info)
    assert info.mode is images.Mode.FILES
    jobs.run(disks, drive, info, job, scheme=scheme, label="BOOTME")
    detach(disks)
print(f"ALL OK in {time.time() - started:.0f}s")
