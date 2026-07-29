from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable

from .database import Dossier, normalize_reminder_days, validate_time


HEADER_ALIASES = {
    "dossier_no": {
        "dossier", "dossier no", "dossier number", "file number", "case number",
        "dosar", "nr dosar", "numar dosar", "număr dosar", "numarul dosarului",
    },
    "issuer": {
        "issuer", "issued by", "emitted by", "who emitted it", "emitent", "emis de",
        "institutie", "instituție", "expeditor",
    },
    "summary": {
        "summary", "short summary", "description", "subject", "rezumat", "descriere", "obiect",
    },
    "expiry_date": {
        "expiry", "expiry date", "date of expiry", "due date", "deadline", "expires",
        "data expirare", "data expirarii", "data expirării", "data scadenta", "data scadenței", "termen",
    },
    "examiner": {"examiner", "owner", "responsible", "responsabil", "inspector"},
    "alert_time": {"alert time", "reminder time", "ora alerta", "ora alertă"},
    "reminder_days": {"reminder days", "alert days", "zile alerta", "zile alertă"},
    "status": {"status", "stare"},
}


@dataclass(slots=True)
class ImportResult:
    dossiers: list[Dossier]
    warnings: list[str]
    source_rows: int


def _normalized_header(value: Any) -> str:
    text = str(value or "").strip().casefold().replace("_", " ")
    return re.sub(r"\s+", " ", text)


def _header_map(row: Iterable[Any]) -> dict[int, str]:
    aliases = {alias: field for field, values in HEADER_ALIASES.items() for alias in values}
    return {index: aliases[normalized] for index, cell in enumerate(row) if (normalized := _normalized_header(cell)) in aliases}


def parse_date(value: Any) -> str:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (int, float)) and 1 <= value <= 2_958_465:
        try:
            from openpyxl.utils.datetime import from_excel

            converted = from_excel(value)
            return (converted.date() if isinstance(converted, datetime) else converted).isoformat()
        except Exception:
            pass
    text = str(value or "").strip()
    for fmt in (
        "%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y", "%d-%m-%Y", "%m/%d/%Y",
        "%Y/%m/%d", "%d.%m.%y", "%d/%m/%y",
    ):
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    raise ValueError(f"unrecognized date ‘{text}’")


def read_import_file(
    path: Path | str,
    default_alert_time: str = "09:00",
    default_reminder_days: str = "7,3",
) -> ImportResult:
    source = Path(path)
    suffix = source.suffix.casefold()
    if suffix in {".xlsx", ".xlsm"}:
        tables = _read_xlsx(source)
    elif suffix == ".xls":
        tables = _read_xls(source)
    elif suffix in {".csv", ".tsv", ".txt"}:
        tables = [(source.name, _read_delimited(source))]
    else:
        raise ValueError("Supported imports are .xlsx, .xlsm, .xls, .csv, .tsv, and .txt files.")

    dossiers: list[Dossier] = []
    warnings: list[str] = []
    source_rows = 0
    for sheet_name, rows in tables:
        parsed, messages, count = _rows_to_dossiers(
            rows, sheet_name, default_alert_time, default_reminder_days
        )
        dossiers.extend(parsed)
        warnings.extend(messages)
        source_rows += count
    return ImportResult(dossiers, warnings, source_rows)


def _read_xlsx(path: Path) -> list[tuple[str, list[list[Any]]]]:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise RuntimeError("Excel support is not installed in this build.") from exc
    workbook = load_workbook(path, read_only=True, data_only=True)
    tables: list[tuple[str, list[list[Any]]]] = []
    try:
        for sheet in workbook.worksheets:
            rows = [list(row) for row in sheet.iter_rows(values_only=True)]
            if any(any(cell not in (None, "") for cell in row) for row in rows):
                tables.append((sheet.title, rows))
    finally:
        workbook.close()
    return tables


def _read_xls(path: Path) -> list[tuple[str, list[list[Any]]]]:
    try:
        import xlrd
    except ImportError as exc:
        raise RuntimeError(
            "Legacy .xls support is not installed. Save the file as .xlsx or CSV and try again."
        ) from exc
    workbook = xlrd.open_workbook(path)
    tables: list[tuple[str, list[list[Any]]]] = []
    for sheet in workbook.sheets():
        rows = [sheet.row_values(index) for index in range(sheet.nrows)]
        if rows:
            tables.append((sheet.name, rows))
    return tables


def _read_delimited(path: Path) -> list[list[str]]:
    raw = path.read_bytes()
    text = None
    for encoding in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ValueError("The text encoding could not be recognized.")
    sample = text[:8192]
    if path.suffix.casefold() == ".tsv":
        dialect = csv.excel_tab
    else:
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel_tab if "\t" in sample else csv.excel
    return [row for row in csv.reader(text.splitlines(), dialect) if any(cell.strip() for cell in row)]


