from __future__ import annotations

import os
import sqlite3
import sys
import threading
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterable, Iterator


DEFAULT_SETTINGS = {
    "default_alert_time": "09:00",
    "default_reminder_days": "7,3",
    "sound_enabled": "1",
    "speech_enabled": "1",
    "minimize_to_tray": "1",
    "start_with_windows": "0",
}


@dataclass(slots=True)
class Dossier:
    dossier_no: str
    issuer: str
    summary: str
    expiry_date: str
    examiner: str = ""
    alert_time: str = "09:00"
    reminder_days: str = "7,3"
    status: str = "Open"
    id: int | None = None
    created_at: str | None = None
    updated_at: str | None = None


def app_data_dir() -> Path:
    override = os.environ.get("DOSSIER_DESK_HOME")
    if override:
        root = Path(override).expanduser()
    elif os.name == "nt":
        # Keep the original Windows location so upgrades preserve existing data.
        root = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "DossierDesk"
    elif sys.platform == "darwin":
        root = Path.home() / "Library" / "Application Support" / "KristieesDossierDesk"
    else:
        root = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "KristieesDossierDesk"
    root.mkdir(parents=True, exist_ok=True)
    return root


def parse_reminder_days(value: str | Iterable[int]) -> list[int]:
    parts = value.split(",") if isinstance(value, str) else value
    result: set[int] = set()
    for part in parts:
        text = str(part).strip()
        if not text:
            continue
        day = int(text)
        if not 0 <= day <= 365:
            raise ValueError("Reminder days must be between 0 and 365.")
        result.add(day)
    if not result:
        raise ValueError("At least one reminder day is required.")
    return sorted(result, reverse=True)


def normalize_reminder_days(value: str | Iterable[int]) -> str:
    return ",".join(str(day) for day in parse_reminder_days(value))


def validate_time(value: str) -> str:
    try:
        parsed = datetime.strptime(value.strip(), "%H:%M")
    except ValueError as exc:
        raise ValueError("Alert time must use 24-hour HH:MM format.") from exc
    return parsed.strftime("%H:%M")


def validate_iso_date(value: str) -> str:
    try:
        return date.fromisoformat(value.strip()).isoformat()
    except ValueError as exc:
        raise ValueError("Expiry date must use YYYY-MM-DD format.") from exc


