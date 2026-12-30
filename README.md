![Rufina: boot made simple, on Linux](docs/banner-dark.png)

# Rufina

Write bootable USB sticks from Linux or macOS, in one simple window.

If you miss [Rufus](https://rufus.ie) on Linux or a Mac, this is for you. Pick a stick, pick an image, press Start.

<img src="docs/main-dark.png" width="430" alt="The main window, ready to make a Windows 11 stick">

## What it does

- **Writes Linux ISOs and disk images** exactly as they are, including `.gz`, `.xz`, `.bz2`, `.zst` and `.zip` files
- **Makes Windows 10 and 11 installers** from Microsoft's ISO, and splits the oversized `install.wim` for you
- **Adjusts Windows setup** if you want: skip the TPM and Secure Boot checks, use a local account, turn off data collection, prevent automatic drive encryption
- **Verifies** the stick by reading everything back
- **Formats sticks** as FAT32, exFAT, NTFS or ext4 (FAT32 or exFAT on a Mac), with GPT or MBR
- **Follows your desktop's** light or dark theme
- **Checks downloads** with MD5, SHA-1, SHA-256 and SHA-512

It never runs as root. The tools your system already uses for USB sticks do the disk work: [UDisks2](https://github.com/storaged-project/udisks) on Linux and `diskutil` on a Mac. You're asked for your password when it's needed.

> [!NOTE]
> Rufina is new. It has been [tested in virtual machines](docs/testing.md), including booting the finished sticks, but not yet on physical ones or through a complete Windows installation. The Mac version is a beta.

## Install on Linux

Pick one of the three below. Rufina uses two system packages, [UDisks2](https://github.com/storaged-project/udisks) and [dosfstools](https://github.com/dosfstools/dosfstools), that most desktops already have. If yours doesn't, or you're not sure, run the command for your system. It's safe to run if they're already there.

| System | Command |
| --- | --- |
| Debian, Ubuntu, Mint, Pop!_OS | `sudo apt install udisks2 dosfstools` |
| Fedora | `sudo dnf install udisks2 dosfstools` |
| openSUSE | `sudo zypper install udisks2 dosfstools` |
| Arch, CachyOS, Manjaro | Nothing to do with the AUR package. Otherwise `sudo pacman -S --needed udisks2 dosfstools` |

### Portable: one file, nothing to install

Download **Rufina-x86_64.AppImage** from the [latest release](https://github.com/BloodshedRomance/rufina/releases/latest). Allow it to run in your file manager (usually Properties → Permissions → executable), then double-click it. Or in a terminal:

```sh
chmod +x Rufina-x86_64.AppImage
./Rufina-x86_64.AppImage
```

It includes Python and the window toolkit. It works on 64-bit Intel and AMD computers, with a distribution from 2022 or later, such as Ubuntu 22.04, Debian 12 or newer. To add it to your application menu, run it once with `--add-menu-entry`, and keep the file where it is.

### Arch, CachyOS and similar

Install [`rufina`](https://aur.archlinux.org/packages/rufina) from the AUR:

```sh
paru -S rufina
```

Use `yay` or another AUR helper if you prefer.

### Installer for any distribution

Download **rufina-installer.sh** from the [latest release](https://github.com/BloodshedRomance/rufina/releases/latest) and run it:

```sh
sh rufina-installer.sh
```

It installs Rufina for your user only, without root, and adds it to your application menu. You need Python 3.11 or newer and an internet connection. On Debian and Ubuntu, run `sudo apt install python3-venv` first.

### Optional: NTFS

Only needed to format sticks as NTFS. Windows installers don't use it.

| System | Command |
| --- | --- |
| Debian, Ubuntu, Mint, Pop!_OS | `sudo apt install ntfs-3g` |
| Fedora | `sudo dnf install ntfsprogs` |
| openSUSE | `sudo zypper install ntfsprogs` |
| Arch, CachyOS, Manjaro | `sudo pacman -S --needed ntfsprogs` |

### Update or remove on Linux

To update, download the newer file. To uninstall, delete the AppImage (run it with `--remove-menu-entry` first if you added one), remove the `rufina` package, or run `sh rufina-installer.sh --uninstall`.

## Install on a Mac (beta)

You need macOS 13 or newer. From the [releases page](https://github.com/BloodshedRomance/rufina/releases), download the file for your Mac. To see which you have, choose Apple menu → **About This Mac**.

| Your Mac | File |
| --- | --- |
| Apple M1 or newer | `Rufina-macOS-AppleSilicon.dmg` |
| Intel | `Rufina-macOS-Intel.dmg` |

1. Open the file and drag Rufina to **Applications**.
2. Open Rufina. macOS says it can't check the app, because Rufina isn't registered with Apple, which costs $99 a year. Choose **Done**.
3. Go to **System Settings → Privacy & Security**, scroll down, and choose **Open Anyway**. You only do this once.

When you write a stick, macOS may ask to let Rufina use removable volumes. Allow it, or it can't write.

To update, replace the app with the newer one. To uninstall, drag it to the Trash.

## Use

1. Plug in the stick. It appears under **Device** within a couple of seconds.
2. Press **Select**, or drop an image on the window.
3. Press **Start**. For a Windows ISO, choose any setup options you want.

   <img src="docs/windows-options-dark.png" width="430" alt="Windows setup options">
4. Check the drive name in the warning, then confirm. **Everything on the stick is erased.**

Wait for "Done" before you unplug it. To make a used stick ordinary again, set **Boot from** to "Nothing, only format the stick".

## Will it erase the wrong drive?

Rufina is built to make that hard:

- Only USB drives and memory cards are listed. Internal drives never are.
- USB hard drives and SSDs stay hidden until you tick a box.
- A drive that holds your running system is never listed.
- The warning names the drive and what's on it. The default answer is Cancel.
- Just before writing, it checks that the drive you chose is still the one plugged in.

You still have to pick the right stick if several are plugged in.

## Limits

- **Windows sticks start on UEFI computers only**, not in legacy BIOS mode. PCs made since about 2012 have UEFI.
- **Windows images over 4 GiB in ESD format can't be used.** Microsoft's own ISO downloads are normally fine.
- **No persistent storage** for live Linux sticks, and no multi-boot. [Ventoy](https://www.ventoy.net) does both.
- Microsoft can change Windows setup so that the setup options stop working.

## Problems?

See [Troubleshooting](docs/troubleshooting.md), or [open an issue](https://github.com/BloodshedRomance/rufina/issues) with the text from the **Log** button.

## Contributing

[How it works](docs/how-it-works.md) explains the design. To run it from source:

```sh
git clone https://github.com/BloodshedRomance/rufina
cd rufina
python -m venv .venv
.venv/bin/pip install -e ".[gui,dev]"
.venv/bin/rufina
.venv/bin/pytest
```

The tests never touch a real drive. Some are skipped unless `mkisofs` (or `genisoimage`) and `wimlib-imagex` are installed.

## License

[GPL-3.0-or-later](LICENSE). Rufina is inspired by Rufus but shares no code with it and isn't affiliated with it.
