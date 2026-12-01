"""Online SQLite backup with verification and retention of this app's own daily copies."""
import argparse
import os
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("source", type=Path)
parser.add_argument("directory", type=Path)
args = parser.parse_args()
os.umask(0o077)
args.directory.mkdir(mode=0o700,parents=True,exist_ok=True)
today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
with tempfile.NamedTemporaryFile(dir=args.directory, prefix=".gamehub-", delete=False) as handle:
    temporary = Path(handle.name)
try:
    with sqlite3.connect(args.source.resolve().as_uri()+"?mode=ro", uri=True) as source, sqlite3.connect(temporary) as target:
        source.backup(target)
        assert target.execute("pragma integrity_check").fetchall() == [("ok",)]
        assert target.execute("select count(*) from django_migrations").fetchone()[0] > 0
    temporary.replace(args.directory / f"game-hub-{today}.sqlite3")
finally:
    temporary.unlink(missing_ok=True)
for old in sorted(args.directory.glob("game-hub-????-??-??.sqlite3"),reverse=True)[30:]:
    old.unlink()
