# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for subTrans (onedir, windowed).

    .venv\\Scripts\\python -m PyInstaller subTrans.spec --noconfirm

Output: dist/subTrans/subTrans.exe  (portable folder; config.json is created
next to the exe on first run, defaults.json is bundled read-only.)
"""
from PyInstaller.utils.hooks import collect_submodules

# winsdk registers its modules dynamically, so PyInstaller cannot see them.
hidden = collect_submodules("winsdk")
# rapidocr 通过配置路径动态加载，模型文件由 datas 带进去
hidden += collect_submodules("rapidocr_onnxruntime")
hidden += ["onnxruntime", "yaml", "pyclipper", "shapely"]

datas = [
    ("config/defaults.json", "config"),
    ("assets/subTrans.ico", "assets"),
    # Tesseract 模型（日语/英语/方向检测），约 17 MB
    ("third_party/tessdata", "tessdata"),
    # PP-OCR 模型（日语 rec + 中英 rec + 检测/方向），约 19 MB
    ("third_party/ppocr", "ppocr"),
]

# tesserocr 的 wheel 把 Tesseract/leptonica 及全部依赖 DLL 放在 tesserocr.libs/
try:
    from PyInstaller.utils.hooks import collect_dynamic_libs
    binaries = collect_dynamic_libs("tesserocr")
    binaries += collect_dynamic_libs("tesserocr.libs")
except Exception:
    binaries = []

a = Analysis(
    ["app.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hidden,
    hookspath=[],
    runtime_hooks=[],
    excludes=[
        # never used, but routinely pulled in by numpy/Qt and cost 100+ MB
        "tkinter", "matplotlib", "IPython", "pytest", "pandas", "scipy",
        "notebook", "jupyter", "PyQt5", "PyQt6", "PySide2", "shiboken2",
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="subTrans",
    debug=False,
    strip=False,
    upx=False,
    console=False,          # GUI app; --check writes selfcheck.log instead of stdout
    icon="assets/subTrans.ico",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="subTrans",
)
