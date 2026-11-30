"""File backup round-trip. This does not restore a database."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from scripts.local_backup import (
    MANIFEST,
    BackupError,
    assert_restore_target_is_separate,
    copy_tree,
    file_checksums,
    pg_dump_command,
    restore_files,
    verification_sql,
    verify_files,
    write_manifest,
)


def test_file_backup_round_trip(tmp_path: Path) -> None:
    source = tmp_path / "storage"
    nested = source / "incoming"
    nested.mkdir(parents=True)
    (nested / "invoice.pdf").write_bytes(b"invoice-bytes")
    backup = tmp_path / "backup"
    backup.mkdir()
    count = copy_tree(source, backup / "files")
    write_manifest(backup, database="reconai", storage_root=source, file_count=count)
    restored = tmp_path / "restored"
    restore_files(backup, restored)
    checksums = json.loads((backup / MANIFEST).read_text(encoding="utf-8"))["checksums"]
    assert file_checksums(restored) == checksums
    (restored / "incoming" / "invoice.pdf").write_bytes(b"changed")
    with pytest.raises(BackupError):
        verify_files(backup, restored)


def test_restore_refuses_the_live_database() -> None:
    with pytest.raises(BackupError):
        assert_restore_target_is_separate(
            live_database_url="postgresql+psycopg://reconai:secret@localhost:5432/reconai",
            target_database="reconai",
        )
    assert_restore_target_is_separate(
        live_database_url="postgresql+psycopg://reconai:secret@localhost:5432/reconai",
        target_database="reconai_restore_check",
    )


def test_commands_do_not_embed_secrets() -> None:
    rendered = " ".join(pg_dump_command())
    assert "secret" not in rendered
    assert "POSTGRES_PASSWORD" not in rendered
    sql = " ".join(verification_sql())
    assert "password" not in sql.casefold()
