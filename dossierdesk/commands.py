from __future__ import annotations

import re
from dataclasses import dataclass, field

from .database import Dossier


DATE_PATTERN = r"\d{4}-\d{2}-\d{2}|\d{1,2}[./-]\d{1,2}[./-]\d{4}"


@dataclass(slots=True)
class CommandAction:
    kind: str
    message: str = ""
    dossier: Dossier | None = None
    dossier_no: str = ""
    value: str = ""
    meta: dict[str, str | int] = field(default_factory=dict)


HELP_TEXT = (
    "Try: ‘add dossier DS-104 from City Hall expires 2026-08-15 "
    "summary Building permit review examiner Ana’, ‘show overdue’, "
    "‘show due in 14 days’, ‘mark DS-104 complete’, or ‘remind DS-104 at 14:30’."
)


def _clean(value: str | None) -> str:
    return re.sub(r"\s+", " ", value or "").strip(" ,.;")


def _normalize_date(value: str) -> str:
    value = value.strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return value
    match = re.fullmatch(r"(\d{1,2})[./-](\d{1,2})[./-](\d{4})", value)
    if not match:
        return value
    day, month, year = match.groups()
    return f"{int(year):04d}-{int(month):02d}-{int(day):02d}"


def parse_command(text: str, default_alert_time: str = "09:00", default_days: str = "7,3") -> CommandAction:
    original = _clean(text)
    lowered = original.casefold()
    if not original:
        return CommandAction("error", "Type or speak a command first.")
    if lowered in {"help", "commands", "what can i say", "ajutor", "comenzi"}:
        return CommandAction("help", HELP_TEXT)

    if re.fullmatch(r"(?:show|list|arat[aă])\s+(?:all|everything|toate)", lowered):
        return CommandAction("filter", "Showing all dossiers.", value="All")
    if re.fullmatch(r"(?:show|list|arat[aă])\s+(?:overdue|expired|restante|expirate)", lowered):
        return CommandAction("filter", "Showing overdue dossiers.", value="Overdue")
    due_match = re.fullmatch(
        r"(?:show|list|arat[aă])\s+(?:due|expiring|scadente)(?:\s+in)?\s+(\d{1,3})\s+(?:days|day|zile)",
        lowered,
    )
    if due_match:
        days = max(1, min(365, int(due_match.group(1))))
        return CommandAction("filter", f"Showing dossiers due in {days} days.", value=f"Next {days} days")

    complete_match = re.fullmatch(
        r"(?:mark|set|complete|finalize|inchide|închide)\s+(?:dossier|dosar)?\s*(.+?)\s+(?:as\s+)?(?:complete|completed|done|finalizat|finalizata|finalizată)",
        original,
        flags=re.IGNORECASE,
    )
    if complete_match:
        number = _clean(complete_match.group(1))
        return CommandAction("complete", f"Marking {number} completed.", dossier_no=number)

    remind_match = re.fullmatch(
        r"(?:remind|alert|aminte[sș]te)\s+(?:dossier|dosar)?\s*(.+?)\s+(?:at|la)\s+(\d{1,2}:\d{2})",
        original,
        flags=re.IGNORECASE,
    )
    if remind_match:
        number = _clean(remind_match.group(1))
        hour, minute = (int(part) for part in remind_match.group(2).split(":"))
        if hour > 23 or minute > 59:
            return CommandAction("error", "The reminder time must be between 00:00 and 23:59.")
        alert_time = f"{hour:02d}:{minute:02d}"
        return CommandAction(
            "remind", f"Reminder time for {number} will be {alert_time}.", dossier_no=number, value=alert_time
        )

    if re.match(r"^(?:add|new|adauga|adaug[aă])\s+(?:dossier|dosar)\b", original, flags=re.IGNORECASE):
        return _parse_add(original, default_alert_time, default_days)

    return CommandAction("error", f"I could not safely understand that command. {HELP_TEXT}")


def _parse_add(text: str, default_alert_time: str, default_days: str) -> CommandAction:
    prefix = re.match(r"^(?:add|new|adauga|adaug[aă])\s+(?:dossier|dosar)\s+", text, flags=re.IGNORECASE)
    if not prefix:
        return CommandAction("error", HELP_TEXT)
    body = text[prefix.end():]
    number_match = re.match(
        r"(.+?)(?=\s+(?:from|issued\s+by|emis\s+de|emitent|expires|expiring|expir[aă])\b)",
        body,
        flags=re.IGNORECASE,
    )
    if not number_match:
        return CommandAction("error", "I need the dossier number followed by ‘from’ or ‘expires’.")
    dossier_no = _clean(number_match.group(1))

    expiry_match = re.search(
        rf"\b(?:expires|expiring|expir[aă](?:\s+la)?|due)\s+({DATE_PATTERN})",
        body,
        flags=re.IGNORECASE,
    )
    if not expiry_match:
        return CommandAction("error", "I need an expiry date, for example ‘expires 2026-08-15’.")

    issuer_match = re.search(
        r"\b(?:from|issued\s+by|emis\s+de|emitent)\s+(.+?)(?=\s+(?:expires|expiring|expir[aă]|due|summary|rezumat|examiner|responsabil)\b|$)",
        body,
        flags=re.IGNORECASE,
    )
    summary_match = re.search(
        r"\b(?:summary|rezumat|descriere|obiect)\s+(.+?)(?=\s+(?:examiner|responsabil|owner)\b|$)",
        body,
        flags=re.IGNORECASE,
    )
    examiner_match = re.search(
        r"\b(?:examiner|responsabil|owner)\s+(.+?)$", body, flags=re.IGNORECASE
    )
    dossier = Dossier(
        dossier_no=dossier_no,
        issuer=_clean(issuer_match.group(1) if issuer_match else ""),
        summary=_clean(summary_match.group(1) if summary_match else ""),
        expiry_date=_normalize_date(expiry_match.group(1)),
        examiner=_clean(examiner_match.group(1) if examiner_match else ""),
        alert_time=default_alert_time,
        reminder_days=default_days,
    )
    return CommandAction("add", f"Ready to add dossier {dossier_no}.", dossier=dossier)
