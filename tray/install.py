"""Build the Windows tray host locally from a WSL checkout, then run tests or install."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

HERE = Path(__file__).resolve().parent
UNIT = "wslg-tray.service"


def local_app_data():
    # Ask Windows for its known folder, including redirected user profiles.
    query = ("[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false);"
             "[Environment]::GetFolderPath([Environment+SpecialFolder]::LocalApplicationData)")
    folder = subprocess.check_output(["powershell.exe", "-NoProfile", "-NonInteractive",
                                      "-Command", query], encoding="utf-8").strip()
    path = Path(subprocess.check_output(["wslpath", "-u", folder], encoding="utf-8").strip())
    if not path.is_absolute() or not path.is_dir():
        raise RuntimeError("Windows LocalAppData is unavailable")
    return path


def build(directory, test):
    for name in ("Shell.cs", "Program.cs", "Toasts.cs", "Hotkeys.cs", "RemoteFocus.cs", "WSLgTray.csproj"):
        shutil.copyfile(HERE / "windows" / name, directory / name)
    options = []
    if test:
        shutil.copyfile(HERE / "tests/TraySmoke.cs", directory / "TraySmoke.cs")
        options = ["-p:OutputType=Exe", "-p:StartupObject=TraySmoke"]
    # Restore the Windows SDK reference pack and notification package from NuGet.
    subprocess.run(["dotnet.exe", "publish", "WSLgTray.csproj", "-c", "Release",
                    "-o", "dist", "--no-self-contained", "-p:RestoreSources=https://api.nuget.org/v3/index.json",
                    "-p:UseSharedCompilation=false", *options], cwd=directory, check=True)
    return directory / "dist"


def smoke(directory):
    out = subprocess.check_output(["dotnet.exe", "WSLgTray.dll"], cwd=directory, timeout=20)
    events = [json.loads(line) for line in out.splitlines()]
    expected = ["shown", "activate", "secondary", "menu", "click", "done"]
    if [e["op"] for e in events] != expected or events[4]["id"] != 42:
        raise RuntimeError("Unexpected Windows notification area callbacks")
    print("PASS Windows icon, activation, menu, nested click and cleanup")


def build_helper(target):
    subprocess.run(["cc", "-std=c11", "-O2", "-Wall", "-Wextra",
                    HERE / "linux/x11-shortcuts.c", "-o", target, "-lX11", "-l:libXtst.so.6"],
                   check=True)


def install(output, dest, helper):
    dest.mkdir(exist_ok=True)
    ctl = ["systemctl", "--user"]
    active = subprocess.run([*ctl, "is-active", "--quiet", UNIT]).returncode == 0
    if active:
        subprocess.run([*ctl, "stop", UNIT], check=True)
    try:
        for source in output.iterdir():
            if not source.is_file() or not source.name.endswith((".dll", ".exe", ".json", ".pdb")):
                continue
            # Interop can return just before the previous process releases its EXE.
            for attempt in range(20):
                try:
                    source.replace(dest / source.name)
                    break
                except PermissionError:
                    if attempt == 19:
                        raise
                    time.sleep(0.15)
        subprocess.run(["bash", HERE / "linux/install.sh", dest / "WSLgTray.exe", helper], check=True)
    finally:
        if active:
            subprocess.run([*ctl, "start", UNIT], check=True)
    subprocess.run([*ctl, "is-active", UNIT], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test", action="store_true", help="Run Windows smoke tests only")
    args = parser.parse_args()
    if not os.getenv("WSL_DISTRO_NAME"):
        parser.error("Run inside the target WSL distribution")
    folder = local_app_data()
    with tempfile.TemporaryDirectory(dir=folder, prefix="WSLgTray-build-") as tmp, \
            tempfile.TemporaryDirectory() as staging:
        helper = Path(staging) / "x11-shortcuts"
        build_helper(helper)
        output = build(Path(tmp), args.test)
        if args.test:
            smoke(output)
        else:
            install(output, folder / "WSLgTray", helper)


if __name__ == "__main__":
    main()
