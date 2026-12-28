# Build the fixed-name entry as a tiny separate onedir payload.
from pathlib import Path
import json
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

root = Path(SPECPATH).parent
version = json.loads((root / 'desktop/version.json').read_text(encoding='utf-8'))['version']
name = 'WorkBuddy2API'
a = Analysis([str(root / 'desktop/stable_entry.py')], pathex=[str(root)], binaries=[], datas=[],
             hiddenimports=[], excludes=['tkinter', 'PyQt5', 'PyQt6', 'PySide2', 'PySide6'],
             noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name=name, debug=False,
          bootloader_ignore_signals=False, strip=False, upx=False, console=False,
          icon=str(root / 'desktop/assets/app.ico'), version=str(root / 'build/version-resource.txt'))
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name=name)
