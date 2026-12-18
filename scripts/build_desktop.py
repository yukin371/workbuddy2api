"""Reproducible Windows x64 onedir (zipped) packaging; never includes .env, logs or account data."""
from __future__ import annotations

import hashlib
import argparse
import json
import os
import platform
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dist-dir", default="dist", help="Output folder; useful while an older EXE is running")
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


if __name__ == "__main__":
    main()
