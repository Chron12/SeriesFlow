"""Atomic, locked JSON I/O for config and settings files.

Writers must not use plain open(path, 'w') + json.dump: a reader (web
worker, cleanup subprocess) can observe a truncated file, and a crash
mid-write corrupts it. atomic_write_json writes to a temp file in the
same directory and renames it over the target, so readers always see
either the old or the new complete file. locked() serializes
read-modify-write cycles between processes and threads so concurrent
writers cannot clobber each other's changes.
"""
import fcntl
import json
import os
import tempfile
from contextlib import contextmanager


@contextmanager
def locked(path):
    """Exclusive advisory lock (fcntl.flock) on path + '.lock'.

    The lock file persists; removing it would race with waiters. Blocks
    other processes/threads holding or waiting on the same lock until
    the context exits.
    """
    directory = os.path.dirname(os.path.abspath(path)) or '.'
    os.makedirs(directory, exist_ok=True)
    with open(path + '.lock', 'a') as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def atomic_write_json(path, data):
    """Write data as JSON to path atomically.

    Writes to a temp file in the same directory, flushes and fsyncs it,
    then os.replace()s it over path. On any error the temp file is
    removed and path is left untouched.
    """
    directory = os.path.dirname(os.path.abspath(path)) or '.'
    os.makedirs(directory, exist_ok=True)
    temp_file = tempfile.NamedTemporaryFile(
        'w',
        dir=directory,
        prefix=os.path.basename(path) + '.',
        suffix='.tmp',
        delete=False)
    temp_path = temp_file.name
    try:
        json.dump(data, temp_file, indent=4)
        temp_file.flush()
        os.fsync(temp_file.fileno())
        temp_file.close()
        os.replace(temp_path, path)
    except BaseException:
        temp_file.close()
        try:
            os.unlink(temp_path)
        except OSError:
            pass
        raise