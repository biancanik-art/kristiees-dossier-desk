from __future__ import annotations

import shutil
import sqlite3
import subprocess
import sys
import threading
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Callable

from .commands import HELP_TEXT, parse_command
from .database import Database, Dossier, normalize_reminder_days, validate_iso_date, validate_time
from .importers import export_csv, export_xlsx, read_import_file
from .voice import recognize_once, reminder_message, speak_text


COLORS = {
    "navy": "#16354A",
    "navy_dark": "#0E2738",
    "teal": "#167D6A",
    "teal_hover": "#116656",
    "background": "#F3F6F8",
    "surface": "#FFFFFF",
    "border": "#D8E1E7",
    "text": "#1B2B36",
    "muted": "#647784",
    "blue_pale": "#E8F1F7",
    "teal_pale": "#E5F4F0",
    "amber": "#B96617",
    "amber_pale": "#FFF2DE",
    "red": "#B83A3A",
    "red_pale": "#FCEAEA",
    "green": "#25774B",
    "green_pale": "#E7F4EC",
}


def resource_path(relative: str) -> Path:
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return root / relative


def fit_dialog_to_content(window: tk.Toplevel, minimum_width: int, minimum_height: int) -> None:
    """Size a dialog for the active Tk/DPI scale while keeping it on-screen."""
    window.update_idletasks()
    available_width = max(320, window.winfo_screenwidth() - 80)
    available_height = max(420, window.winfo_screenheight() - 80)
    width = min(max(minimum_width, window.winfo_reqwidth()), available_width)
    height = min(max(minimum_height, window.winfo_reqheight()), available_height)
    window.geometry(f"{width}x{height}")


def set_start_with_windows(enabled: bool) -> None:
    if sys.platform != "win32":
        return
    import winreg

    registry_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, registry_path, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            try:
                winreg.DeleteValue(key, "DossierDesk")
            except FileNotFoundError:
                pass
            if getattr(sys, "frozen", False):
                arguments = [sys.executable, "--minimized"]
            else:
                arguments = [sys.executable, str(Path(sys.argv[0]).resolve()), "--minimized"]
            winreg.SetValueEx(key, "KristieesDossierDesk", 0, winreg.REG_SZ, subprocess.list2cmdline(arguments))
        else:
            for value_name in ("KristieesDossierDesk", "DossierDesk"):
                try:
                    winreg.DeleteValue(key, value_name)
                except FileNotFoundError:
                    pass


class Card(tk.Frame):
    def __init__(
        self,
        master: tk.Misc,
        title: str,
        value_var: tk.StringVar,
        accent: str,
        command: Callable[[], None],
    ) -> None:
        super().__init__(master, bg=COLORS["surface"], highlightbackground=COLORS["border"], highlightthickness=1)
        self.command = command
        stripe = tk.Frame(self, bg=accent, width=5)
        stripe.pack(side="left", fill="y")
        content = tk.Frame(self, bg=COLORS["surface"], padx=16, pady=11)
        content.pack(side="left", fill="both", expand=True)
        value = tk.Label(content, textvariable=value_var, bg=COLORS["surface"], fg=COLORS["text"], font=("Segoe UI Semibold", 20))
        value.pack(anchor="w")
        label = tk.Label(content, text=title, bg=COLORS["surface"], fg=COLORS["muted"], font=("Segoe UI", 9))
        label.pack(anchor="w")
        for widget in (self, stripe, content, value, label):
            widget.bind("<Button-1>", lambda _event: self.command())
            widget.configure(cursor="hand2")


