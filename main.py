from __future__ import annotations

import argparse

from dossierdesk.app import run


def main() -> None:
    parser = argparse.ArgumentParser(description="Kristiee's Dossier Desk offline deadline register")
    parser.add_argument("--minimized", action="store_true", help="start in the Windows notification area")
    parser.add_argument("--database", help="use a specific SQLite database path")
    args = parser.parse_args()
    run(minimized=args.minimized, database_path=args.database)


if __name__ == "__main__":
    main()
