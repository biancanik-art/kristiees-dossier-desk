from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from dossierdesk.app import DossierDeskApp
from dossierdesk.commands import parse_command
from dossierdesk.database import Database, Dossier, parse_reminder_days
from dossierdesk.importers import export_xlsx, read_import_file
from dossierdesk.voice import reminder_message


class DatabaseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / "test.db")

    def tearDown(self) -> None:
        self.db.close()
        self.temp.cleanup()

    def test_crud_status_and_filtering(self) -> None:
        expiry = (datetime.now().date() + timedelta(days=5)).isoformat()
        dossier_id = self.db.add_dossier(
            Dossier("DS-1", "City Hall", "Permit review", expiry, "Ana")
        )
        rows = self.db.list_dossiers(filter_name="Next 7 days")
        self.assertEqual([row["dossier_no"] for row in rows], ["DS-1"])
        self.assertEqual(rows[0]["display_status"], "Due soon")
        self.db.mark_complete(dossier_id)
        self.assertEqual(self.db.get_dossier(dossier_id).status, "Completed")
        self.assertEqual(len(self.db.list_dossiers(filter_name="Completed")), 1)

    def test_reminder_delivery_and_snooze(self) -> None:
        now = datetime(2026, 8, 1, 10, 0)
        expiry = (now.date() + timedelta(days=7)).isoformat()
        self.db.add_dossier(
            Dossier("DS-2", "Court", "Prepare papers", expiry, "Mara", "09:00", "7,3")
        )
        due = self.db.due_reminders(now)
        self.assertEqual(len(due), 1)
        self.assertEqual(due[0]["lead_days"], 7)
        event_id = self.db.record_delivery(due[0], now)
        self.assertEqual(self.db.due_reminders(now), [])
        self.assertEqual(len(self.db.due_reminders(now + timedelta(minutes=16))), 1)
        self.db.snooze_reminder(event_id, 10)
        self.assertEqual(self.db.due_reminders(datetime.now()), [])

    def test_expired_dossier_does_not_emit_old_alerts(self) -> None:
        now = datetime(2026, 8, 20, 12, 0)
        self.db.add_dossier(Dossier("OLD-1", "Archive", "Old", "2026-08-10"))
        self.assertEqual(self.db.due_reminders(now), [])

    def test_duplicate_import_policy(self) -> None:
        first = Dossier("DS-3", "A", "Old", "2026-10-10")
        second = Dossier("DS-3", "B", "New", "2026-11-11")
        self.assertEqual(self.db.import_dossiers([first])["added"], 1)
        self.assertEqual(self.db.import_dossiers([second])["skipped"], 1)
        report = self.db.import_dossiers([second], update_existing=True)
        self.assertEqual(report["updated"], 1)
        self.assertEqual(self.db.find_by_number("ds-3").issuer, "B")

    def test_reminder_day_normalization(self) -> None:
        self.assertEqual(parse_reminder_days("3,7,3,0"), [7, 3, 0])
        with self.assertRaises(ValueError):
            parse_reminder_days("-1,3")

    def test_settings_persist_after_reopening_database(self) -> None:
        database_path = Path(self.temp.name) / "test.db"
        self.db.set_setting("start_with_windows", "1")
        self.db.close()
        self.db = Database(database_path)
        self.assertEqual(self.db.get_setting("start_with_windows"), "1")


class CommandTests(unittest.TestCase):
    def test_add_command(self) -> None:
        action = parse_command(
            "add dossier DS-104 from City Hall expires 2026-08-15 "
            "summary Building permit review examiner Ana"
        )
        self.assertEqual(action.kind, "add")
        self.assertEqual(action.dossier.dossier_no, "DS-104")
        self.assertEqual(action.dossier.issuer, "City Hall")
        self.assertEqual(action.dossier.summary, "Building permit review")
        self.assertEqual(action.dossier.examiner, "Ana")

    def test_romanian_date_and_commands(self) -> None:
        action = parse_command(
            "adauga dosar 18/2026 emis de Primarie expira 15.09.2026 rezumat autorizatie responsabil Dan"
        )
        self.assertEqual(action.kind, "add")
        self.assertEqual(action.dossier.expiry_date, "2026-09-15")
        self.assertEqual(parse_command("arata scadente in 14 zile").value, "Next 14 days")

    def test_update_commands(self) -> None:
        self.assertEqual(parse_command("mark DS-104 complete").dossier_no, "DS-104")
        reminder = parse_command("remind DS-104 at 14:30")
        self.assertEqual((reminder.kind, reminder.value), ("remind", "14:30"))

    def test_spoken_reminder_names_examiner(self) -> None:
        self.assertEqual(
            reminder_message("Paul", "DS-104", 0),
            "Paul, you have a dossier due today. Dossier number DS-104.",
        )
        self.assertIn("due in 7 days", reminder_message("Ana", "DS-105", 7))

    def test_complete_add_command_inserts_dossier_immediately(self) -> None:
        class VariableStub:
            def __init__(self, value: str = "") -> None:
                self.value = value

            def get(self) -> str:
                return self.value

            def set(self, value: str) -> None:
                self.value = value

        with tempfile.TemporaryDirectory() as temp:
            database = Database(Path(temp) / "command.db")
            revealed: list[tuple[int, str]] = []
            fake_app = type("FakeApp", (), {})()
            fake_app.database = database
            fake_app.command_var = VariableStub(
                "add dossier DS-104 from City Hall expires 2026-08-15 "
                "summary Building permit review examiner Ana"
            )
            fake_app.status_var = VariableStub()
            fake_app.reveal_dossier = lambda dossier_id, message: revealed.append((dossier_id, message))

            DossierDeskApp.run_command(fake_app)

            saved = database.find_by_number("DS-104")
            self.assertIsNotNone(saved)
            self.assertEqual(saved.summary, "Building permit review")
            self.assertEqual(fake_app.command_var.get(), "")
            self.assertEqual(revealed[0][0], saved.id)
            database.close()


class ImportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_csv_aliases_and_bad_row_warning(self) -> None:
        path = self.root / "input.csv"
        path.write_text(
            "Nr dosar;Emis de;Rezumat;Data expirare;Responsabil\n"
            "A-1;Primarie;Aviz;31.12.2026;Ioana\n"
            "A-2;Tribunal;Raspuns;not-a-date;Matei\n",
            encoding="utf-8",
        )
        result = read_import_file(path)
        self.assertEqual(len(result.dossiers), 1)
        self.assertEqual(result.dossiers[0].expiry_date, "2026-12-31")
        self.assertEqual(len(result.warnings), 1)

    def test_xlsx_export_round_trip(self) -> None:
        path = self.root / "export.xlsx"
        rows = [
            {
                "dossier_no": "X-10", "issuer": "Agency", "summary": "Review",
                "expiry_date": "2026-09-30", "examiner": "Eva", "alert_time": "09:30",
                "reminder_days": "7,3", "status": "Open",
            }
        ]
        export_xlsx(path, rows)
        result = read_import_file(path)
        self.assertEqual(len(result.dossiers), 1)
        self.assertEqual(result.dossiers[0].dossier_no, "X-10")


if __name__ == "__main__":
    unittest.main()
