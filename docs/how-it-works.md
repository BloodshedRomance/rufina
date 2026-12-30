# How it works

| Module | Job |
| --- | --- |
| `gui.py` | The window. Long work runs in threads |
| `jobs.py` | The operations: write an image, copy an installer, format |
| `udisks.py` | UDisks2 over D-Bus, and the rules for which drives are listed |
| `images.py` | Identifies images, unpacks compressed ones, calculates checksums |
| `udf.py` | Reads the UDF file system inside Windows ISOs |
| `wim.py` | Splits `install.wim` into parts that fit on FAT32 |
| `unattend.py` | Writes `autounattend.xml` for the Windows options |

## Permissions

Nothing runs as root. UDisks2 partitions, formats and mounts removable drives, normally without a password. Raw images need `OpenDevice`, which asks polkit for permission and then hands back an open file descriptor. It's opened with `O_EXCL`, so the kernel refuses if any part of the drive is mounted.

## Linux ISOs and disk images

An image with a partition table is written byte for byte. The end of the drive is cleared first, because an old backup GPT there could bring back the previous partitions. Data is flushed every 64 MiB so the progress bar stays honest. Verification drops the page cache, reads the stick back and compares SHA-256.

## Windows ISOs

Windows ISOs have no USB boot data, so their files are copied to a FAT32 partition, which all UEFI firmware can read.

- The ISO is read directly rather than mounted, which saves a second password prompt.
- FAT32 files can't reach 4 GiB, and `install.wim` often does. It's split into `install.swm`, `install2.swm` and so on, which Windows Setup supports. Compressed data is copied unchanged, so this needs no temporary space.
- The whole copy is planned, and the size checked, before anything is erased.

File names in an image are untrusted. Names that could escape the stick's folder are rejected.