class Database:
    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path else app_data_dir() / "dossiers.db"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._initialize()

    def _connection(self) -> sqlite3.Connection:
        connection = getattr(self._local, "connection", None)
        if connection is None:
            connection = sqlite3.connect(self.path, timeout=10)
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA journal_mode=WAL")
            self._local.connection = connection
        return connection

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        connection = self._connection()
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise

    def _initialize(self) -> None:
        with self.transaction() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS dossiers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    dossier_no TEXT NOT NULL COLLATE NOCASE UNIQUE,
                    issuer TEXT NOT NULL DEFAULT '',
                    summary TEXT NOT NULL DEFAULT '',
                    expiry_date TEXT NOT NULL,
                    examiner TEXT NOT NULL DEFAULT '',
                    alert_time TEXT NOT NULL DEFAULT '09:00',
                    reminder_days TEXT NOT NULL DEFAULT '7,3',
                    status TEXT NOT NULL DEFAULT 'Open' CHECK (status IN ('Open', 'Completed')),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS reminder_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    dossier_id INTEGER NOT NULL REFERENCES dossiers(id) ON DELETE CASCADE,
                    reminder_key TEXT NOT NULL,
                    scheduled_for TEXT NOT NULL,
                    delivered_at TEXT,
                    acknowledged_at TEXT,
                    snoozed_until TEXT,
                    UNIQUE(dossier_id, reminder_key, scheduled_for)
                );

                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )
            connection.executemany(
                "INSERT OR IGNORE INTO settings(key, value) VALUES(?, ?)",
                DEFAULT_SETTINGS.items(),
            )

    @staticmethod
    def _validate(dossier: Dossier) -> Dossier:
        dossier.dossier_no = dossier.dossier_no.strip()
        if not dossier.dossier_no:
            raise ValueError("Dossier number is required.")
        dossier.issuer = dossier.issuer.strip()
        dossier.summary = dossier.summary.strip()
        dossier.examiner = dossier.examiner.strip()
        dossier.expiry_date = validate_iso_date(dossier.expiry_date)
        dossier.alert_time = validate_time(dossier.alert_time)
        dossier.reminder_days = normalize_reminder_days(dossier.reminder_days)
        if dossier.status not in {"Open", "Completed"}:
            raise ValueError("Status must be Open or Completed.")
        return dossier

    def add_dossier(self, dossier: Dossier) -> int:
        dossier = self._validate(dossier)
        now = datetime.now().isoformat(timespec="seconds")
        with self.transaction() as connection:
            cursor = connection.execute(
                """
                INSERT INTO dossiers(
                    dossier_no, issuer, summary, expiry_date, examiner,
                    alert_time, reminder_days, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    dossier.dossier_no,
                    dossier.issuer,
                    dossier.summary,
                    dossier.expiry_date,
                    dossier.examiner,
                    dossier.alert_time,
                    dossier.reminder_days,
                    dossier.status,
                    now,
                    now,
                ),
            )
            return int(cursor.lastrowid)

    def update_dossier(self, dossier: Dossier) -> None:
        if dossier.id is None:
            raise ValueError("Cannot update a dossier without an id.")
        dossier = self._validate(dossier)
        with self.transaction() as connection:
            connection.execute(
                """
                UPDATE dossiers
                SET dossier_no=?, issuer=?, summary=?, expiry_date=?, examiner=?,
                    alert_time=?, reminder_days=?, status=?, updated_at=?
                WHERE id=?
                """,
                (
                    dossier.dossier_no,
                    dossier.issuer,
                    dossier.summary,
                    dossier.expiry_date,
                    dossier.examiner,
                    dossier.alert_time,
                    dossier.reminder_days,
                    dossier.status,
                    datetime.now().isoformat(timespec="seconds"),
                    dossier.id,
                ),
            )
            connection.execute(
                "DELETE FROM reminder_events WHERE dossier_id=? AND acknowledged_at IS NULL",
                (dossier.id,),
            )

    def get_dossier(self, dossier_id: int) -> Dossier | None:
        row = self._connection().execute(
            "SELECT * FROM dossiers WHERE id=?", (dossier_id,)
        ).fetchone()
        return Dossier(**dict(row)) if row else None

    def find_by_number(self, dossier_no: str) -> Dossier | None:
        row = self._connection().execute(
            "SELECT * FROM dossiers WHERE dossier_no=? COLLATE NOCASE",
            (dossier_no.strip(),),
        ).fetchone()
        return Dossier(**dict(row)) if row else None

    def delete_dossier(self, dossier_id: int) -> None:
        with self.transaction() as connection:
            connection.execute("DELETE FROM dossiers WHERE id=?", (dossier_id,))

    def list_dossiers(self, search: str = "", filter_name: str = "All") -> list[dict[str, Any]]:
        rows = self._connection().execute(
            """
            SELECT * FROM dossiers
            WHERE (? = '' OR dossier_no LIKE ? OR issuer LIKE ? OR summary LIKE ? OR examiner LIKE ?)
            ORDER BY CASE status WHEN 'Open' THEN 0 ELSE 1 END, expiry_date ASC, id ASC
            """,
            (search, *(f"%{search}%",) * 4),
        ).fetchall()
        today = date.today()
        result: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            expiry = date.fromisoformat(item["expiry_date"])
            remaining = (expiry - today).days
            item["days_remaining"] = remaining
            item["display_status"] = self.display_status(item["status"], remaining)
            if self._matches_filter(item, filter_name):
                result.append(item)
        return result

    @staticmethod
    def display_status(status: str, days_remaining: int) -> str:
        if status == "Completed":
            return "Completed"
        if days_remaining < 0:
            return "Overdue"
        if days_remaining == 0:
            return "Due today"
        if days_remaining <= 3:
            return "Urgent"
        if days_remaining <= 7:
            return "Due soon"
        return "Open"

    @staticmethod
    def _matches_filter(item: dict[str, Any], filter_name: str) -> bool:
        if filter_name == "All":
            return True
        if filter_name == "Open":
            return item["status"] == "Open"
        if filter_name == "Completed":
            return item["status"] == "Completed"
        if filter_name == "Overdue":
            return item["display_status"] == "Overdue"
        if filter_name == "Next 7 days":
            return item["status"] == "Open" and 0 <= item["days_remaining"] <= 7
        if filter_name.startswith("Next ") and filter_name.endswith(" days"):
            try:
                days = int(filter_name[5:-5])
                return item["status"] == "Open" and 0 <= item["days_remaining"] <= days
            except ValueError:
                return True
        return True

    def counts(self) -> dict[str, int]:
        items = self.list_dossiers()
        return {
            "all": len(items),
            "open": sum(i["status"] == "Open" for i in items),
            "due_7": sum(i["status"] == "Open" and 0 <= i["days_remaining"] <= 7 for i in items),
            "overdue": sum(i["display_status"] == "Overdue" for i in items),
        }

    def import_dossiers(self, rows: Iterable[Dossier], update_existing: bool = False) -> dict[str, int]:
        report = {"added": 0, "updated": 0, "skipped": 0, "errors": 0}
        for dossier in rows:
            try:
                existing = self.find_by_number(dossier.dossier_no)
                if existing and update_existing:
                    dossier.id = existing.id
                    dossier.created_at = existing.created_at
                    self.update_dossier(dossier)
                    report["updated"] += 1
                elif existing:
                    report["skipped"] += 1
                else:
                    self.add_dossier(dossier)
                    report["added"] += 1
            except (ValueError, sqlite3.DatabaseError):
                report["errors"] += 1
        return report

    def mark_complete(self, dossier_id: int, completed: bool = True) -> None:
        with self.transaction() as connection:
            connection.execute(
                "UPDATE dossiers SET status=?, updated_at=? WHERE id=?",
                (
                    "Completed" if completed else "Open",
                    datetime.now().isoformat(timespec="seconds"),
                    dossier_id,
                ),
            )

    def due_reminders(self, now: datetime | None = None) -> list[dict[str, Any]]:
        now = now or datetime.now()
        dossiers = self._connection().execute(
            "SELECT * FROM dossiers WHERE status='Open'"
        ).fetchall()
        due: list[dict[str, Any]] = []
        for row in dossiers:
            item = dict(row)
            expiry = date.fromisoformat(item["expiry_date"])
            # Expired dossiers stay visible as overdue, but old pre-expiry alerts
            # should not suddenly beep when the application is opened later.
            if now.date() > expiry:
                continue
            alert_time = datetime.strptime(item["alert_time"], "%H:%M").time()
            for lead_days in parse_reminder_days(item["reminder_days"]):
                scheduled = datetime.combine(expiry - timedelta(days=lead_days), alert_time)
                if scheduled > now:
                    continue
                reminder_key = f"lead:{lead_days}"
                event = self._connection().execute(
                    """
                    SELECT * FROM reminder_events
                    WHERE dossier_id=? AND reminder_key=? AND scheduled_for=?
                    """,
                    (item["id"], reminder_key, scheduled.isoformat(timespec="minutes")),
                ).fetchone()
                if event and event["acknowledged_at"]:
                    continue
                if event and event["snoozed_until"]:
                    if datetime.fromisoformat(event["snoozed_until"]) > now:
                        continue
                if event and event["delivered_at"] and not event["snoozed_until"]:
                    # Re-present an unacknowledged alert after 15 minutes. This
                    # also recovers safely if the app or PC closes during a popup.
                    delivered_at = datetime.fromisoformat(event["delivered_at"])
                    if delivered_at + timedelta(minutes=15) > now:
                        continue
                item_with_event = dict(item)
                item_with_event.update(
                    {
                        "lead_days": lead_days,
                        "scheduled_for": scheduled.isoformat(timespec="minutes"),
                        "event_id": event["id"] if event else None,
                    }
                )
                due.append(item_with_event)
        return due

    def record_delivery(self, reminder: dict[str, Any], when: datetime | None = None) -> int:
        when = when or datetime.now()
        with self.transaction() as connection:
            connection.execute(
                """
                INSERT INTO reminder_events(
                    dossier_id, reminder_key, scheduled_for, delivered_at
                ) VALUES (?, ?, ?, ?)
                ON CONFLICT(dossier_id, reminder_key, scheduled_for)
                DO UPDATE SET delivered_at=excluded.delivered_at, snoozed_until=NULL
                """,
                (
                    reminder["id"],
                    f"lead:{reminder['lead_days']}",
                    reminder["scheduled_for"],
                    when.isoformat(timespec="seconds"),
                ),
            )
            row = connection.execute(
                """
                SELECT id FROM reminder_events
                WHERE dossier_id=? AND reminder_key=? AND scheduled_for=?
                """,
                (
                    reminder["id"],
                    f"lead:{reminder['lead_days']}",
                    reminder["scheduled_for"],
                ),
            ).fetchone()
            return int(row["id"])

    def acknowledge_reminder(self, event_id: int) -> None:
        with self.transaction() as connection:
            connection.execute(
                "UPDATE reminder_events SET acknowledged_at=?, snoozed_until=NULL WHERE id=?",
                (datetime.now().isoformat(timespec="seconds"), event_id),
            )

    def snooze_reminder(self, event_id: int, minutes: int) -> None:
        snoozed = datetime.now() + timedelta(minutes=minutes)
        with self.transaction() as connection:
            connection.execute(
                "UPDATE reminder_events SET delivered_at=NULL, snoozed_until=? WHERE id=?",
                (snoozed.isoformat(timespec="seconds"), event_id),
            )

    def get_setting(self, key: str) -> str:
        row = self._connection().execute(
            "SELECT value FROM settings WHERE key=?", (key,)
        ).fetchone()
        return row["value"] if row else DEFAULT_SETTINGS.get(key, "")

    def set_setting(self, key: str, value: str) -> None:
        with self.transaction() as connection:
            connection.execute(
                """
                INSERT INTO settings(key, value) VALUES(?, ?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value
                """,
                (key, value),
            )

    def all_settings(self) -> dict[str, str]:
        settings = dict(DEFAULT_SETTINGS)
        settings.update(
            {row["key"]: row["value"] for row in self._connection().execute("SELECT * FROM settings")}
        )
        return settings

    def backup_to(self, destination: Path | str) -> None:
        target = sqlite3.connect(destination)
        try:
            self._connection().backup(target)
        finally:
            target.close()

    def close(self) -> None:
        connection = getattr(self._local, "connection", None)
        if connection is not None:
            connection.close()
            self._local.connection = None

    def as_dicts(self) -> list[dict[str, Any]]:
        return [asdict(Dossier(**dict(row))) for row in self._connection().execute("SELECT * FROM dossiers ORDER BY expiry_date, id")]
