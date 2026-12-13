from contextlib import closing
from io import BytesIO
import os
import shutil
import sqlite3
import tempfile
import zipfile
from pathlib import Path
from typing import Mapping


_DATABASE_NAMES = ("nova.sqlite3", "nova.db")
_REQUIRED_TABLES = {
    "nova.sqlite3": {
        "holdings",
        "watchlist",
        "app_settings",
        "app_metadata",
        "backtest_runs",
    },
    "nova.db": {
        "radar_items",
        "radar_migrations",
        "transactions",
        "dividends",
    },
}


def _database_paths() -> dict[str, Path]:
    from db.storage import _database_path as radar_database_path
    from modules.storage import _database_path as portfolio_database_path

    return {
        "nova.sqlite3": portfolio_database_path(),
        "nova.db": radar_database_path(),
    }


def _resolve_paths(paths: Mapping[str, Path] | None) -> dict[str, Path]:
    resolved = dict(paths) if paths is not None else _database_paths()
    if set(resolved) != set(_DATABASE_NAMES):
        raise ValueError("A backup must include both NOVA database files.")
    resolved = {name: Path(resolved[name]) for name in _DATABASE_NAMES}
    if len(set(resolved.values())) != len(_DATABASE_NAMES):
        raise ValueError("The NOVA database files must use different paths.")
    return resolved


def create_database_backup(paths: Mapping[str, Path] | None = None) -> bytes:
    database_paths = _resolve_paths(paths)
    with tempfile.TemporaryDirectory(prefix="nova-backup-") as directory:
        temporary_directory = Path(directory)
        archive_path = temporary_directory / "nova-backup.zip"
        with zipfile.ZipFile(
            archive_path, mode="w", compression=zipfile.ZIP_DEFLATED
        ) as archive:
            for name, source_path in database_paths.items():
                if not source_path.is_file():
                    raise FileNotFoundError(f"Database file is missing: {source_path}")
                snapshot_path = temporary_directory / f"snapshot-{name}"
                with closing(sqlite3.connect(source_path)) as source:
                    with closing(sqlite3.connect(snapshot_path)) as snapshot:
                        source.backup(snapshot)
                archive.write(snapshot_path, arcname=name)
        return archive_path.read_bytes()


def _validate_database(path: Path, name: str) -> None:
    with closing(sqlite3.connect(path)) as connection:
        integrity = connection.execute("PRAGMA integrity_check").fetchone()
        if not integrity or integrity[0] != "ok":
            raise ValueError(f"Backup database {name} failed its integrity check.")
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        missing_tables = _REQUIRED_TABLES[name] - tables
        if missing_tables:
            raise ValueError(
                f"Backup database {name} is missing required tables: "
                f"{', '.join(sorted(missing_tables))}."
            )


def restore_database_backup(
    payload: bytes, paths: Mapping[str, Path] | None = None
) -> None:
    database_paths = _resolve_paths(paths)
    with tempfile.TemporaryDirectory(prefix="nova-restore-") as directory:
        temporary_directory = Path(directory)
        try:
            with zipfile.ZipFile(BytesIO(payload)) as archive:
                if set(archive.namelist()) != set(_DATABASE_NAMES):
                    raise ValueError(
                        "Backup must contain exactly both NOVA database files."
                    )
                staged: dict[str, Path] = {}
                for name in _DATABASE_NAMES:
                    staged_path = temporary_directory / name
                    staged_path.write_bytes(archive.read(name))
                    _validate_database(staged_path, name)
                    staged[name] = staged_path
        except zipfile.BadZipFile as error:
            raise ValueError("The uploaded file is not a valid NOVA backup.") from error

        replacement_paths: dict[str, Path] = {}
        previous_paths: dict[str, Path | None] = {}
        replaced: list[str] = []
        try:
            for name, target in database_paths.items():
                target.parent.mkdir(parents=True, exist_ok=True)
                replacement = target.with_name(f".{target.name}.restore")
                shutil.copyfile(staged[name], replacement)
                replacement_paths[name] = replacement
                previous = None
                if target.exists():
                    previous = target.with_name(f".{target.name}.previous")
                    shutil.copyfile(target, previous)
                previous_paths[name] = previous

            for name, target in database_paths.items():
                os.replace(replacement_paths[name], target)
                replaced.append(name)
        except OSError:
            for name in reversed(replaced):
                target = database_paths[name]
                previous = previous_paths[name]
                if previous is None:
                    target.unlink(missing_ok=True)
                else:
                    os.replace(previous, target)
            raise
        finally:
            for replacement in replacement_paths.values():
                replacement.unlink(missing_ok=True)
            for previous in previous_paths.values():
                if previous is not None:
                    previous.unlink(missing_ok=True)

        for target in database_paths.values():
            Path(f"{target}-wal").unlink(missing_ok=True)
            Path(f"{target}-shm").unlink(missing_ok=True)
