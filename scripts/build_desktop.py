"""Reproducible Windows x64 onedir (zipped) packaging; never includes .env, logs or account data."""
from __future__ import annotations

import hashlib
import argparse
import json
import os
import platform
import subprocess
import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def find_makensis() -> Path:
    """Locate NSIS makensis.exe (PATH, MAKENSIS env var, or standard install dirs)."""
    candidates = [os.environ.get("MAKENSIS", ""), "makensis", "makensis.exe",
                  r"C:\Program Files (x86)\NSIS\makensis.exe",
                  r"C:\Program Files\NSIS\makensis.exe"]
    for candidate in candidates:
        if not candidate:
            continue
        path = Path(candidate)
        if path.is_file():
            return path
        found = subprocess.run(["where", candidate], capture_output=True, text=True).stdout.strip().splitlines()
        if found:
            return Path(found[0].strip())
    raise SystemExit("找不到 NSIS makensis.exe；请安装 NSIS 或设置 MAKENSIS 环境变量")


def build_setup(version: str, folder: Path, destination: Path) -> Path:
    """Build the Windows setup EXE from a verified onedir folder."""
    folder = Path(folder).resolve()
    destination = Path(destination).resolve()
    folder_name = folder.name
    entry = folder / "WorkBuddy2API.exe"
    if not entry.is_file():
        raise SystemExit(f"固定入口缺失: {entry}")
    setup = destination / f"{folder_name}-setup.exe"
    setup.unlink(missing_ok=True)
    setup.with_name(setup.name + ".sha256").unlink(missing_ok=True)
    script = ROOT / "desktop" / "installer.nsi"
    from packaging.version import Version
    numeric_version = ".".join(str(part) for part in Version(version).release[:3] + (0,))
    command = [str(find_makensis()),
               f"/DVERSION={version}",
               f"/DVERSION_NUMERIC={numeric_version}",
               f"/DPAYLOAD_DIR={folder}",
               f"/DPAYLOAD_EXE={folder_name}.exe",
               "/DENTRY_EXE=WorkBuddy2API.exe",
               f"/DOUT_FILE={setup}",
               f"/DICON_FILE={ROOT / 'desktop' / 'assets' / 'app.ico'}",
               str(script)]
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if result.returncode != 0 or not setup.is_file():
        raise SystemExit("NSIS 安装器构建失败:\n" + (result.stdout + result.stderr)[-4000:])
    digest = hashlib.sha256(setup.read_bytes()).hexdigest()
    setup.with_name(setup.name + ".sha256").write_text(f"{digest}  {setup.name}\n", encoding="ascii")
    return setup


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dist-dir", default="dist", help="Output folder; useful while an older EXE is running")
    parser.add_argument("--no-installer", action="store_true", help="Skip the NSIS setup EXE")
    args = parser.parse_args()
    destination = (ROOT / args.dist_dir).resolve()
    if sys.platform != "win32" or platform.machine().lower() not in ("amd64", "x86_64"):
        raise SystemExit("Use Windows x64 with a 64-bit Python interpreter")
    if sys.maxsize <= 2**32:
        raise SystemExit("A 64-bit Python interpreter is required")
    subprocess.run([sys.executable, str(ROOT / 'scripts/check_runtime.py')], cwd=ROOT, check=True)
    import resvg_py
    from PIL import Image
    version = json.loads((ROOT / "desktop/version.json").read_text(encoding="utf-8"))["version"]
    import re
    from packaging.version import Version
    if not re.fullmatch(r"\d+\.\d+\.\d+(?:-(?:alpha|beta|rc)\.\d+)?", version):
        raise SystemExit("desktop/version.json must be x.y.z or x.y.z-beta.N for a test build")
    parts = tuple(Version(version).release[:3])
    assets = ROOT / "desktop/assets"
    png = resvg_py.svg_to_bytes(svg_string=(assets / "app.svg").read_text(encoding="utf-8"),
                                width=256, height=256)
    (assets / "app.png").write_bytes(png)
    Image.open(assets / "app.png").save(assets / "app.ico", format="ICO",
                                       sizes=[(16,16), (24,24), (32,32), (48,48), (64,64), (128,128), (256,256)])
    (ROOT / "build").mkdir(exist_ok=True)
    resource = f'''VSVersionInfo(
      ffi=FixedFileInfo(filevers={parts + (0,)}, prodvers={parts + (0,)},
          mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0,0)),
      kids=[StringFileInfo([StringTable('040904B0', [
        StringStruct('CompanyName', 'WorkBuddy2API'),
        StringStruct('FileDescription', 'WorkBuddy2API Desktop'),
        StringStruct('FileVersion', '{version}'),
        StringStruct('ProductName', 'WorkBuddy2API'),
        StringStruct('ProductVersion', '{version}')])]),
        VarFileInfo([VarStruct('Translation', [1033, 1200])])])'''
    (ROOT / "build/version-resource.txt").write_text(resource, encoding="utf-8")
    env = dict(os.environ, PYTHONUTF8="1")
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
                    "--distpath", str(destination),
                    str(ROOT / "desktop/WorkBuddy2API.spec")], cwd=ROOT, env=env, check=True)
    folder_name = f"WorkBuddy2API-{version}-windows-x64"
    folder = destination / folder_name
    executable = folder / f"{folder_name}.exe"
    if not executable.is_file() or not (folder / "_internal").is_dir():
        raise SystemExit(f"onedir 构建产物不完整: {folder}")
    # Build the fixed-name entry separately, then put it beside the versioned
    # EXE in the release folder.  The installer puts this entry at the install
    # root and the versioned payload in _releases.
    entry_dist = ROOT / "build" / "stable-entry-dist"
    entry_exe = entry_dist / "WorkBuddy2API" / "WorkBuddy2API.exe"
    entry_exe.unlink(missing_ok=True)
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
                    "--distpath", str(entry_dist),
                    str(ROOT / "desktop" / "stable_entry.spec")], cwd=ROOT, env=env, check=True)
    if not entry_exe.is_file():
        raise SystemExit(f"固定入口构建产物不完整: {entry_exe}")
    shutil.copy2(entry_exe, folder / "WorkBuddy2API.exe")
    for stale in (destination / f"{folder_name}.exe", destination / f"{folder_name}.exe.sha256"):
        stale.unlink(missing_ok=True)
    archive = destination / f"{folder_name}.zip"
    archive.unlink(missing_ok=True)
    # 先建目录条目再按稳定顺序写文件，解压端就能校验统一根目录。
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as bundle:
        bundle.write(folder, folder_name + "/")
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                bundle.write(path, folder_name + "/" + path.relative_to(folder).as_posix())
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    archive.with_name(archive.name + ".sha256").write_text(f"{digest}  {archive.name}\n", encoding="ascii")
    print(f"Built {archive} ({archive.stat().st_size / 1048576:.1f} MB, {folder_name}/)")
    if not args.no_installer:
        setup = build_setup(version, folder, destination)
        print(f"Built {setup} ({setup.stat().st_size / 1048576:.1f} MB)")


if __name__ == "__main__":
    main()
