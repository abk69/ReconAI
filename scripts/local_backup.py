"""Backup and restore the local Postgres database and STORAGE_ROOT files.

The database dump runs inside the Compose database container, so the password
is not passed on the command line. Restore refuses to target the database
named by the current DATABASE_URL. Run a restore only against a separate
database, and never against the demo database you are using.

``docker compose down -v`` deletes the Compose database volume. It is not
cleanup.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

MANIFEST = "manifest.json"
DUMP_NAME = "database.dump"
FILES_DIR = "files"


class BackupError(RuntimeError):
    pass


def database_name(database_url: str) -> str:
    path = urlparse(database_url).path.lstrip("/")
    name = path.split("?", 1)[0]
    if not name:
        raise BackupError("DATABASE_URL does not name a database.")
    return name


def assert_restore_target_is_separate(*, live_database_url: str, target_database: str) -> None:
    live = database_name(live_database_url)
    if target_database == live:
        raise BackupError(
            f"Refusing to restore into {live}, which DATABASE_URL already uses. "
            "Create a separate database and pass it with --target-database."
        )


def file_checksums(root: Path) -> dict[str, str]:
    checksums: dict[str, str] = {}
    if not root.exists():
        return checksums
    for path in sorted(item for item in root.rglob("*") if item.is_file()):
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        checksums[path.relative_to(root).as_posix()] = digest
    return checksums


def copy_tree(source: Path, destination: Path) -> int:
    if destination.exists():
        shutil.rmtree(destination)
    if not source.exists():
        destination.mkdir(parents=True, exist_ok=True)
        return 0
    shutil.copytree(source, destination)
    return sum(1 for item in destination.rglob("*") if item.is_file())


def write_manifest(
    destination: Path,
    *,
    database: str,
    storage_root: Path,
    file_count: int,
) -> None:
    files_root = destination / FILES_DIR
    payload = {
        "created_at": datetime.now(UTC).isoformat(),
        "database": database,
        "storage_root": str(storage_root),
        "file_count": file_count,
        "checksums": file_checksums(files_root),
    }
    (destination / MANIFEST).write_text(json.dumps(payload, indent=2), encoding="utf-8")


def verify_files(backup_dir: Path, restored_root: Path) -> None:
    manifest = json.loads((backup_dir / MANIFEST).read_text(encoding="utf-8"))
    actual = file_checksums(restored_root)
    if actual != manifest["checksums"]:
        raise BackupError("Restored files do not match the backup checksums.")
    if len(actual) != manifest["file_count"]:
        raise BackupError("Restored file count does not match the backup manifest.")


def pg_dump_command() -> list[str]:
    return [
        "docker",
        "compose",
        "exec",
        "-T",
        "db",
        "sh",
        "-c",
        'pg_dump --format=custom --no-password -U "$POSTGRES_USER" -d "$POSTGRES_DB"',
    ]


def pg_restore_command(target_database: str) -> list[str]:
    if not target_database.replace("_", "").isalnum():
        raise BackupError(
            "The target database name must contain only letters, numbers, and underscores."
        )
    script = (
        'psql --no-password -U "$POSTGRES_USER" -d postgres '
        f'-c "CREATE DATABASE {target_database}" '
        f'&& pg_restore --no-password --no-owner -U "$POSTGRES_USER" -d {target_database}'
    )
    return ["docker", "compose", "exec", "-T", "db", "sh", "-c", script]


def verification_sql() -> list[str]:
    return [
        "SELECT COUNT(*) AS invoices FROM invoices;",
        "SELECT COUNT(*) AS documents FROM documents;",
        "SELECT entry_origin, COUNT(*) FROM invoices GROUP BY entry_origin ORDER BY entry_origin;",
    ]


def backup(*, destination: Path, storage_root: Path, database_url: str) -> None:
    destination.mkdir(parents=True, exist_ok=False)
    dump_path = destination / DUMP_NAME
    with dump_path.open("wb") as dump:
        completed = subprocess.run(pg_dump_command(), stdout=dump, check=False)
    if completed.returncode != 0 or dump_path.stat().st_size == 0:
        raise BackupError("Database backup failed. No password was printed.")
    count = copy_tree(storage_root, destination / FILES_DIR)
    write_manifest(
        destination,
        database=database_name(database_url),
        storage_root=storage_root,
        file_count=count,
    )


def restore_files(backup_dir: Path, storage_root: Path) -> None:
    source = backup_dir / FILES_DIR
    if not source.is_dir():
        raise BackupError("The backup has no files directory.")
    copy_tree(source, storage_root)
    verify_files(backup_dir, storage_root)


def restore_database(*, backup_dir: Path, live_database_url: str, target_database: str) -> None:
    assert_restore_target_is_separate(
        live_database_url=live_database_url,
        target_database=target_database,
    )
    dump_path = backup_dir / DUMP_NAME
    if not dump_path.is_file():
        raise BackupError("The backup has no database dump.")
    completed = subprocess.run(
        pg_restore_command(target_database),
        stdin=dump_path.open("rb"),
        check=False,
    )
    if completed.returncode != 0:
        raise BackupError(
            f"Database restore into {target_database} failed. The live database was not changed."
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Backup or restore local ReconAI data.")
    parser.add_argument("action", choices=("backup", "restore-files", "restore-database"))
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument(
        "--storage-root",
        type=Path,
        default=Path(os.environ.get("STORAGE_ROOT", "storage/documents")),
    )
    parser.add_argument("--target-database", default="")
    args = parser.parse_args(argv)
    database_url = os.environ.get("DATABASE_URL", "")
    try:
        if args.action == "backup":
            if not database_url:
                raise BackupError(
                    "DATABASE_URL is required so the manifest can name the source database."
                )
            backup(
                destination=args.destination,
                storage_root=args.storage_root,
                database_url=database_url,
            )
        elif args.action == "restore-files":
            restore_files(args.destination, args.storage_root)
        else:
            if not database_url or not args.target_database:
                raise BackupError("DATABASE_URL and --target-database are both required.")
            restore_database(
                backup_dir=args.destination,
                live_database_url=database_url,
                target_database=args.target_database,
            )
    except BackupError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