class DossierDialog(tk.Toplevel):
    def __init__(
        self,
        master: "DossierDeskApp",
        database: Database,
        dossier: Dossier | None = None,
        on_saved: Callable[[int], None] | None = None,
    ) -> None:
        super().__init__(master)
        self.database = database
        self.dossier = dossier
        self.on_saved = on_saved
        self.title("Edit dossier" if dossier and dossier.id else "Add dossier")
        self.geometry("640x700")
        self.minsize(610, 640)
        self.resizable(True, True)
        self.configure(bg=COLORS["background"])
        self.transient(master)
        self.grab_set()

        settings = database.all_settings()
        default = dossier or Dossier(
            dossier_no="",
            issuer="",
            summary="",
            expiry_date="",
            alert_time=settings["default_alert_time"],
            reminder_days=settings["default_reminder_days"],
        )
        self.variables = {
            "dossier_no": tk.StringVar(value=default.dossier_no),
            "issuer": tk.StringVar(value=default.issuer),
            "expiry_date": tk.StringVar(value=default.expiry_date),
            "examiner": tk.StringVar(value=default.examiner),
            "alert_time": tk.StringVar(value=default.alert_time),
            "reminder_days": tk.StringVar(value=default.reminder_days),
            "status": tk.StringVar(value=default.status),
        }

        header = tk.Frame(self, bg=COLORS["navy"], padx=24, pady=18)
        header.pack(fill="x")
        tk.Label(
            header,
            text="Edit dossier" if dossier and dossier.id else "New dossier",
            bg=COLORS["navy"], fg="white", font=("Segoe UI Semibold", 17),
        ).pack(anchor="w")
        tk.Label(
            header, text="All information stays on this computer.",
            bg=COLORS["navy"], fg="#CFE0EA", font=("Segoe UI", 9),
        ).pack(anchor="w", pady=(3, 0))

        body = tk.Frame(self, bg=COLORS["surface"], padx=24, pady=18)
        body.pack(fill="both", expand=True, padx=18, pady=18)
        body.grid_columnconfigure(0, weight=1)
        body.grid_columnconfigure(1, weight=1)

        self._field(body, "Dossier number *", "dossier_no", 0, 0, columnspan=1)
        self._field(body, "Issued by", "issuer", 0, 1, columnspan=1)

        tk.Label(body, text="Short summary", bg=COLORS["surface"], fg=COLORS["text"], font=("Segoe UI Semibold", 9)).grid(
            row=2, column=0, columnspan=2, sticky="w", pady=(14, 5)
        )
        self.summary = tk.Text(
            body, height=5, wrap="word", relief="solid", bd=1,
            highlightthickness=0, font=("Segoe UI", 10), fg=COLORS["text"], padx=8, pady=7,
        )
        self.summary.grid(row=3, column=0, columnspan=2, sticky="ew")
        self.summary.insert("1.0", default.summary)

        self._field(body, "Expiry date * (YYYY-MM-DD)", "expiry_date", 4, 0)
        self._field(body, "Examiner / owner", "examiner", 4, 1)
        self._field(body, "Beep time (HH:MM)", "alert_time", 6, 0)
        self._field(body, "Alert days before expiry", "reminder_days", 6, 1)

        tk.Label(
            body, text="Use comma-separated days, e.g. 14,7,3,1. Add 0 for an alert on the expiry date.",
            bg=COLORS["surface"], fg=COLORS["muted"], font=("Segoe UI", 8),
        ).grid(row=8, column=0, columnspan=2, sticky="w", pady=(5, 12))

        tk.Label(body, text="Status", bg=COLORS["surface"], fg=COLORS["text"], font=("Segoe UI Semibold", 9)).grid(
            row=9, column=0, sticky="w", pady=(0, 5)
        )
        status = ttk.Combobox(body, textvariable=self.variables["status"], values=["Open", "Completed"], state="readonly", width=20)
        status.grid(row=10, column=0, sticky="ew", padx=(0, 8))

        # Keep primary actions outside the expanding form. At 125%/150% Windows
        # display scaling, putting these in the fixed-height body hid them below
        # the bottom of the window and made the form impossible to submit.
        actions = tk.Frame(self, bg=COLORS["surface"], padx=24, pady=16)
        actions.pack(side="bottom", fill="x", padx=18, pady=(0, 18), before=body)
        ttk.Button(actions, text="Cancel", style="Secondary.TButton", command=self.destroy).pack(side="left", padx=(0, 8))
        self.save_button = ttk.Button(actions, text="Save dossier", style="Accent.TButton", command=self._save)
        self.save_button.pack(side="right")
        self.bind("<Control-Return>", lambda _event: self._save())
        self.bind("<Escape>", lambda _event: self.destroy())
        fit_dialog_to_content(self, 640, 700)
        self.after(50, lambda: self.focus_force())

    def _field(self, parent: tk.Frame, label: str, key: str, row: int, column: int, columnspan: int = 1) -> None:
        tk.Label(parent, text=label, bg=COLORS["surface"], fg=COLORS["text"], font=("Segoe UI Semibold", 9)).grid(
            row=row, column=column, columnspan=columnspan, sticky="w", padx=(0 if column == 0 else 8, 0), pady=(0 if row == 0 else 14, 5)
        )
        entry = ttk.Entry(parent, textvariable=self.variables[key], font=("Segoe UI", 10))
        entry.grid(
            row=row + 1, column=column, columnspan=columnspan, sticky="ew",
            padx=(0, 8) if column == 0 and columnspan == 1 else (8, 0) if column == 1 else 0,
        )
        if key == "dossier_no":
            entry.focus_set()

    def _save(self) -> None:
        try:
            dossier = Dossier(
                id=self.dossier.id if self.dossier else None,
                dossier_no=self.variables["dossier_no"].get(),
                issuer=self.variables["issuer"].get(),
                summary=self.summary.get("1.0", "end").strip(),
                expiry_date=validate_iso_date(self.variables["expiry_date"].get()),
                examiner=self.variables["examiner"].get(),
                alert_time=validate_time(self.variables["alert_time"].get()),
                reminder_days=normalize_reminder_days(self.variables["reminder_days"].get()),
                status=self.variables["status"].get(),
                created_at=self.dossier.created_at if self.dossier else None,
            )
            if dossier.id:
                self.database.update_dossier(dossier)
                saved_id = dossier.id
            else:
                saved_id = self.database.add_dossier(dossier)
        except (ValueError, sqlite3.IntegrityError) as exc:
            message = "That dossier number already exists." if isinstance(exc, sqlite3.IntegrityError) else str(exc)
            messagebox.showerror("Cannot save dossier", message, parent=self)
            return
        if self.on_saved:
            self.on_saved(saved_id)
        self.destroy()


