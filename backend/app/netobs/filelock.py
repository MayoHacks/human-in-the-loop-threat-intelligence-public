"""One exclusive lock on a file, shared by every local writer in ``app.netobs``.

Counting what is stored and publishing a new record must be one step even with several threads or
server processes, so a writer takes this lock around both. The lock is a file in the directory it
guards, released when the block ends or the process dies. Nothing here reads or writes the file's
content.
"""

import contextlib
import sys
from collections.abc import Iterator
from pathlib import Path

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl


@contextlib.contextmanager
def exclusive(lock_file: Path) -> Iterator[None]:
    """Holds an exclusive lock on ``lock_file`` (created if missing) for the block."""
    with lock_file.open("a+b") as handle:
        if sys.platform == "win32":
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
