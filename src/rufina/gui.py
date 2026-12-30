"""The Qt window."""

from __future__ import annotations

import os
import sys
import threading
import time

from PySide6.QtCore import QSettings, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QFontDatabase, QIcon
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import __version__, images, jobs, unattend
from .images import ImageInfo, Mode
from .udisks import DiskError, Drive, UDisks, human_size

ICON = os.path.join(os.path.dirname(__file__), "rufina.svg")
POLL_SECONDS = 2
FOLDER_KEY = "image_folder"


class DriveWatcher(QThread):
    """List the drives every couple of seconds, away from the UI thread."""

    changed = Signal(list)
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.hard_drives = False
        self.paused = False
        self._wake = threading.Event()
        self._stop = False

    def poke(self) -> None:
        self._wake.set()

    def stop(self) -> None:
        self._stop = True
        self._wake.set()
        self.wait()

    def run(self) -> None:
        udisks = None
        while not self._stop:
            self._wake.clear()
            if not self.paused:
                try:
                    udisks = udisks or UDisks()
                    self.changed.emit(udisks.drives(self.hard_drives))
                except (DiskError, OSError) as exc:
                    self.failed.emit(str(exc))
                    udisks = None
            self._wake.wait(POLL_SECONDS)
        if udisks:
            udisks.close()


class Worker(QThread):
    """Run one function with a Job and report how it ended."""

    progress = Signal(str, object, object)  # object: sizes overflow a C int
    log = Signal(str)
    # "ok", "cancelled" or "error", then a result or a message
    ended = Signal(str, object)

    def __init__(self, work, parent=None):
        super().__init__(parent)
        self._work = work
        self._last = ("", 0.0)
        self.job = jobs.Job(self._progress, self.log.emit)

    def _progress(self, phase: str, done: int, total: int) -> None:
        now = time.monotonic()
        if phase == self._last[0] and now - self._last[1] < 0.1 and done < total:
            return
        self._last = (phase, now)
        self.progress.emit(phase, done, total)

    def run(self) -> None:
        try:
            result = self._work(self.job)
        except jobs.Cancelled:
            self.ended.emit("cancelled", None)
        except Exception as exc:  # shown to the user; a thread must not die silently
            text = str(exc) or type(exc).__name__
            if isinstance(exc, OSError) and exc.strerror:
                text = f"{exc.strerror} ({exc.filename})" if exc.filename else exc.strerror
            self.ended.emit("error", text)
        else:
            self.ended.emit("ok", result)


class WindowsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Windows setup options")
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Change how Windows installs from this stick:"))
        self.bypass = QCheckBox("Skip the TPM, Secure Boot, CPU, RAM and disk size checks")
        self.offline = QCheckBox("Allow setup without internet or a Microsoft account")
        self.privacy = QCheckBox("Turn off data collection and skip the privacy questions")
        self.bitlocker = QCheckBox("Don't encrypt the PC's drive automatically")
        self.user_on = QCheckBox("Create a local administrator account named:")
        self.user = QLineEdit()
        self.user.setEnabled(False)
        self.user.setMaxLength(20)
        self.user.setAccessibleName("Local account name")
        for box in (self.bypass, self.offline, self.privacy, self.bitlocker, self.user_on):
            layout.addWidget(box)
        layout.addWidget(self.user)
        self.problem = QLabel()
        self.problem.setWordWrap(True)
        self.problem.hide()
        layout.addWidget(self.problem)
        note = QLabel(
            "Leave everything unticked for a standard installer. The account has no password "
            "at first; Windows asks for one at the first sign-in."
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Continue")
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.user_on.toggled.connect(self.user.setEnabled)
        self.setMinimumWidth(460)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        _fit_height(self, self)

    def options(self) -> unattend.WindowsOptions:
        return unattend.WindowsOptions(
            bypass_requirements=self.bypass.isChecked(),
            allow_offline_account=self.offline.isChecked(),
            local_user=self.user.text().strip() if self.user_on.isChecked() else "",
            skip_privacy=self.privacy.isChecked(),
            no_bitlocker=self.bitlocker.isChecked(),
        )

    def _accept(self) -> None:
        name = self.user.text().strip()
        problem = None
        if self.user_on.isChecked():
            problem = unattend.username_problem(name) if name else "Enter an account name."
        if problem:
            self.problem.setText(problem)
            self.problem.show()
            _fit_height(self, self)
            self.user.setFocus()
        else:
            self.accept()


class LogDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Log")
        self.resize(640, 360)
        layout = QVBoxLayout(self)
        self.text = QPlainTextEdit(readOnly=True)
        self.text.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        layout.addWidget(self.text)

    def add(self, line: str) -> None:
        self.text.appendPlainText(f"{time.strftime('%H:%M:%S')}  {line}")


class MainWindow(QMainWindow):
    def __init__(self, watch: bool = True):
        super().__init__()
        self.setWindowTitle("Rufina")
        self.setAcceptDrops(True)
        self.image: ImageInfo | None = None
        self.worker: Worker | None = None
        self._busy = ""  # "", "read" (harmless) or "write"
        self._inhibitor: int | None = None
        self._phase_start = ("", 0.0, 0)
        self._label_edited = False
        self._closing = False
        self.logs = LogDialog(self)
        self._build()
        self._update()

        self.watcher = DriveWatcher(self)
        self.watcher.changed.connect(self.set_drives)
        self.watcher.failed.connect(self._watch_failed)
        if watch:
            self.watcher.start()

    # -- layout

    def _build(self) -> None:
        root = QWidget()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)

        box = QGroupBox("Drive")
        form = QFormLayout(box)
        self.drive_box = QComboBox()
        self.drive_box.setMinimumContentsLength(38)
        self.drive_box.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        form.addRow("&Device:", self.drive_box)
        self.show_hard = QCheckBox("Show USB &hard drives and SSDs")
        form.addRow("", self.show_hard)
        self.source_box = QComboBox()
        self.source_box.addItem("Disk or ISO image", "image")
        self.source_box.addItem("Nothing, only format the stick", "format")
        self.select_button = QPushButton("&Select…")
        row = QHBoxLayout()
        row.addWidget(self.source_box, 1)
        row.addWidget(self.select_button)
        form.addRow("&Boot from:", _wrap(row))
        form.itemAt(form.rowCount() - 1, QFormLayout.ItemRole.LabelRole).widget().setBuddy(
            self.source_box
        )
        self.image_label = QLabel()
        self.image_label.setWordWrap(True)
        self.image_label.setTextFormat(Qt.TextFormat.PlainText)
        self.image_label.setMinimumHeight(self.fontMetrics().lineSpacing() * 3)
        self.image_label.setAlignment(Qt.AlignmentFlag.AlignTop)
        form.addRow("", self.image_label)
        outer.addWidget(box)

        box = QGroupBox("Format")
        form = QFormLayout(box)
        self.scheme_box = QComboBox()
        self.scheme_box.addItem("GPT", "gpt")
        self.scheme_box.addItem("MBR", "dos")
        form.addRow("&Partition scheme:", self.scheme_box)
        self.fs_box = QComboBox()
        for key, (name, _) in jobs.FILESYSTEMS.items():
            self.fs_box.addItem(name, key)
        form.addRow("&File system:", self.fs_box)
        self.label_edit = QLineEdit()
        self.label_edit.setMaxLength(32)
        form.addRow("Volume &label:", self.label_edit)
        self.verify = QCheckBox("&Verify the stick after writing")
        self.verify.setChecked(True)
        form.addRow("", self.verify)
        outer.addWidget(box)

        box = QGroupBox("Status")
        column = QVBoxLayout(box)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.status = QLabel("Ready")
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        column.addWidget(self.bar)
        column.addWidget(self.status)
        outer.addWidget(box)
        outer.addStretch(1)

        row = QHBoxLayout()
        self.sums_button = QToolButton(text="Checksums")
        self.log_button = QToolButton(text="Log")
        self.about_button = QToolButton(text="About")
        for button in (self.sums_button, self.log_button, self.about_button):
            row.addWidget(button)
        row.addStretch(1)
        self.start_button = QPushButton("Start")
        self.close_button = QPushButton("Close")
        row.addWidget(self.start_button)
        row.addWidget(self.close_button)
        outer.addLayout(row)

        self.show_hard.toggled.connect(self._hard_toggled)
        self.drive_box.currentIndexChanged.connect(self._update)
        self.source_box.currentIndexChanged.connect(self._update)
        self.select_button.clicked.connect(self.choose_image)
        self.label_edit.textEdited.connect(self._mark_label)
        self.sums_button.clicked.connect(self.checksums)
        self.log_button.clicked.connect(self.logs.show)
        self.about_button.clicked.connect(self.about)
        self.start_button.clicked.connect(self.start)
        self.close_button.clicked.connect(self._close_or_cancel)

    def _update(self) -> None:
        """Bring every control in line with the current state."""
        idle = not self._busy
        formatting = self.source_box.currentData() == "format"
        files = bool(self.image and self.image.mode is Mode.FILES)
        for widget in (self.drive_box, self.show_hard, self.source_box):
            widget.setEnabled(idle)
        self.select_button.setEnabled(idle and not formatting)
        self.scheme_box.setEnabled(idle and (formatting or files))
        self.fs_box.setEnabled(idle and formatting)
        self.label_edit.setEnabled(idle and (formatting or files))
        self.verify.setEnabled(idle and not formatting)
        self.sums_button.setEnabled(idle and self.image is not None and not formatting)
        self.start_button.setEnabled(
            idle and self.drive is not None and (formatting or self.image is not None)
        )
        self.close_button.setText("Close" if idle else "Cancel")
        self.close_button.setEnabled(True)
        if not formatting and files:
            self.fs_box.setCurrentIndex(self.fs_box.findData("vfat"))
        if formatting:
            self.image_label.setText("The stick will be empty and not bootable.")
        elif not self.image:
            self.image_label.setText("Choose an image, or drop one on this window.")
        else:
            self.image_label.setText(self._image_text(self.image))
        if self.isVisible():
            _fit_height(self, self.centralWidget())

    @staticmethod
    def _image_text(image: ImageInfo) -> str:
        text = f"{os.path.basename(image.path)}\n{image.description}, "
        text += human_size(image.file_size)
        if image.mode is Mode.FILES:
            text += "\nThe stick will start on UEFI computers only."
        if image.warning:
            text += f"\nWarning: {image.warning}"
        return text

    # -- drives

    @property
    def drive(self) -> Drive | None:
        return self.drive_box.currentData()

    def set_drives(self, drives: list[Drive]) -> None:
        if self._busy == "write":
            return
        shown = [self.drive_box.itemData(i) for i in range(self.drive_box.count())]
        if drives and [(d, d.contents) for d in drives] == [
            (d, d.contents) for d in shown if d is not None
        ]:
            return
        current = self.drive
        self.drive_box.blockSignals(True)
        self.drive_box.clear()
        for drive in drives:
            self.drive_box.addItem(drive.title, drive)
        if not drives:
            self.drive_box.addItem("No USB stick found", None)
        elif current in drives:
            self.drive_box.setCurrentIndex(drives.index(current))
        self.drive_box.blockSignals(False)
        self._update()

    def _watch_failed(self, text: str) -> None:
        self.set_drives([])
        self.drive_box.setItemText(0, text)

    def _hard_toggled(self, on: bool) -> None:
        self.watcher.hard_drives = on
        self.watcher.poke()

    # -- image

    def choose_image(self) -> None:
        settings = QSettings()
        folder = settings.value(FOLDER_KEY, os.path.expanduser("~/Downloads"))
        patterns = " ".join(f"*.{s} *.{s.upper()}" for s in images.SUFFIXES)
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose an image", folder, f"Images ({patterns});;All files (*)"
        )
        if path:
            settings.setValue(FOLDER_KEY, os.path.dirname(path))
            self.load_image(path)

    def load_image(self, path: str) -> None:
        if self._busy:
            return
        self.source_box.setCurrentIndex(0)
        self.status.setText("Reading the image…")
        self._run("read", lambda job: images.probe(path), self._image_loaded)

    def _image_loaded(self, outcome: str, result) -> None:
        self.bar.setRange(0, 1)
        self.bar.setValue(0)
        if outcome != "ok":
            self.image = None
            self.status.setText("Ready")
            if outcome == "error":
                self._error("Cannot use this file", result)
            return
        self.image = result
        if not self._label_edited:
            self.label_edit.setText(jobs.clean_label(result.label, "vfat"))
        self.status.setText("Ready")
        self.logs.add(f"{result.path}: {result.description}")

    def _mark_label(self, text: str) -> None:
        self._label_edited = bool(text)

    def dragEnterEvent(self, event) -> None:
        urls = event.mimeData().urls()
        if not self._busy and len(urls) == 1 and urls[0].isLocalFile():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        self.load_image(event.mimeData().urls()[0].toLocalFile())

    # -- actions

    def start(self) -> None:
        drive, image = self.drive, self.image
        formatting = self.source_box.currentData() == "format"
        if drive is None or (image is None and not formatting):
            return
        options = None
        if not formatting and image.windows:
            dialog = WindowsDialog(self)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            options = dialog.options()
        if not self._confirm(drive):
            return

        scheme, fs = self.scheme_box.currentData(), self.fs_box.currentData()
        label, verify = self.label_edit.text(), self.verify.isChecked()

        def work(job: jobs.Job) -> None:
            with UDisks() as udisks:
                if formatting:
                    jobs.format_drive(udisks, drive, job, scheme=scheme, fs=fs, label=label)
                else:
                    jobs.run(udisks, drive, image, job, scheme=scheme, label=label,
                             verify=verify, options=options)  # fmt: skip

        what = "Formatting" if formatting else f"Writing {image.path} to"
        self.logs.add(f"{what} {drive.title}")
        self._run("write", work, self._written)

    def _confirm(self, drive: Drive) -> bool:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Erase this drive?")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(f"Everything on this drive will be erased:\n\n{drive.title}")
        found = "\n".join(f"• {c}" for c in drive.contents) or "• nothing recognised"
        box.setInformativeText(f"It currently holds:\n{found}")
        erase = box.addButton("Erase and continue", QMessageBox.ButtonRole.DestructiveRole)
        cancel = box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        return box.clickedButton() is erase

    def _written(self, outcome: str, result) -> None:
        self.bar.setRange(0, 1)
        self.bar.setValue(1 if outcome == "ok" else 0)
        if outcome == "ok":
            text = "Done. You can unplug the stick."
        elif outcome == "cancelled":
            text = "Cancelled. The stick may be incomplete; write or format it again before use."
        else:
            text = f"Failed: {result}"
        self.status.setText(text)
        self.logs.add(text)
        self.watcher.poke()
        if outcome == "error":
            self._error("The stick was not finished", result)
        elif self.isVisible():
            QApplication.alert(self)

    def checksums(self) -> None:
        path = self.image.path

        def work(job: jobs.Job) -> dict[str, str]:
            def progress(done, total):
                job.check()
                job.progress("Reading", done, total)

            return images.checksums(path, progress)

        self._run("read", work, self._show_checksums)

    def _show_checksums(self, outcome: str, result) -> None:
        self.bar.setRange(0, 1)
        self.bar.setValue(0)
        self.status.setText("Ready")
        if outcome == "error":
            self._error("Cannot read the image", result)
        if outcome != "ok":
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Checksums")
        dialog.resize(760, 0)
        form = QFormLayout(dialog)
        fixed = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        for name, digest in result.items():
            field = QLineEdit(digest, readOnly=True)
            field.setFont(fixed)
            field.setCursorPosition(0)
            form.addRow(name.upper().replace("SHA", "SHA-") + ":", field)
        expected = QLineEdit(placeholderText="Paste the checksum from the download page")
        verdict = QLabel("")

        def compare(text: str) -> None:
            text = text.strip().lower()
            match = next((n for n, d in result.items() if d == text), None)
            if not text:
                verdict.setText("")
            elif match:
                verdict.setText(f"Match ({match.upper().replace('SHA', 'SHA-')})")
            else:
                verdict.setText("No match")

        expected.textChanged.connect(compare)
        form.addRow("Compare:", expected)
        form.addRow("", verdict)
        dialog.exec()

    def about(self) -> None:
        QMessageBox.about(
            self,
            "About Rufina",
            f"<h3>Rufina {__version__}</h3>"
            "<p>Write bootable USB sticks from Linux.</p>"
            "<p>Free software under the GNU GPL, version 3 or later.<br>"
            '<a href="https://github.com/BloodshedRomance/rufina">'
            "github.com/BloodshedRomance/rufina</a></p>"
            "<p>Inspired by Rufus, but not affiliated with it.</p>",
        )

    def _error(self, title: str, text: str) -> None:
        box = QMessageBox(QMessageBox.Icon.Critical, title, title, parent=self)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setInformativeText(str(text))
        box.exec()

    # -- background work

    def _run(self, kind: str, work, done) -> None:
        self._busy = kind
        self.watcher.paused = kind == "write"
        self._update()
        self.bar.setRange(0, 0)
        self._phase_start = ("", 0.0, 0)
        if kind == "write":
            self._inhibitor = _inhibit_sleep()
        worker = self.worker = Worker(work, self)
        worker.progress.connect(self._show_progress)
        worker.log.connect(self.logs.add)

        def ended(outcome: str, result) -> None:
            worker.wait()
            worker.deleteLater()
            self.worker = None
            self._busy = ""
            self.watcher.paused = False
            if self._inhibitor is not None:
                os.close(self._inhibitor)
                self._inhibitor = None
            if self._closing:
                self.close()
                return
            self._update()
            done(outcome, result)
            self._update()

        worker.ended.connect(ended, Qt.ConnectionType.QueuedConnection)
        worker.start()

    def _show_progress(self, phase: str, done: int, total: int) -> None:
        if not self._busy:
            return
        now = time.monotonic()
        if phase != self._phase_start[0]:
            self._phase_start = (phase, now, done)
        if not total:
            self.bar.setRange(0, 0)
            self.status.setText(f"{phase}…")
            return
        self.bar.setRange(0, 1000)
        self.bar.setValue(int(done * 1000 / total))
        text = f"{phase}: {human_size(done)} of {human_size(total)}"
        elapsed = now - self._phase_start[1]
        rate = (done - self._phase_start[2]) / elapsed if elapsed > 2 else 0
        if rate > 0:
            left = int((total - done) / rate)
            text += f", {human_size(rate)}/s, {left // 60}:{left % 60:02d} left"
        self.status.setText(text)

    def _close_or_cancel(self) -> None:
        if self.worker:
            self.worker.job.cancel()
            self.close_button.setEnabled(False)
            self.status.setText("Cancelling…")
        else:
            self.close()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        _fit_height(self, self.centralWidget())

    def closeEvent(self, event) -> None:
        if self.worker:
            if self._busy == "write" and not self._closing:
                answer = QMessageBox.question(
                    self,
                    "Stop writing?",
                    "The stick is not finished. Stop and close Rufina?",
                )
                if answer != QMessageBox.StandardButton.Yes:
                    event.ignore()
                    return
            if self.worker:  # it may have ended while the question was open
                self._closing = True
                self.worker.job.cancel()
                self.status.setText("Stopping…")
                event.ignore()
                return
        self.watcher.stop()
        event.accept()