class SettingsDialog(tk.Toplevel):
    def __init__(self, master: "DossierDeskApp", database: Database) -> None:
        super().__init__(master)
        self.database = database
        self.title("Settings")
        self.geometry("560x500")
        self.minsize(520, 460)
        self.resizable(True, True)
        self.configure(bg=COLORS["background"])
        self.transient(master)
        self.grab_set()
        settings = database.all_settings()
        self.time = tk.StringVar(value=settings["default_alert_time"])
        self.days = tk.StringVar(value=settings["default_reminder_days"])
        self.sound = tk.BooleanVar(value=settings["sound_enabled"] == "1")
        self.speech = tk.BooleanVar(value=settings["speech_enabled"] == "1")
        self.tray = tk.BooleanVar(value=settings["minimize_to_tray"] == "1")
        self.startup = tk.BooleanVar(value=settings["start_with_windows"] == "1")

        header = tk.Frame(self, bg=COLORS["navy"], padx=24, pady=18)
        header.pack(fill="x")
        tk.Label(header, text="Settings", bg=COLORS["navy"], fg="white", font=("Segoe UI Semibold", 17)).pack(anchor="w")
        tk.Label(header, text="Defaults apply to new dossiers.", bg=COLORS["navy"], fg="#CFE0EA", font=("Segoe UI", 9)).pack(anchor="w", pady=(3, 0))
        body = tk.Frame(self, bg=COLORS["surface"], padx=24, pady=20)
        body.pack(fill="both", expand=True, padx=18, pady=18)
        body.grid_columnconfigure(0, weight=1)
        body.grid_columnconfigure(1, weight=1)

        tk.Label(body, text="Default beep time", bg="white", fg=COLORS["text"], font=("Segoe UI Semibold", 9)).grid(row=0, column=0, sticky="w")
        tk.Label(body, text="Default alert days", bg="white", fg=COLORS["text"], font=("Segoe UI Semibold", 9)).grid(row=0, column=1, sticky="w", padx=(10, 0))
        ttk.Entry(body, textvariable=self.time).grid(row=1, column=0, sticky="ew", pady=(5, 15), padx=(0, 10))
        ttk.Entry(body, textvariable=self.days).grid(row=1, column=1, sticky="ew", pady=(5, 15), padx=(10, 0))
        ttk.Checkbutton(body, text="Play a beep when a reminder appears", variable=self.sound).grid(row=2, column=0, columnspan=2, sticky="w", pady=6)
        ttk.Checkbutton(body, text="Speak the examiner's name and deadline aloud", variable=self.speech).grid(row=3, column=0, columnspan=2, sticky="w", pady=6)
        ttk.Checkbutton(body, text="Closing the window minimizes to the notification area", variable=self.tray).grid(row=4, column=0, columnspan=2, sticky="w", pady=6)
        startup_check = ttk.Checkbutton(
            body,
            text="Start Kristiee's Dossier Desk when I sign in to Windows",
            variable=self.startup,
        )
        startup_check.grid(row=5, column=0, columnspan=2, sticky="w", pady=6)
        if sys.platform != "win32":
            startup_check.state(["disabled"])
        tk.Label(
            body,
            text="Reminder checks happen locally every 30 seconds while the app is running.\nNo dossier data, speech, or usage information is uploaded.",
            justify="left", bg="white", fg=COLORS["muted"], font=("Segoe UI", 9),
        ).grid(row=6, column=0, columnspan=2, sticky="w", pady=(16, 8))
        # Reserve this footer before the body so Save stays visible at every DPI.
        actions = tk.Frame(self, bg="white", padx=24, pady=16)
        actions.pack(side="bottom", fill="x", padx=18, pady=(0, 18), before=body)
        ttk.Button(actions, text="Cancel", style="Secondary.TButton", command=self.destroy).pack(side="left", padx=(0, 8))
        self.save_button = ttk.Button(actions, text="Save settings", style="Accent.TButton", command=self._save)
        self.save_button.pack(side="right")
        self.bind("<Control-Return>", lambda _event: self._save())
        self.bind("<Escape>", lambda _event: self.destroy())
        fit_dialog_to_content(self, 560, 500)

    def _save(self) -> None:
        try:
            alert_time = validate_time(self.time.get())
            reminder_days = normalize_reminder_days(self.days.get())
            set_start_with_windows(self.startup.get())
        except (ValueError, OSError) as exc:
            messagebox.showerror("Cannot save settings", str(exc), parent=self)
            return
        values = {
            "default_alert_time": alert_time,
            "default_reminder_days": reminder_days,
            "sound_enabled": "1" if self.sound.get() else "0",
            "speech_enabled": "1" if self.speech.get() else "0",
            "minimize_to_tray": "1" if self.tray.get() else "0",
            "start_with_windows": "1" if self.startup.get() else "0",
        }
        for key, value in values.items():
            self.database.set_setting(key, value)
        self.destroy()


