# Stickwright

Write bootable USB sticks from Linux, in one simple window.

If you miss [Rufus](https://rufus.ie) on Linux, this is for you. Pick a stick, pick an image, press Start.

![The main window](docs/main.png)

## What it does

- **Writes Linux ISOs and disk images** exactly as they are, including `.gz`, `.xz`, `.bz2`, `.zst` and `.zip` files
- **Makes Windows 10 and 11 installers** from Microsoft's ISO, and splits the oversized `install.wim` for you
- **Adjusts Windows setup** if you want: skip the TPM and Secure Boot checks, use a local account, turn off data collection, prevent automatic drive encryption
- **Verifies** the stick by reading everything back
- **Formats sticks** as FAT32, exFAT, NTFS or ext4, with GPT or MBR
- **Checks downloads** with MD5, SHA-1, SHA-256 and SHA-512

It never runs as root. [UDisks2](https://github.com/storaged-project/udisks), which most Linux desktops already use to mount USB sticks, does the disk work, and your desktop asks for your password when it's needed.

> [!NOTE]
> Stickwright is new. It has been [tested in virtual machines](docs/testing.md), including booting the finished sticks, but not yet on physical ones or through a complete Windows installation.

## Install

You need Python 3.11 or newer and UDisks2.

On Arch, CachyOS and similar:

```sh
sudo pacman -S --needed python-pipx pyside6 udisks2 dosfstools exfatprogs
pipx install --system-site-packages git+https://github.com/BloodshedRomance/stickwright
stickwright --add-menu-entry
```

On other distributions, install `pipx`, `udisks2` and `dosfstools` with your package manager, then let pipx fetch the window toolkit:

```sh
pipx install "stickwright[gui] @ git+https://github.com/BloodshedRomance/stickwright"
stickwright --add-menu-entry
```

If the `stickwright` command isn't found, run `pipx ensurepath` and open a new terminal.

Formatting as NTFS also needs `mkfs.ntfs`, from the `ntfs-3g` or `ntfsprogs` package.

To uninstall, run `stickwright --remove-menu-entry` and then `pipx uninstall stickwright`.

## Use

1. Plug in the stick. It appears under **Device** within a couple of seconds.
2. Press **Select**, or drop an image on the window.
3. Press **Start**. For a Windows ISO, choose any setup options you want.

   ![Windows setup options](docs/windows-options.png)
4. Check the drive name in the warning, then confirm. **Everything on the stick is erased.**

Wait for "Done" before you unplug it. To make a used stick ordinary again, set **Boot from** to "Nothing, only format the stick".

## Will it erase the wrong drive?

Stickwright is built to make that hard:

- Only USB drives and memory cards are listed. Internal drives never are.
- USB hard drives and SSDs stay hidden until you tick a box.
- A drive that holds your running system or active swap is never listed.
- The warning names the drive and what's on it. The default answer is Cancel.
- Just before writing, it checks that the drive you chose is still the one plugged in.

You still have to pick the right stick if several are plugged in.

## Limits

- **Windows sticks start on UEFI computers only**, not in legacy BIOS mode. PCs made since about 2012 have UEFI.
- **Windows images over 4 GiB in ESD format can't be used.** Microsoft's own ISO downloads are normally fine.
- **No persistent storage** for live Linux sticks, and no multi-boot. [Ventoy](https://www.ventoy.net) does both.
- Microsoft can change Windows setup so that the setup options stop working.

## Problems?

See [Troubleshooting](docs/troubleshooting.md), or [open an issue](https://github.com/BloodshedRomance/stickwright/issues) with the text from the **Log** button.

## Contributing

[How it works](docs/how-it-works.md) explains the design. To run it from source:

```sh
git clone https://github.com/BloodshedRomance/stickwright
cd stickwright
python -m venv .venv
.venv/bin/pip install -e ".[gui,dev]"
.venv/bin/stickwright
.venv/bin/pytest
```

The tests never touch a real drive. Some are skipped unless `mkisofs` (or `genisoimage`) and `wimlib-imagex` are installed.

## License

[GPL-3.0-or-later](LICENSE). Stickwright is inspired by Rufus but shares no code with it and isn't affiliated with it.
