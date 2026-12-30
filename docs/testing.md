# What has been tested

December 2026, version 0.1.0 unless noted. The Linux tests ran in virtual machines with emulated USB sticks, on Arch Linux with UDisks2. **It hasn't been tried on physical sticks yet.**

| Test | Result |
| --- | --- |
| Write the Alpine Linux 3.25.1 ISO | Identical to the ISO. Boots to a login prompt in BIOS and UEFI mode |
| Cancel in the middle of a write | Stops, says the stick is incomplete |
| Write without permission from polkit | Stops with a message, nothing written |
| Format as FAT32, exFAT and ext4, each with GPT and MBR | Each one mounts and accepts files |
| Format as NTFS without `mkfs.ntfs` | Reports the missing program before erasing anything |
| Make a Windows 11 Enterprise 25H2 evaluation stick | Setup starts in UEFI mode |
| Split its 6.2 GB `install.wim` | `wimlib-imagex verify` passes. Microsoft's DISM reads it in Windows Setup |
| Skip the hardware checks | Setup applies the registry settings on a machine without a TPM |
| Start the 0.1.1 AppImage | Starts on Arch-based CachyOS (Wayland and X11) and Ubuntu 22.04 (X11) |
| Install, start and remove with the installer script | Works on CachyOS and Ubuntu 24.04 |

## macOS

These run automatically on Apple Silicon and Intel Macs at GitHub, using disk images in place of sticks.

| Test | Result |
| --- | --- |
| Write the Alpine Linux ISO | Identical to the ISO |
| Copy a UEFI installer to FAT32, with MBR and GPT | Verified. Both boot to a login prompt in a virtual machine |
| Format as FAT32 and exFAT, each with GPT and MBR | Each one mounts and accepts files |
| List drives | The Mac's own disk and disk images are never offered |

## Not tested yet

- A complete Windows installation, including the local account, privacy, offline and BitLocker options
- Formatting as NTFS
- Windows 10, and Windows on ARM
- Secure Boot
- Memory cards in built-in card readers
- On a Mac: a physical stick, the password prompt, and a Windows installer stick

If you try one of these, please [report how it went](https://github.com/BloodshedRomance/rufina/issues), including your distribution, the image and the text from the **Log** button.