class ReminderWindow(tk.Toplevel):
    def __init__(self, master: "DossierDeskApp", reminders: list[dict], on_done: Callable[[], None]) -> None:
        super().__init__(master)
        self.master_app = master
        self.reminders = reminders
        self.on_done = on_done
        self.current: dict | None = None
        self.event_id: int | None = None
        self.title("Dossier reminder")
        self.geometry("520x390")
        self.resizable(False, False)
        self.configure(bg=COLORS["surface"])
        self.attributes("-topmost", True)
        self.protocol("WM_DELETE_WINDOW", self._snooze)
        self._show_next()

    def _clear(self) -> None:
        for child in self.winfo_children():
            child.destroy()

    def _show_next(self) -> None:
        if not self.reminders:
            self.on_done()
            self.destroy()
            return
        self._clear()
        self.current = self.reminders.pop(0)
        self.event_id = self.master_app.database.record_delivery(self.current)
        self.master_app.play_alert_sound()
        self.master_app.speak_reminder(self.current)
        self.master_app.tray_notify(
            "Dossier deadline",
            f"{self.current['dossier_no']} expires {self.current['expiry_date']}.",
        )

        lead = self.current["lead_days"]
        label = "Due today" if lead == 0 else f"Due in {lead} day{'s' if lead != 1 else ''}"
        band = tk.Frame(self, bg=COLORS["amber"], height=8)
        band.pack(fill="x")
        body = tk.Frame(self, bg="white", padx=30, pady=26)
        body.pack(fill="both", expand=True)
        tk.Label(body, text=label.upper(), bg="white", fg=COLORS["amber"], font=("Segoe UI Semibold", 10)).pack(anchor="w")
        tk.Label(body, text=self.current["dossier_no"], bg="white", fg=COLORS["text"], font=("Segoe UI Semibold", 22)).pack(anchor="w", pady=(5, 8))
        detail = f"Expires: {self.current['expiry_date']}   •   Examiner: {self.current['examiner'] or 'Not assigned'}"
        tk.Label(body, text=detail, bg="white", fg=COLORS["muted"], font=("Segoe UI", 10)).pack(anchor="w")
        tk.Label(
            body, text=self.current["summary"] or "No summary supplied.", wraplength=450, justify="left",
            bg=COLORS["blue_pale"], fg=COLORS["text"], font=("Segoe UI", 10), padx=14, pady=12,
        ).pack(fill="x", pady=(18, 18))
        if self.reminders:
            tk.Label(body, text=f"{len(self.reminders)} more reminder(s) waiting", bg="white", fg=COLORS["muted"], font=("Segoe UI", 8)).pack(anchor="w")
        actions = tk.Frame(body, bg="white")
        actions.pack(fill="x", side="bottom")
        ttk.Button(actions, text="Snooze 10 min", style="Secondary.TButton", command=self._snooze).pack(side="left")
        ttk.Button(actions, text="Open dossier", style="Secondary.TButton", command=self._open).pack(side="left", padx=8)
        ttk.Button(actions, text="Acknowledge", style="Accent.TButton", command=self._acknowledge).pack(side="right")
        self.lift()
        self.focus_force()

    def _acknowledge(self) -> None:
        if self.event_id:
            self.master_app.database.acknowledge_reminder(self.event_id)
        self._show_next()

    def _snooze(self) -> None:
        if self.event_id:
            self.master_app.database.snooze_reminder(self.event_id, 10)
        self._show_next()

    def _open(self) -> None:
        dossier_id = self.current["id"] if self.current else None
        if self.event_id:
            self.master_app.database.acknowledge_reminder(self.event_id)
        self.on_done()
        self.destroy()
        if dossier_id:
            self.master_app.show_window()
            self.master_app.edit_dossier(dossier_id)


class TrayController:
    def __init__(self, app: "DossierDeskApp") -> None:
        self.app = app
        self.icon = None
        try:
            import pystray
            from PIL import Image, ImageDraw

            image = Image.new("RGBA", (64, 64), COLORS["navy"])
            draw = ImageDraw.Draw(image)
            draw.rounded_rectangle((12, 8, 52, 56), radius=5, fill="white")
            draw.rectangle((20, 20, 44, 24), fill=COLORS["teal"])
            draw.rectangle((20, 31, 44, 35), fill=COLORS["teal"])
            draw.rectangle((20, 42, 37, 46), fill=COLORS["amber"])
            menu = pystray.Menu(
                pystray.MenuItem("Open Kristiee's Dossier Desk", lambda: self.app.after(0, self.app.show_window), default=True),
                pystray.MenuItem("Check reminders", lambda: self.app.after(0, self.app.check_reminders)),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Quit", lambda: self.app.after(0, self.app.quit_app)),
            )
            self.icon = pystray.Icon("KristieesDossierDesk", image, "Kristiee's Dossier Desk", menu)
            self.icon.run_detached()
        except (ImportError, OSError):
            self.icon = None

    @property
    def available(self) -> bool:
        return self.icon is not None

    def notify(self, title: str, message: str) -> None:
        if self.icon:
            try:
                self.icon.notify(message, title)
            except Exception:
                pass

    def stop(self) -> None:
        if self.icon:
            try:
                self.icon.stop()
            except Exception:
                pass


