import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from rufina import gui, images  # noqa: E402
from rufina.udisks import Drive  # noqa: E402

A = Drive("/a", "/dev/zz1", "A", "1", 10**9, True)
B = Drive("/b", "/dev/zz2", "B", "2", 10**9, True)


@pytest.fixture
def window():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    win = gui.MainWindow(watch=False)
    yield win
    win.close()
    app.processEvents()


def raw(path="/x/a.iso"):
    return images.ImageInfo(path, 5, images.Mode.RAW, "Hybrid ISO image", 5)


def test_start_needs_a_drive_and_an_image(window):
    assert not window.start_button.isEnabled()
    window.set_drives([A])
    assert not window.start_button.isEnabled()
    window.image = raw()
    window._update()
    assert window.start_button.isEnabled()
    window.set_drives([])
    assert not window.start_button.isEnabled()


def test_selection_follows_the_drive_not_the_row(window):
    window.set_drives([B])
    window.set_drives([A, B])
    assert window.drive == B


def test_list_is_frozen_while_writing(window):
    window.set_drives([A])
    window._busy = "write"
    window.set_drives([B])
    assert window.drive == A
    window._busy = ""


def test_declining_the_question_writes_nothing(window, monkeypatch):
    window.set_drives([A])
    window.image = raw()
    monkeypatch.setattr(window, "_confirm", lambda drive: False)
    monkeypatch.setattr(window, "_run", lambda *a: pytest.fail("started anyway"))
    window.start()


def test_windows_dialog(window):
    dialog = gui.WindowsDialog(window)
    assert not dialog.options()
    dialog.user_on.setChecked(True)
    dialog.user.setText("bad&name")
    dialog._accept()
    assert dialog.result() == 0
    assert not dialog.problem.isHidden()
    dialog.user.setText("ann")
    dialog._accept()
    assert dialog.result() == 1
    assert dialog.options().local_user == "ann"


def test_wrapped_text_is_not_cut_off(window):
    window.show()
    QtWidgets.QApplication.processEvents()
    window.image = raw()
    window.image.warning = "A long warning about this image. " * 12
    window._update()
    dialog = gui.WindowsDialog(window)
    dialog.show()
    QtWidgets.QApplication.processEvents()
    label = window.image_label
    assert label.height() >= label.heightForWidth(label.width())
    for label in dialog.findChildren(QtWidgets.QLabel):
        if label.isVisible():
            assert label.height() >= label.heightForWidth(label.width())
    dialog.close()
