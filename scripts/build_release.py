from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
APP_NAME = "KristieesDossierDesk"
DISPLAY_NAME = "Kristiee's Dossier Desk"


def current_platform() -> str:
    if sys.platform == "win32":
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    return "linux"


def clean_directory(path: Path) -> None:
    resolved_root = ROOT.resolve()
    resolved_path = path.resolve()
    if resolved_path == resolved_root or resolved_root not in resolved_path.parents:
        raise RuntimeError(f"Refusing to clean unexpected path: {resolved_path}")
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True, exist_ok=True)


def project_version() -> str:
    namespace: dict[str, str] = {}
    exec((ROOT / "dossierdesk" / "__init__.py").read_text(encoding="utf-8"), namespace)
    return namespace["__version__"]


def run_pyinstaller(target: str, dist_dir: Path, work_dir: Path) -> Path:
    work_dir.mkdir(parents=True, exist_ok=True)
    data_separator = os.pathsep
    template = ROOT / "assets" / "Dossier_Import_Template.xlsx"
    icon = ROOT / "assets" / "DossierDesk.ico"
    command = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        "--name",
        APP_NAME,
        "--distpath",
        str(dist_dir),
        "--workpath",
        str(work_dir),
        "--specpath",
        str(work_dir),
        "--add-data",
        f"{template}{data_separator}assets",
        "--add-data",
        f"{icon}{data_separator}assets",
    ]
    if target in {"windows", "linux"}:
        command.append("--onefile")
    else:
        command.append("--onedir")

    if target == "windows":
        command.extend(["--icon", str(icon), "--hidden-import", "pystray._win32"])
    elif target == "macos":
        from PIL import Image

        mac_icon = work_dir / "KristieesDossierDesk.icns"
        Image.open(icon).save(mac_icon, format="ICNS")
        command.extend(["--icon", str(mac_icon)])

    command.append(str(ROOT / "main.py"))
    subprocess.run(command, cwd=ROOT, check=True)

    if target == "windows":
        return dist_dir / f"{APP_NAME}.exe"
    if target == "macos":
        return dist_dir / f"{APP_NAME}.app"
    return dist_dir / APP_NAME


def copy_common_files(destination: Path) -> None:
    shutil.copy2(ROOT / "README.md", destination / "README.md")
    shutil.copy2(ROOT / "LICENSE", destination / "LICENSE")
    shutil.copy2(
        ROOT / "assets" / "Dossier_Import_Template.xlsx",
        destination / "Dossier_Import_Template.xlsx",
    )


def make_archive(target: str, built_app: Path, release_dir: Path, version: str) -> Path:
    label = {"windows": "Windows-x64", "macos": "macOS", "linux": "Linux-x64"}[target]
    base_name = f"Kristiees-Dossier-Desk-v{version}-{label}"
    staging = release_dir / APP_NAME
    staging.mkdir(parents=True, exist_ok=True)
    copy_common_files(staging)

    if target == "windows":
        shutil.copy2(built_app, staging / built_app.name)
        archive = release_dir / f"{base_name}.zip"
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as handle:
            for path in staging.rglob("*"):
                if path.is_file():
                    handle.write(path, Path(APP_NAME) / path.relative_to(staging))
        return archive

    if target == "linux":
        executable = staging / APP_NAME
        shutil.copy2(built_app, executable)
        executable.chmod(0o755)
        archive = release_dir / f"{base_name}.tar.gz"
        with tarfile.open(archive, "w:gz") as handle:
            handle.add(staging, arcname=APP_NAME)
        return archive

    shutil.copytree(built_app, staging / built_app.name, symlinks=True)
    archive = release_dir / f"{base_name}.zip"
    # ditto preserves macOS bundle metadata and symlinks.
    subprocess.run(
        ["ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", str(staging), str(archive)],
        check=True,
    )
    return archive


def main() -> None:
    parser = argparse.ArgumentParser(description=f"Build {DISPLAY_NAME} for one operating system")
    parser.add_argument("--platform", choices=["windows", "macos", "linux"], default=current_platform())
    parser.add_argument("--version", default=project_version())
    args = parser.parse_args()
    version = args.version.removeprefix("v")

    build_root = ROOT / "build" / args.platform
    dist_dir = build_root / "dist"
    work_dir = build_root / "pyinstaller"
    release_dir = ROOT / "release"
    clean_directory(build_root)
    release_dir.mkdir(parents=True, exist_ok=True)

    built_app = run_pyinstaller(args.platform, dist_dir, work_dir)
    if not built_app.exists():
        raise RuntimeError(f"Expected build output was not created: {built_app}")
    archive = make_archive(args.platform, built_app, release_dir, version)
    print(archive)


if __name__ == "__main__":
    main()
