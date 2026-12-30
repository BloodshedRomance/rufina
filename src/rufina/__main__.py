from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

from . import __version__


def menu_files() -> tuple[Path, Path]:
    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    return (
        data / "applications/rufina.desktop",
        data / "icons/hicolor/scalable/apps/rufina.svg",
    )


def launch_command() -> str | None:
    """The file a menu entry should start: the AppImage we run from, or the command."""
    image, mounted = os.environ.get("APPIMAGE"), os.environ.get("APPDIR")
    # Other AppImages pass these variables on, so check that they are about us.
    if image and mounted and Path(__file__).resolve().is_relative_to(Path(mounted).resolve()):
        return image
    return shutil.which("rufina")


def add_menu_entry() -> None:
    entry, icon = menu_files()
    command = launch_command()
    if not command:
        sys.exit("rufina is not on your PATH, so a menu entry would not work.")
    entry.parent.mkdir(parents=True, exist_ok=True)
    icon.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(Path(__file__).with_name("rufina.svg"), icon)
    quoted = '"' + "".join("\\" + c if c in '"\\`$' else c for c in command) + '"'
    text = Path(__file__).with_name("rufina.desktop").read_text()
    entry.write_text(text.replace("Exec=rufina", "Exec=" + quoted.replace("%", "%%")))
    print(f"Added {entry}")


def remove_menu_entry() -> None:
    for path in menu_files():
        path.unlink(missing_ok=True)
    print("Removed the menu entry")


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="rufina", description="Write bootable USB sticks from Linux and macOS."
    )
    parser.add_argument("image", nargs="?", help="image to open")
    parser.add_argument("--version", action="version", version=f"Rufina {__version__}")
    parser.set_defaults(add_menu_entry=False, remove_menu_entry=False)
    if sys.platform != "darwin":
        parser.add_argument("--add-menu-entry", action="store_true", help="add to the app menu")
        parser.add_argument(
            "--remove-menu-entry", action="store_true", help="undo --add-menu-entry"
        )
    args = parser.parse_args()
    if args.add_menu_entry:
        add_menu_entry()
        return 0
    if args.remove_menu_entry:
        remove_menu_entry()
        return 0
    try:
        from .gui import main as gui
    except ImportError as exc:
        sys.exit(f"Cannot start the window: {exc}\nIs PySide6 installed?")
    return gui(["rufina", *([args.image] if args.image else [])])


if __name__ == "__main__":
    sys.exit(main())
