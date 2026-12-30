from pathlib import Path

import rufina
from rufina import __main__ as main


def test_menu_entry_points_at_our_own_appimage_only(monkeypatch, tmp_path):
    monkeypatch.setattr(main.shutil, "which", lambda name: "/usr/bin/rufina")
    monkeypatch.setenv("APPIMAGE", "/home/me/Rufina.AppImage")
    monkeypatch.setenv("APPDIR", str(Path(rufina.__file__).parent.parent))
    assert main.launch_command() == "/home/me/Rufina.AppImage"
    monkeypatch.setenv("APPDIR", str(tmp_path))  # inherited from some other AppImage
    assert main.launch_command() == "/usr/bin/rufina"


def test_menu_entry_is_written_and_removed(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setattr(main, "launch_command", lambda: "/a b/100%/rufina")
    main.add_menu_entry()
    entry, icon = main.menu_files()
    assert 'Exec="/a b/100%%/rufina" %f' in entry.read_text()
    assert icon.exists()
    main.remove_menu_entry()
    assert not entry.exists() and not icon.exists()
