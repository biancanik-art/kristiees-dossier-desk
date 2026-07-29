from __future__ import annotations

import base64
import shutil
import subprocess
import sys


def recognize_once(timeout_seconds: int = 8) -> str:
    """Use Windows' installed offline speech recognizer for one utterance."""
    script = rf"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$recognizers = [System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers()
if ($recognizers.Count -eq 0) {{ throw 'No Windows offline speech language is installed.' }}
$engine = New-Object System.Speech.Recognition.SpeechRecognitionEngine($recognizers[0])
$engine.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))
$engine.SetInputToDefaultAudioDevice()
$result = $engine.Recognize([TimeSpan]::FromSeconds({int(timeout_seconds)}))
if ($null -eq $result) {{ throw 'No speech was recognized. Try again and speak after pressing the button.' }}
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$result.Text
"""
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    startupinfo = subprocess.STARTUPINFO()
    startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    process = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_seconds + 7,
        startupinfo=startupinfo,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if process.returncode:
        error = process.stderr.strip() or process.stdout.strip() or "Voice recognition failed."
        raise RuntimeError(error.splitlines()[0])
    text = process.stdout.strip()
    if not text:
        raise RuntimeError("No speech was recognized.")
    return text


def reminder_message(examiner: str, dossier_no: str, lead_days: int) -> str:
    name = examiner.strip() or "Examiner"
    if lead_days == 0:
        timing = "due today"
    elif lead_days == 1:
        timing = "due tomorrow"
    else:
        timing = f"due in {lead_days} days"
    return f"{name}, you have a dossier {timing}. Dossier number {dossier_no}."


def speak_text(text: str, timeout_seconds: int = 30) -> None:
    """Speak locally using the operating system's offline text-to-speech engine."""
    if sys.platform == "win32":
        encoded_text = base64.b64encode(text.encode("utf-8")).decode("ascii")
        script = rf"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$text = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{encoded_text}'))
$speaker = New-Object System.Speech.Synthesis.SpeechSynthesizer
$speaker.Speak($text)
"""
        encoded_script = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        process = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded_script],
            capture_output=True,
            timeout=timeout_seconds,
            startupinfo=startupinfo,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    elif sys.platform == "darwin":
        process = subprocess.run(["say", text], capture_output=True, timeout=timeout_seconds)
    else:
        engine = shutil.which("espeak-ng") or shutil.which("espeak") or shutil.which("spd-say")
        if not engine:
            raise RuntimeError("No offline speech engine was found (install espeak-ng or speech-dispatcher).")
        process = subprocess.run([engine, text], capture_output=True, timeout=timeout_seconds)
    if process.returncode:
        error = process.stderr.decode(errors="replace").strip() if isinstance(process.stderr, bytes) else process.stderr.strip()
        raise RuntimeError(error or "Offline speech synthesis failed.")