class DossierDeskApp(tk.Tk):
    def __init__(self, database: Database | None = None, minimized: bool = False) -> None:
        super().__init__()
        self.database = database or Database()
        self.title("Kristiee's Dossier Desk — Offline deadline register")
        self.geometry("1240x760")
        self.minsize(980, 620)
        self.configure(bg=COLORS["background"])
        icon_path = resource_path("assets/DossierDesk.ico")
        if icon_path.exists():
            try:
                self.iconbitmap(default=str(icon_path))
            except tk.TclError:
                pass
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._configure_styles()
        self.reminder_window: ReminderWindow | None = None
        self._search_after: str | None = None
        self._hidden_hint_shown = False

        self.search_var = tk.StringVar()
        self.filter_var = tk.StringVar(value="All")
        self.command_var = tk.StringVar()
        self.status_var = tk.StringVar(value="Ready — your data is stored only on this computer.")
        self.count_vars = {name: tk.StringVar(value="0") for name in ("all", "open", "due_7", "overdue")}

        self._build_ui()
        self.tray = TrayController(self)
        self.refresh()
        self.after(1200, self.check_reminders)
        self.after(30_000, self._reminder_tick)
        if minimized and self.tray.available:
            self.after(100, self.withdraw)

    def _configure_styles(self) -> None:
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("TButton", font=("Segoe UI Semibold", 9), padding=(13, 8), borderwidth=0)
        style.configure("Accent.TButton", background=COLORS["teal"], foreground="white")
        style.map("Accent.TButton", background=[("active", COLORS["teal_hover"]), ("disabled", "#9BB8B2")])
        style.configure("Secondary.TButton", background=COLORS["blue_pale"], foreground=COLORS["navy"])
        style.map("Secondary.TButton", background=[("active", "#D9E8F1")])
        style.configure("Danger.TButton", background=COLORS["red_pale"], foreground=COLORS["red"])
        style.configure("TEntry", padding=8, fieldbackground="white", bordercolor=COLORS["border"], lightcolor=COLORS["border"], darkcolor=COLORS["border"])
        style.configure("TCombobox", padding=7, fieldbackground="white", bordercolor=COLORS["border"])
        style.configure("Treeview", background="white", fieldbackground="white", foreground=COLORS["text"], rowheight=39, borderwidth=0, font=("Segoe UI", 9))
        style.configure("Treeview.Heading", background=COLORS["blue_pale"], foreground=COLORS["navy"], font=("Segoe UI Semibold", 9), padding=(8, 10), relief="flat")
        style.map("Treeview", background=[("selected", "#CFE5DF")], foreground=[("selected", COLORS["navy_dark"])])
        style.configure("TCheckbutton", background="white", foreground=COLORS["text"], font=("Segoe UI", 9))

    def _build_ui(self) -> None:
        header = tk.Frame(self, bg=COLORS["navy"], padx=26, pady=18)
        header.pack(fill="x")
        title_group = tk.Frame(header, bg=COLORS["navy"])
        title_group.pack(side="left")
        tk.Label(title_group, text="Kristiee's Dossier Desk", bg=COLORS["navy"], fg="white", font=("Segoe UI Semibold", 20)).pack(anchor="w")
        tk.Label(title_group, text="Offline document deadlines, kept under control", bg=COLORS["navy"], fg="#CFE0EA", font=("Segoe UI", 9)).pack(anchor="w")
        actions = tk.Frame(header, bg=COLORS["navy"])
        actions.pack(side="right")
        ttk.Button(actions, text="Settings", style="Secondary.TButton", command=self.open_settings).pack(side="left", padx=5)
        ttk.Button(actions, text="Import", style="Secondary.TButton", command=self.import_file).pack(side="left", padx=5)
        ttk.Button(actions, text="Export", style="Secondary.TButton", command=self.export_file).pack(side="left", padx=5)
        ttk.Button(actions, text="+ Add dossier", style="Accent.TButton", command=self.add_dossier).pack(side="left", padx=(5, 0))

        main = tk.Frame(self, bg=COLORS["background"], padx=24, pady=18)
        main.pack(fill="both", expand=True)

        cards = tk.Frame(main, bg=COLORS["background"])
        cards.pack(fill="x", pady=(0, 14))
        for index, (title, key, accent, filter_name) in enumerate(
            [
                ("All dossiers", "all", COLORS["navy"], "All"),
                ("Open", "open", COLORS["teal"], "Open"),
                ("Due within 7 days", "due_7", COLORS["amber"], "Next 7 days"),
                ("Overdue", "overdue", COLORS["red"], "Overdue"),
            ]
        ):
            cards.grid_columnconfigure(index, weight=1)
            card = Card(cards, title, self.count_vars[key], accent, lambda value=filter_name: self.set_filter(value))
            card.grid(row=0, column=index, sticky="ew", padx=(0 if index == 0 else 6, 0 if index == 3 else 6))

        toolbar = tk.Frame(main, bg=COLORS["surface"], padx=12, pady=10, highlightbackground=COLORS["border"], highlightthickness=1)
        toolbar.pack(fill="x")
        tk.Label(toolbar, text="Search", bg="white", fg=COLORS["muted"], font=("Segoe UI Semibold", 9)).pack(side="left", padx=(0, 8))
        search = ttk.Entry(toolbar, textvariable=self.search_var, width=38)
        search.pack(side="left", fill="x", expand=True)
        self.search_var.trace_add("write", self._schedule_refresh)
        tk.Label(toolbar, text="View", bg="white", fg=COLORS["muted"], font=("Segoe UI Semibold", 9)).pack(side="left", padx=(16, 8))
        filter_box = ttk.Combobox(
            toolbar, textvariable=self.filter_var,
            values=["All", "Open", "Next 7 days", "Overdue", "Completed"], state="readonly", width=16,
        )
        filter_box.pack(side="left")
        filter_box.bind("<<ComboboxSelected>>", lambda _event: self.refresh())
        ttk.Button(toolbar, text="Template", style="Secondary.TButton", command=self.save_template).pack(side="left", padx=(10, 0))

        table_frame = tk.Frame(main, bg="white", highlightbackground=COLORS["border"], highlightthickness=1)
        table_frame.pack(fill="both", expand=True, pady=(10, 0))
        columns = ("no", "dossier", "issuer", "summary", "expiry", "remaining", "examiner", "alerts", "status")
        self.tree = ttk.Treeview(table_frame, columns=columns, show="headings", selectmode="browse")
        headings = {
            "no": "No.", "dossier": "Dossier number", "issuer": "Issued by", "summary": "Short summary",
            "expiry": "Expiry date", "remaining": "Time left", "examiner": "Examiner",
            "alerts": "Alerts", "status": "Status",
        }
        widths = {"no": 55, "dossier": 140, "issuer": 160, "summary": 290, "expiry": 100, "remaining": 90, "examiner": 130, "alerts": 85, "status": 90}
        for name in columns:
            self.tree.heading(name, text=headings[name])
            self.tree.column(name, width=widths[name], minwidth=50, stretch=name in {"issuer", "summary", "examiner"}, anchor="center" if name in {"no", "expiry", "remaining", "alerts", "status"} else "w")
        scrollbar = ttk.Scrollbar(table_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self.tree.tag_configure("Overdue", background=COLORS["red_pale"], foreground=COLORS["red"])
        self.tree.tag_configure("Urgent", background=COLORS["amber_pale"])
        self.tree.tag_configure("Due today", background=COLORS["red_pale"])
        self.tree.tag_configure("Due soon", background="#FFF9EC")
        self.tree.tag_configure("Completed", foreground="#7A8B95")
        self.tree.bind("<Double-1>", lambda _event: self.edit_selected())
        self.tree.bind("<Delete>", lambda _event: self.delete_selected())
        self.tree.bind("<Button-3>", self._show_context_menu)

        bottom = tk.Frame(self, bg=COLORS["navy_dark"], padx=22, pady=12)
        # Reserve the command area before the expanding main panel so it remains
        # visible even on shorter laptop screens.
        bottom.pack(fill="x", side="bottom", before=main)
        command_group = tk.Frame(bottom, bg=COLORS["navy_dark"])
        command_group.pack(fill="x")
        tk.Label(command_group, text="Offline command", bg=COLORS["navy_dark"], fg="#BFD3DF", font=("Segoe UI Semibold", 9)).pack(side="left", padx=(0, 10))
        command_entry = ttk.Entry(command_group, textvariable=self.command_var, font=("Segoe UI", 10))
        command_entry.pack(side="left", fill="x", expand=True)
        command_entry.bind("<Return>", lambda _event: self.run_command())
        speak_button = ttk.Button(command_group, text="Speak", style="Secondary.TButton", command=self.listen_command)
        speak_button.pack(side="left", padx=(8, 6))
        if sys.platform != "win32":
            speak_button.state(["disabled"])
        ttk.Button(command_group, text="Run", style="Accent.TButton", command=self.run_command).pack(side="left")
        status_row = tk.Frame(bottom, bg=COLORS["navy_dark"])
        status_row.pack(fill="x", pady=(6, 0))
        tk.Label(status_row, textvariable=self.status_var, bg=COLORS["navy_dark"], fg="#AFC4D0", font=("Segoe UI", 8)).pack(side="left")
        tk.Label(status_row, text="Local only  •  Double-click a row to edit", bg=COLORS["navy_dark"], fg="#89A5B4", font=("Segoe UI", 8)).pack(side="right")

        self.context_menu = tk.Menu(self, tearoff=False)
        self.context_menu.add_command(label="Edit dossier", command=self.edit_selected)
        self.context_menu.add_command(label="Mark completed", command=self.toggle_complete_selected)
        self.context_menu.add_separator()
        self.context_menu.add_command(label="Delete", command=self.delete_selected)

    def _schedule_refresh(self, *_args) -> None:
        if self._search_after:
            self.after_cancel(self._search_after)
        self._search_after = self.after(180, self.refresh)

    def set_filter(self, value: str) -> None:
        self.filter_var.set(value)
        self.refresh()

    def refresh(self) -> None:
        self._search_after = None
        selected = self.selected_id()
        for child in self.tree.get_children():
            self.tree.delete(child)
        rows = self.database.list_dossiers(self.search_var.get().strip(), self.filter_var.get())
        for index, row in enumerate(rows, 1):
            days = row["days_remaining"]
            remaining = "—" if row["status"] == "Completed" else "Today" if days == 0 else f"{days} d" if days > 0 else f"{abs(days)} d late"
            summary = row["summary"] if len(row["summary"]) <= 70 else row["summary"][:67] + "…"
            self.tree.insert(
                "", "end", iid=str(row["id"]),
                values=(index, row["dossier_no"], row["issuer"], summary, row["expiry_date"], remaining, row["examiner"], row["reminder_days"], row["display_status"]),
                tags=(row["display_status"],),
            )
        if selected and self.tree.exists(str(selected)):
            self.tree.selection_set(str(selected))
        counts = self.database.counts()
        for key, value in counts.items():
            self.count_vars[key].set(str(value))
        self.status_var.set(f"{len(rows)} dossier(s) shown  •  Database: {self.database.path}")

    def selected_id(self) -> int | None:
        selection = self.tree.selection()
        return int(selection[0]) if selection else None

    def reveal_dossier(self, dossier_id: int, message: str = "") -> None:
        """Clear hidden filters, refresh, and select a dossier that was just saved."""
        if self.search_var.get():
            self.search_var.set("")
        if self._search_after:
            self.after_cancel(self._search_after)
            self._search_after = None
        self.filter_var.set("All")
        self.refresh()
        item_id = str(dossier_id)
        if self.tree.exists(item_id):
            self.tree.selection_set(item_id)
            self.tree.focus(item_id)
            self.tree.see(item_id)
        if message:
            self.status_var.set(message)

    def add_dossier(self, preset: Dossier | None = None) -> None:
        DossierDialog(
            self,
            self.database,
            preset,
            lambda dossier_id: self.reveal_dossier(dossier_id, "Dossier saved and selected in the list."),
        )

    def edit_dossier(self, dossier_id: int) -> None:
        dossier = self.database.get_dossier(dossier_id)
        if dossier:
            DossierDialog(
                self,
                self.database,
                dossier,
                lambda saved_id: self.reveal_dossier(saved_id, "Dossier changes saved."),
            )

    def edit_selected(self) -> None:
        dossier_id = self.selected_id()
        if dossier_id:
            self.edit_dossier(dossier_id)

    def toggle_complete_selected(self) -> None:
        dossier_id = self.selected_id()
        if not dossier_id:
            return
        dossier = self.database.get_dossier(dossier_id)
        if dossier:
            self.database.mark_complete(dossier_id, dossier.status != "Completed")
            self.refresh()

    def delete_selected(self) -> None:
        dossier_id = self.selected_id()
        if not dossier_id:
            return
        dossier = self.database.get_dossier(dossier_id)
        if dossier and messagebox.askyesno(
            "Delete dossier", f"Delete dossier {dossier.dossier_no}?\n\nThis cannot be undone.", parent=self
        ):
            self.database.delete_dossier(dossier_id)
            self.refresh()

    def _show_context_menu(self, event: tk.Event) -> None:
        row = self.tree.identify_row(event.y)
        if row:
            self.tree.selection_set(row)
            self.context_menu.tk_popup(event.x_root, event.y_root)

    def import_file(self) -> None:
        path = filedialog.askopenfilename(
            parent=self, title="Import dossiers",
            filetypes=[
                ("Supported files", "*.xlsx *.xlsm *.xls *.csv *.tsv *.txt"),
                ("Excel workbooks", "*.xlsx *.xlsm *.xls"),
                ("Text lists", "*.csv *.tsv *.txt"),
                ("All files", "*.*"),
            ],
        )
        if not path:
            return
        settings = self.database.all_settings()
        try:
            result = read_import_file(path, settings["default_alert_time"], settings["default_reminder_days"])
        except (ValueError, RuntimeError, OSError) as exc:
            messagebox.showerror("Import failed", str(exc), parent=self)
            return
        if not result.dossiers:
            details = "\n".join(result.warnings[:8])
            messagebox.showwarning("Nothing to import", f"No valid dossier rows were found.\n\n{details}", parent=self)
            return
        update = messagebox.askyesno(
            "Import options",
            f"Found {len(result.dossiers)} valid dossier row(s).\n\nUpdate existing dossiers when the dossier number matches?\nChoose No to skip matches.",
            parent=self,
        )
        report = self.database.import_dossiers(result.dossiers, update_existing=update)
        self.refresh()
        warning_text = ""
        if result.warnings:
            warning_text = f"\n\n{len(result.warnings)} row warning(s):\n" + "\n".join(result.warnings[:6])
            if len(result.warnings) > 6:
                warning_text += "\n…"
        messagebox.showinfo(
            "Import complete",
            f"Added: {report['added']}\nUpdated: {report['updated']}\nSkipped matches: {report['skipped']}\nErrors: {report['errors']}{warning_text}",
            parent=self,
        )

    def export_file(self) -> None:
        path = filedialog.asksaveasfilename(
            parent=self, title="Export dossier register", defaultextension=".xlsx",
            filetypes=[("Excel workbook", "*.xlsx"), ("CSV file", "*.csv")],
            initialfile=f"Dossier_Register_{datetime.now():%Y-%m-%d}.xlsx",
        )
        if not path:
            return
        rows = self.database.list_dossiers()
        try:
            if Path(path).suffix.casefold() == ".csv":
                export_csv(path, rows)
            else:
                export_xlsx(path, rows)
        except OSError as exc:
            messagebox.showerror("Export failed", str(exc), parent=self)
            return
        self.status_var.set(f"Exported {len(rows)} dossier(s) to {path}")
        messagebox.showinfo("Export complete", f"Saved {len(rows)} dossier(s).", parent=self)

    def save_template(self) -> None:
        path = filedialog.asksaveasfilename(
            parent=self, title="Save import template", defaultextension=".xlsx",
            filetypes=[("Excel workbook", "*.xlsx")], initialfile="Dossier_Import_Template.xlsx",
        )
        if not path:
            return
        source = resource_path("assets/Dossier_Import_Template.xlsx")
        try:
            if source.exists():
                shutil.copyfile(source, path)
            else:
                export_xlsx(path, [])
        except OSError as exc:
            messagebox.showerror("Could not save template", str(exc), parent=self)
            return
        self.status_var.set(f"Template saved to {path}")

    def open_settings(self) -> None:
        SettingsDialog(self, self.database)

    def run_command(self) -> None:
        text = self.command_var.get()
        settings = self.database.all_settings()
        action = parse_command(text, settings["default_alert_time"], settings["default_reminder_days"])
        self.status_var.set(action.message)
        if action.kind == "error":
            messagebox.showwarning("Command not understood", action.message, parent=self)
        elif action.kind == "help":
            messagebox.showinfo("Offline commands", action.message, parent=self)
        elif action.kind == "filter":
            self.set_filter(action.value)
            self.command_var.set("")
        elif action.kind == "add" and action.dossier:
            try:
                dossier_id = self.database.add_dossier(action.dossier)
            except (ValueError, sqlite3.IntegrityError) as exc:
                message = "That dossier number already exists." if isinstance(exc, sqlite3.IntegrityError) else str(exc)
                self.status_var.set(f"No dossier added: {message}")
                messagebox.showerror("Cannot add dossier", message, parent=self)
                return
            self.command_var.set("")
            self.reveal_dossier(
                dossier_id,
                f"Added dossier {action.dossier.dossier_no}. It is selected in the list.",
            )
        elif action.kind in {"complete", "remind"}:
            dossier = self.database.find_by_number(action.dossier_no)
            if not dossier:
                messagebox.showwarning("Dossier not found", f"No dossier matches {action.dossier_no}.", parent=self)
                return
            if action.kind == "complete":
                if messagebox.askyesno("Complete dossier", f"Mark {dossier.dossier_no} as completed?", parent=self):
                    self.database.mark_complete(dossier.id, True)
            else:
                dossier.alert_time = action.value
                self.database.update_dossier(dossier)
            self.command_var.set("")
            self.refresh()

    def listen_command(self) -> None:
        self.status_var.set("Listening for one offline voice command…")
        def worker() -> None:
            try:
                recognized = recognize_once()
                self.after(0, lambda: self._voice_ready(recognized))
            except Exception as exc:
                self.after(0, lambda: self._voice_error(str(exc)))
        threading.Thread(target=worker, daemon=True).start()

    def _voice_ready(self, recognized: str) -> None:
        self.command_var.set(recognized)
        self.status_var.set(f"Heard: {recognized}")
        self.run_command()

    def _voice_error(self, error: str) -> None:
        self.status_var.set("Voice command was not recognized.")
        messagebox.showwarning(
            "Voice unavailable",
            f"{error}\n\nVoice uses the Windows offline speech language installed on this computer. You can type the same command instead.",
            parent=self,
        )

    def play_alert_sound(self) -> None:
        if self.database.get_setting("sound_enabled") != "1":
            return
        try:
            import winsound
            for frequency, duration in ((880, 180), (1100, 220), (880, 180)):
                winsound.Beep(frequency, duration)
        except Exception:
            self.bell()

    def speak_reminder(self, reminder: dict) -> None:
        if self.database.get_setting("speech_enabled") != "1":
            return
        message = reminder_message(
            reminder.get("examiner", ""),
            reminder.get("dossier_no", ""),
            int(reminder.get("lead_days", 0)),
        )

        def worker() -> None:
            try:
                speak_text(message)
            except Exception:
                # The visual reminder and beep remain reliable if the OS has no
                # compatible local voice installed.
                pass

        threading.Thread(target=worker, daemon=True).start()

    def check_reminders(self) -> None:
        if self.reminder_window and self.reminder_window.winfo_exists():
            return
        due = self.database.due_reminders()
        if due:
            self.show_window()
            self.reminder_window = ReminderWindow(self, due, self._reminders_done)

    def _reminders_done(self) -> None:
        self.reminder_window = None
        self.refresh()

    def _reminder_tick(self) -> None:
        self.check_reminders()
        self.after(30_000, self._reminder_tick)

    def tray_notify(self, title: str, message: str) -> None:
        self.tray.notify(title, message)

    def show_window(self) -> None:
        self.deiconify()
        self.state("normal")
        self.lift()
        self.focus_force()

    def _on_close(self) -> None:
        if self.database.get_setting("minimize_to_tray") == "1" and self.tray.available:
            self.withdraw()
            if not self._hidden_hint_shown:
                self.tray.notify("Kristiee's Dossier Desk is still running", "Deadline reminders remain active in the notification area.")
                self._hidden_hint_shown = True
        else:
            self.quit_app()

    def quit_app(self) -> None:
        if hasattr(self, "tray"):
            self.tray.stop()
        self.database.close()
        self.destroy()


def run(minimized: bool = False, database_path: str | None = None) -> None:
    app = DossierDeskApp(Database(database_path) if database_path else None, minimized=minimized)
    app.mainloop()
