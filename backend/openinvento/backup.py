"""Instance backup: a consistent database copy plus the rest of the data directory, as a ZIP archive."""

import os
import sqlite3
import tempfile
import zipfile

from django.conf import settings
from django.db import connection

from modules.external import STATE_FILE

# Name of the database copy in the backup archive, as in a default data directory.
BACKUP_DATABASE_NAME = "db.sqlite3"
# Files SQLite keeps next to the database while it is in use.
SQLITE_SIDECAR_SUFFIXES = ("", "-journal", "-wal", "-shm")


def copy_database(target_path):
    """Write a consistent copy of the database to target_path.

    Copying the database file while a request writes to it can produce a corrupt copy
    (https://www.sqlite.org/howtocorrupt.html, section 1.2). SQLite's online backup API copies
    the last committed state instead, without stopping the application. It reads through its own
    connection: Django's connection may have a transaction open, and a backup from a connection
    with an uncommitted write waits forever.
    """
    name = str(connection.settings_dict["NAME"])
    source = sqlite3.connect(name, uri=name.startswith("file:"))
    target = sqlite3.connect(target_path)
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()


def create_instance_backup():
    """A ZIP archive of the complete instance data directory, as a temporary file at its start. The caller closes it."""
    data_dir = os.path.realpath(settings.DATA_DIR)
    # The live database file is replaced by the consistent copy below. A db.sqlite3 in the data
    # directory that is not the configured database (e.g. left over after setting DATABASE_PATH)
    # is left out too, so it can never be restored in place of the real one.
    database_path = os.path.realpath(connection.settings_dict["NAME"])
    default_path = os.path.join(data_dir, BACKUP_DATABASE_NAME)
    skipped_paths = {path + suffix for path in (database_path, default_path) for suffix in SQLITE_SIDECAR_SUFFIXES}
    archive_file = tempfile.TemporaryFile()  # noqa: SIM115 - the caller streams and closes the file
    with tempfile.TemporaryDirectory() as temp_dir, zipfile.ZipFile(archive_file, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        database_copy = os.path.join(temp_dir, BACKUP_DATABASE_NAME)
        copy_database(database_copy)
        archive.write(database_copy, BACKUP_DATABASE_NAME)
        # The cache holds throttle counters, which must not be restored from a backup.
        # Of the external modules only the list belongs into a backup: it has names and versions, but no code.
        modules_path = str(os.path.realpath(settings.EXTERNAL_MODULES_DIR))
        left_out = {os.path.join(data_dir, "cache"), modules_path}
        modules_state = os.path.join(modules_path, STATE_FILE)
        if os.path.isfile(modules_state):
            archive.write(modules_state, os.path.relpath(modules_state, data_dir))
        for root, directories, filenames in os.walk(data_dir, followlinks=False):
            directories[:] = [
                name for name in directories
                if not os.path.islink(os.path.join(root, name)) and os.path.join(root, name) not in left_out
            ]
            for filename in filenames:
                source_path = os.path.join(root, filename)
                if os.path.islink(source_path) or source_path in skipped_paths:
                    continue
                archive.write(source_path, os.path.relpath(source_path, data_dir))

    archive_file.seek(0)
    return archive_file