def _rows_to_dossiers(
    rows: list[list[Any]],
    source_name: str,
    default_alert_time: str,
    default_reminder_days: str,
) -> tuple[list[Dossier], list[str], int]:
    rows = [row for row in rows if any(cell not in (None, "") for cell in row)]
    if not rows:
        return [], [], 0

    header_index = -1
    mapping: dict[int, str] = {}
    for index, row in enumerate(rows[:20]):
        candidate = _header_map(row)
        if "dossier_no" in candidate.values() and "expiry_date" in candidate.values():
            header_index = index
            mapping = candidate
            break
    if header_index < 0:
        mapping = {0: "dossier_no", 1: "issuer", 2: "summary", 3: "expiry_date"}
        data_rows = rows
        start_row = 1
    else:
        data_rows = rows[header_index + 1:]
        start_row = header_index + 2

    dossiers: list[Dossier] = []
    warnings: list[str] = []
    for offset, row in enumerate(data_rows):
        row_number = start_row + offset
        source = {
            field: (row[index] if index < len(row) else "")
            for index, field in mapping.items()
        }
        if not str(source.get("dossier_no", "") or "").strip() and not str(source.get("expiry_date", "") or "").strip():
            continue
        try:
            dossier_no = str(source.get("dossier_no", "") or "").strip()
            if not dossier_no:
                raise ValueError("missing dossier number")
            expiry_date = parse_date(source.get("expiry_date"))
            alert_time = validate_time(str(source.get("alert_time") or default_alert_time))
            reminder_days = normalize_reminder_days(str(source.get("reminder_days") or default_reminder_days))
            status_text = str(source.get("status") or "Open").strip().casefold()
            status = "Completed" if status_text in {"completed", "complete", "done", "finalizat", "închis", "inchis"} else "Open"
            dossiers.append(
                Dossier(
                    dossier_no=dossier_no,
                    issuer=str(source.get("issuer", "") or "").strip(),
                    summary=str(source.get("summary", "") or "").strip(),
                    expiry_date=expiry_date,
                    examiner=str(source.get("examiner", "") or "").strip(),
                    alert_time=alert_time,
                    reminder_days=reminder_days,
                    status=status,
                )
            )
        except (ValueError, TypeError) as exc:
            warnings.append(f"{source_name}, row {row_number}: {exc}")
    return dossiers, warnings, len(data_rows)


def export_xlsx(path: Path | str, rows: list[dict[str, Any]]) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.worksheet.table import Table, TableStyleInfo

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Dossiers"
    headers = [
        "No.", "Dossier number", "Issued by", "Short summary", "Expiry date",
        "Examiner", "Alert time", "Reminder days", "Status",
    ]
    sheet.append(headers)
    for index, row in enumerate(rows, 1):
        sheet.append(
            [
                index, row["dossier_no"], row["issuer"], row["summary"],
                date.fromisoformat(row["expiry_date"]), row["examiner"], row["alert_time"],
                row["reminder_days"], row["status"],
            ]
        )
    header_fill = PatternFill("solid", fgColor="173F5F")
    header_font = Font(color="FFFFFF", bold=True)
    thin = Side(style="thin", color="D9E2E8")
    for cell in sheet[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(vertical="center")
        cell.border = Border(bottom=thin)
    for cell in sheet["E"][1:]:
        cell.number_format = "yyyy-mm-dd"
    for row_cells in sheet.iter_rows(min_row=2):
        for cell in row_cells:
            cell.alignment = Alignment(vertical="top", wrap_text=cell.column in {3, 4})
    widths = {"A": 8, "B": 20, "C": 24, "D": 48, "E": 15, "F": 20, "G": 13, "H": 16, "I": 14}
    for column, width in widths.items():
        sheet.column_dimensions[column].width = width
    sheet.row_dimensions[1].height = 28
    sheet.freeze_panes = "A2"
    sheet.sheet_view.showGridLines = False
    if rows:
        table = Table(displayName="DossiersTable", ref=f"A1:I{len(rows) + 1}")
        table.tableStyleInfo = TableStyleInfo(
            name="TableStyleMedium2", showFirstColumn=False, showLastColumn=False,
            showRowStripes=True, showColumnStripes=False,
        )
        sheet.add_table(table)
    workbook.save(path)


def export_csv(path: Path | str, rows: list[dict[str, Any]]) -> None:
    headers = [
        "No.", "Dossier number", "Issued by", "Short summary", "Expiry date",
        "Examiner", "Alert time", "Reminder days", "Status",
    ]
    with Path(path).open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(headers)
        for index, row in enumerate(rows, 1):
            writer.writerow(
                [index, row["dossier_no"], row["issuer"], row["summary"], row["expiry_date"],
                 row["examiner"], row["alert_time"], row["reminder_days"], row["status"]]
            )
