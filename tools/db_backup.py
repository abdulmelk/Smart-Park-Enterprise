#!/usr/bin/env python3
"""SmartPark database backup/restore utility (stdlib + PostgreSQL client tools).

Run from the project root with the project's virtualenv active:
  python tools/db_backup.py backup
  python tools/db_backup.py restore --backup backups/<file> --target /safe/path/test.sqlite3
  python tools/db_backup.py restore --backup backups/<file>.dump --target-db smartpark_restore_test --confirm-target smartpark_restore_test

PostgreSQL restore is intentionally non-destructive: it does not drop objects or
create the target database. Restore into a newly-created, empty database.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKUP_DIR = Path(os.environ.get("SMARTPARK_BACKUP_DIR", PROJECT_ROOT / "backups")).resolve()
RETENTION_DAYS = int(os.environ.get("SMARTPARK_BACKUP_RETENTION_DAYS", "30"))
NAME_RE = re.compile(r"^smartpark_(sqlite|postgresql)_\d{8}T\d{6}Z\.(sqlite3|dump)$")


def _utc_stamp() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _secure_file(path: Path) -> None:
    if os.name == "posix":
        os.chmod(path, 0o600)


def _sqlite_integrity(path: Path) -> None:
    uri = f"file:{path.as_posix()}?mode=ro"
    with sqlite3.connect(uri, uri=True) as db:
        rows = db.execute("PRAGMA integrity_check").fetchall()
    if rows != [("ok",)]:
        raise RuntimeError(f"SQLite integrity_check failed: {rows[:5]}")


def backup_sqlite(source: Path, destination: Path) -> None:
    """Create a consistent online SQLite snapshot using sqlite3.Connection.backup()."""
    if not source.is_file():
        raise FileNotFoundError(f"SQLite database not found: {source}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{destination.name}.", suffix=".tmp", dir=destination.parent)
    os.close(fd)
    temp_path = Path(temp_name)
    try:
        src_uri = f"file:{source.resolve().as_posix()}?mode=ro"
        with sqlite3.connect(src_uri, uri=True, timeout=30) as src, sqlite3.connect(temp_path) as dst:
            src.backup(dst, pages=256, sleep=0.1)
        _sqlite_integrity(temp_path)
        _secure_file(temp_path)
        os.replace(temp_path, destination)
    finally:
        temp_path.unlink(missing_ok=True)


def restore_sqlite(backup: Path, target: Path, overwrite: bool = False) -> None:
    """Restore to an explicit path; never overwrite an existing DB without opt-in."""
    _sqlite_integrity(backup)
    target = target.resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and not overwrite:
        raise FileExistsError(f"Target exists; pass --overwrite only after verifying it is not production: {target}")
    fd, temp_name = tempfile.mkstemp(prefix=f".{target.name}.restore.", suffix=".tmp", dir=target.parent)
    os.close(fd)
    temp_path = Path(temp_name)
    try:
        with sqlite3.connect(f"file:{backup.resolve().as_posix()}?mode=ro", uri=True) as src, sqlite3.connect(temp_path) as dst:
            src.backup(dst, pages=256, sleep=0.1)
        _sqlite_integrity(temp_path)
        _secure_file(temp_path)
        os.replace(temp_path, target)
    finally:
        temp_path.unlink(missing_ok=True)


def _write_manifest(backup: Path, engine: str, database_name: str) -> Path:
    manifest = backup.with_suffix(backup.suffix + ".sha256.json")
    payload = {
        "file": backup.name,
        "engine": engine,
        "database": database_name,
        "created_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "size_bytes": backup.stat().st_size,
        "sha256": _sha256(backup),
    }
    temp = manifest.with_suffix(manifest.suffix + ".tmp")
    temp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    _secure_file(temp)
    os.replace(temp, manifest)
    return manifest


def _verify_manifest(backup: Path) -> None:
    manifest = backup.with_suffix(backup.suffix + ".sha256.json")
    if not manifest.is_file():
        raise RuntimeError(f"Checksum manifest missing: {manifest}")
    data = json.loads(manifest.read_text(encoding="utf-8"))
    if data.get("file") != backup.name or data.get("sha256") != _sha256(backup):
        raise RuntimeError("Backup checksum verification failed")


def _run_pg_dump(config: dict, destination: Path) -> None:
    env = os.environ.copy()
    options = config.get("OPTIONS") or {}
    # Keep credentials out of argv and logs. libpq reads PGPASSWORD from process env.
    password = config.get("PASSWORD")
    if password:
        env["PGPASSWORD"] = str(password)
    host = config.get("HOST") or ""
    port = str(config.get("PORT") or "")
    args = ["pg_dump", "--format=custom", "--no-owner", "--no-privileges", "--file", str(destination)]
    if host:
        args += ["--host", str(host)]
    if port:
        args += ["--port", port]
    if config.get("USER"):
        args += ["--username", str(config["USER"])]
    args.append(str(config["NAME"]))
    subprocess.run(args, check=True, env=env, stdin=subprocess.DEVNULL)
    # Validate the custom archive structure before publishing it.
    subprocess.run(["pg_restore", "--list", str(destination)], check=True, env=env, stdout=subprocess.DEVNULL)


def prune_old_backups(directory: Path, retention_days: int = RETENTION_DAYS) -> list[str]:
    """Delete only recognized SmartPark backup files older than retention; keep manifests paired."""
    cutoff = dt.datetime.now(dt.timezone.utc).timestamp() - retention_days * 86400
    deleted = []
    if not directory.exists():
        return deleted
    for item in directory.iterdir():
        if item.is_symlink() or not item.is_file() or not NAME_RE.match(item.name):
            continue
        if item.stat().st_mtime < cutoff:
            item.unlink()
            item.with_suffix(item.suffix + ".sha256.json").unlink(missing_ok=True)
            deleted.append(item.name)
    return deleted


def _django_database_config() -> dict:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django  # Imported only when invoking the CLI in the project environment.
    django.setup()
    from django.db import connections
    connection = connections["default"]
    return connection.settings_dict.copy()


def do_backup() -> Path:
    config = _django_database_config()
    engine = config["ENGINE"].rsplit(".", 1)[-1]
    stamp = _utc_stamp()
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    if os.name == "posix":
        os.chmod(BACKUP_DIR, 0o700)
    if engine == "sqlite3":
        target = BACKUP_DIR / f"smartpark_sqlite_{stamp}.sqlite3"
        backup_sqlite(Path(config["NAME"]), target)
        engine_label = "sqlite"
    elif engine == "postgresql":
        target = BACKUP_DIR / f"smartpark_postgresql_{stamp}.dump"
        fd, tmp = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=BACKUP_DIR)
        os.close(fd)
        temp_path = Path(tmp)
        try:
            _run_pg_dump(config, temp_path)
            _secure_file(temp_path)
            os.replace(temp_path, target)
        finally:
            temp_path.unlink(missing_ok=True)
        engine_label = "postgresql"
    else:
        raise RuntimeError(f"Unsupported database engine: {config['ENGINE']}")
    _write_manifest(target, engine_label, str(config["NAME"]))
    prune_old_backups(BACKUP_DIR)
    return target


def do_restore(args) -> None:
    backup = args.backup.resolve()
    if not backup.is_file() or not NAME_RE.match(backup.name):
        raise ValueError("Select a recognized SmartPark backup file")
    _verify_manifest(backup)
    if backup.suffix == ".sqlite3":
        if not args.target:
            raise ValueError("SQLite restore requires --target with an explicit isolated database path")
        restore_sqlite(backup, args.target, overwrite=args.overwrite)
        print(f"SQLite restore verified at: {args.target.resolve()}")
        return
    if not args.target_db or args.confirm_target != args.target_db:
        raise ValueError("PostgreSQL restore requires --target-db and an identical --confirm-target value")
    # Require an empty DB; intentionally no --clean/--if-exists flags.
    env = os.environ.copy()
    config = _django_database_config()
    password = config.get("PASSWORD")
    if password:
        env["PGPASSWORD"] = str(password)
    pg = ["pg_restore", "--exit-on-error", "--single-transaction", "--no-owner", "--no-privileges"]
    if config.get("HOST"):
        pg += ["--host", str(config["HOST"])]
    if config.get("PORT"):
        pg += ["--port", str(config["PORT"])]
    if config.get("USER"):
        pg += ["--username", str(config["USER"])]
    pg += ["--dbname", args.target_db, str(backup)]
    subprocess.run(pg, check=True, env=env, stdin=subprocess.DEVNULL)
    print(f"PostgreSQL archive restored into explicitly confirmed database: {args.target_db}")


def main() -> int:
    parser = argparse.ArgumentParser(description="SmartPark database backup and safe restore")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("backup", help="Back up the configured Django database")
    restore = sub.add_parser("restore", help="Restore a backup to an explicit target")
    restore.add_argument("--backup", required=True, type=Path)
    restore.add_argument("--target", type=Path, help="SQLite destination path")
    restore.add_argument("--overwrite", action="store_true", help="Allow replacing an existing SQLite target")
    restore.add_argument("--target-db", help="Existing empty PostgreSQL database name")
    restore.add_argument("--confirm-target", help="Must exactly match --target-db")
    args = parser.parse_args()
    try:
        if args.command == "backup":
            path = do_backup()
            print(f"Backup created and verified: {path}")
        else:
            do_restore(args)
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
