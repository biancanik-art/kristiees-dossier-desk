# Kristiee's Dossier Desk

An offline desktop register for document deadlines. It imports existing Excel or text lists, keeps dossier information in a local database, and alerts the assigned examiner before papers are due.

Repository slug: `kristiees-dossier-desk`

## Quick start

### Windows

1. Open the latest GitHub release and download the Windows ZIP.
2. Extract the ZIP, then double-click `KristieesDossierDesk.exe`.
3. Select **Add dossier**, or select **Import** to load an existing list.
4. Open **Settings**, enable **Start Kristiee's Dossier Desk when I sign in to Windows**, and select **Save settings**.
5. Leave the app running in the notification area so deadline alerts remain active.

The release is self-contained and does not require Python or an internet connection. Personal builds are not digitally code-signed, so Windows may display **Unknown publisher** or a SmartScreen warning on first launch.

### macOS

1. Download and extract the macOS ZIP from the latest GitHub release.
2. Move `KristieesDossierDesk.app` to **Applications**.
3. On first launch, right-click the app and choose **Open** because the community build is not notarized.

### Linux

1. Download and extract the Linux archive from the latest GitHub release.
2. Run `chmod +x KristieesDossierDesk`.
3. Start it with `./KristieesDossierDesk`.

Install `espeak-ng` if you want spoken reminders on Linux. A desktop notification-area implementation such as AppIndicator may be required for tray behavior on some distributions.

## What it records

- Automatically generated row number
- Dossier number
- Issuing organization
- Short summary
- Expiry date
- Examiner or owner
- Alert time
- Reminder days
- Open or completed status

New dossiers alert 7 and 3 days before expiry by default. Each dossier can use a different time and schedule—for example, `14,7,3,1,0` also speaks and beeps on the expiry date.

## Spoken alerts

Alerts say the examiner's name and deadline aloud. For example:

> Paul, you have a dossier due today. Dossier number DS-104.

Spoken alerts use only the operating system's local text-to-speech engine:

- Windows: Windows System.Speech
- macOS: the built-in `say` voice
- Linux: `espeak-ng`, `espeak`, or `spd-say`

The **Speak** command-input button uses Windows' installed offline speech-recognition language. Typed commands work on every operating system.

## Offline commands

The command box uses a deterministic local parser rather than a cloud AI. Examples:

- `add dossier DS-104 from City Hall expires 2026-08-15 summary Building permit review examiner Ana`
- `show overdue`
- `show due in 14 days`
- `mark DS-104 complete`
- `remind DS-104 at 14:30`

Running a complete `add dossier ...` command saves the dossier immediately, switches the list to **All**, and selects the new row. Use the green **Add dossier** button when you prefer to fill in and review a form before saving.

English commands and a small set of Romanian command words and spreadsheet headings are recognized.

## Import and export

Supported imports: `.xlsx`, `.xlsm`, legacy `.xls`, `.csv`, `.tsv`, and delimiter-separated `.txt`.

Recommended headings:

`Dossier number | Issued by | Short summary | Expiry date | Examiner | Alert time | Reminder days | Status`

Use **Template** in the app for a prepared Excel sheet. Dates may use `YYYY-MM-DD`, `DD.MM.YYYY`, or `DD/MM/YYYY`. Matching dossier numbers can be updated or skipped during import.

## Reminder behavior and limitations

The application checks locally every 30 seconds. A due reminder beeps, speaks the examiner's name, displays the dossier, and can be acknowledged or snoozed for 10 minutes. Unacknowledged reminders return after 15 minutes.

The computer must be awake and the application must be running when an alert is due. A completely offline program cannot notify an examiner on another computer or phone; that would require an explicitly networked edition.

## Privacy and local data

No dossier data, speech, telemetry, or usage information is uploaded.

- Windows: `%LOCALAPPDATA%\DossierDesk\dossiers.db`
- macOS: `~/Library/Application Support/KristieesDossierDesk/dossiers.db`
- Linux: `${XDG_DATA_HOME:-~/.local/share}/KristieesDossierDesk/dossiers.db`

Close the app before copying the SQLite database as a backup. Excel exports provide an additional human-readable backup.

## Building and releases

Run the test suite:

```sh
python -m unittest discover -s tests -v
```

Install build dependencies and create a release package for the current operating system:

```sh
python -m pip install -r requirements-build.txt
python scripts/build_release.py
```

The GitHub Actions release workflow builds and tests separately on Windows, macOS, and Linux. Pushing a semantic tag such as `v0.2.0` creates a GitHub release with all three native packages and SHA-256 checksums.

## License

Copyright 2026 `biancanik-art`.

Licensed under the [Apache License 2.0](LICENSE).
