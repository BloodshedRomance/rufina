# Troubleshooting

**Rufina doesn't open after using the installer.**
Run `~/.local/bin/rufina` in a terminal to see the reason. If it mentions the "xcb" plugin, run `sudo apt install libxcb-cursor0` (Debian, Ubuntu) or `sudo dnf install xcb-util-cursor` (Fedora).

**The AppImage doesn't start.**
Check that the file is executable, then run it in a terminal to see the reason. If it mentions FUSE, run `sudo apt install fuse3`, `sudo dnf install fuse3` or `sudo pacman -S fuse3`, or start it with `--appimage-extract-and-run`.

**My stick isn't listed.**
Run `lsblk`. If the stick is missing there too, try another port. If it's there:
- External hard drives and SSDs need "Show USB hard drives and SSDs".
- Sticks with a write-protect switch are hidden while it's on.
- Sticks in use by the running system are hidden on purpose.

**"UDisks2 is not running."**
Install it with the [command for your system](../README.md#install). It starts by itself when needed.

**"Permission was not granted", but I never saw a password prompt.**
Your desktop needs a polkit agent. KDE, GNOME, Cinnamon, Xfce and MATE include one. On a bare window manager, install and start one, such as `lxqt-policykit`.

**"The stick is in use."**
Close file managers, terminals and programs that have files open on the stick.

**"Verification failed."**
The stick returned different data than was written. Try again in another port. If it fails again, the stick is faulty or has less space than it claims.

**The computer doesn't start from the stick.**
- Open the boot menu (often F12, F11, F8 or Esc) and choose the USB entry.
- For Windows sticks, turn off "Legacy" or "CSM" boot. They need UEFI.
- Some Linux images don't support Secure Boot. Turn it off in the firmware settings to check.

**The Windows options had no effect.**
They're stored in `autounattend.xml` at the top of the stick. Check that the file is there. Setup only reads it when the computer starts from the stick, not when you run `setup.exe` inside Windows.