def _fit_height(window: QWidget, content: QWidget) -> None:
    """Grow a window so that wrapped text isn't cut off; Qt doesn't do this for top levels."""
    layout = content.layout()
    layout.activate()
    missing = layout.totalHeightForWidth(content.width()) - content.height()
    if missing > 0:
        window.resize(window.width(), window.height() + missing)


def _wrap(layout) -> QWidget:
    widget = QWidget()
    layout.setContentsMargins(0, 0, 0, 0)
    widget.setLayout(layout)
    return widget


def _inhibit_sleep() -> int | None:
    """Keep the computer awake while the returned descriptor is open."""
    from jeepney import DBusAddress, MessageType, new_method_call
    from jeepney.io.blocking import open_dbus_connection

    address = DBusAddress(
        "/org/freedesktop/login1", "org.freedesktop.login1", "org.freedesktop.login1.Manager"
    )
    args = ("sleep:idle", "Rufina", "Writing a USB stick", "block")
    try:
        with open_dbus_connection(bus="SYSTEM", enable_fds=True) as conn:
            reply = conn.send_and_get_reply(
                new_method_call(address, "Inhibit", "ssss", args), timeout=5
            )
            if reply.header.message_type == MessageType.error:
                return None
            return reply.body[0].to_raw_fd()
    except Exception:  # a nicety: never let it block the actual work
        return None


def main(argv: list[str]) -> int:
    app = QApplication(argv)
    app.setApplicationName("rufina")
    app.setOrganizationName("rufina")
    app.setApplicationDisplayName("Rufina")
    app.setDesktopFileName("rufina")
    app.setWindowIcon(QIcon(ICON))
    window = MainWindow()
    window.show()
    if len(argv) > 1:
        path = os.path.abspath(argv[1])
        QTimer.singleShot(0, lambda: window.load_image(path))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main(sys.argv))
