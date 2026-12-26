"""Provision an explicitly approved local voice session allowance, never reset an existing one."""
from argparse import ArgumentParser
from contextlib import closing
from pathlib import Path
import sqlite3


def provision(path: Path, sessions: int) -> None:
    if not path.is_absolute() or path.resolve().is_relative_to(Path(__file__).resolve().parents[2]):
        raise ValueError("Choose an absolute path outside the project.")
    if not 1 <= sessions <= 10 or path.suffix != ".sqlite3":
        raise ValueError("Use a new .sqlite3 file and a limit from 1 to 10 sessions.")
    # Exclusive creation prevents a second invocation from restoring used reservations.
    path.touch(mode=0o600, exist_ok=False)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE voice_allowance (used INTEGER NOT NULL, ceiling INTEGER NOT NULL)")
        db.execute("INSERT INTO voice_allowance VALUES (0, ?)", (sessions,))


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--sessions", type=int, required=True)
    args = parser.parse_args()
    provision(args.path, args.sessions)
    print("Local allowance created. The voice feature remains controlled by server settings.")
