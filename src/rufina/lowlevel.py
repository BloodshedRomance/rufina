"""Small operations that Linux and macOS spell differently."""

from __future__ import annotations

import os
import stat
import struct
import subprocess
import sys
from collections.abc import Callable

MAC = sys.platform == "darwin"
if MAC:
    import errno
    import fcntl

    DKIOCGETBLOCKSIZE = 0x40046418
    DKIOCGETBLOCKCOUNT = 0x40086419
    DKIOCSYNCHRONIZECACHE = 0x20006416


def _is_device(fd: int) -> bool:
    mode = os.fstat(fd).st_mode
    return stat.S_ISCHR(mode) or stat.S_ISBLK(mode)


def device_size(fd: int) -> int:
    if MAC and _is_device(fd):
        block = struct.unpack("I", fcntl.ioctl(fd, DKIOCGETBLOCKSIZE, bytes(4)))[0]
        return block * struct.unpack("Q", fcntl.ioctl(fd, DKIOCGETBLOCKCOUNT, bytes(8)))[0]
    return os.lseek(fd, 0, os.SEEK_END)


def flush_data(fd: int) -> None:
    """Push written data out, so that progress reflects the stick and not the cache."""
    if not MAC:
        os.fdatasync(fd)
    elif not _is_device(fd):  # raw devices on macOS have no cache to flush
        os.fsync(fd)


def flush(fd: int) -> None:
    """Make sure everything written so far is on the stick."""
    if not MAC:
        os.fsync(fd)
        return
    try:
        if _is_device(fd):
            fcntl.ioctl(fd, DKIOCSYNCHRONIZECACHE)
        else:
            fcntl.fcntl(fd, fcntl.F_FULLFSYNC)
    except OSError as exc:
        # Many sticks don't implement the command. A real write error is different.
        if exc.errno not in (errno.ENOTSUP, errno.ENOTTY, errno.EINVAL, errno.EOPNOTSUPP):
            raise
        if not _is_device(fd):
            os.fsync(fd)


def flush_folder(path: str) -> None:
    if MAC:
        os.sync()
        return
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def bypass_cache(fd: int) -> None:
    """Don't keep what is written in memory. Only needed where drop_cache can't evict it."""
    if MAC and not _is_device(fd):
        fcntl.fcntl(fd, fcntl.F_NOCACHE, 1)


def drop_cache(fd: int) -> None:
    """Make the next reads come from the stick itself."""
    if MAC:
        bypass_cache(fd)
    else:
        os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)


def keep_awake() -> Callable[[], None] | None:
    """Keep the computer awake until the returned function is called."""
    try:
        return _keep_awake_mac() if MAC else _keep_awake_linux()
    except Exception:  # a nicety: never let it block the actual work
        return None


def _keep_awake_mac() -> Callable[[], None]:
    process = subprocess.Popen(["/usr/bin/caffeinate", "-i", "-s", "-w", str(os.getpid())])

    def stop() -> None:
        process.terminate()
        process.wait()

    return stop


def _keep_awake_linux() -> Callable[[], None] | None:
    from jeepney import DBusAddress, MessageType, new_method_call
    from jeepney.io.blocking import open_dbus_connection

    address = DBusAddress(
        "/org/freedesktop/login1", "org.freedesktop.login1", "org.freedesktop.login1.Manager"
    )
    args = ("sleep:idle", "Rufina", "Writing a USB stick", "block")
    with open_dbus_connection(bus="SYSTEM", enable_fds=True) as conn:
        message = new_method_call(address, "Inhibit", "ssss", args)
        reply = conn.send_and_get_reply(message, timeout=5)
        if reply.header.message_type == MessageType.error:
            return None
        fd = reply.body[0].to_raw_fd()
    return lambda: os.close(fd)
