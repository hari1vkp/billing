"""Build a platform-specific onedir API runtime with offline OCR resources."""
from pathlib import Path
import os
import subprocess
import sys

root = Path(__file__).resolve().parents[1]
ocr = Path(os.environ.get("BILLFLOW_OCR_DIR", "/usr/bin"))
tessdata = Path(os.environ.get("BILLFLOW_TESSDATA_DIR", "/usr/share/tesseract-ocr/5/tessdata"))
exe = ".exe" if os.name == "nt" else ""
for name in ("tesseract", "pdftotext"):
    if not (ocr / (name + exe)).is_file():
        raise SystemExit("Offline OCR tools missing: set BILLFLOW_OCR_DIR to the folder containing tesseract and pdftotext (and Windows DLLs).")
if not (tessdata / "eng.traineddata").is_file():
    raise SystemExit("Set BILLFLOW_TESSDATA_DIR to the Tesseract language-data directory.")
command = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir", "--name", "billflow-api",
           "--distpath", str(root / "desktop-runtime"), "--workpath", str(root / "build/python"), "--specpath", str(root / "build"),
           "--paths", str(root / "backend"), "--collect-submodules", "app", "--collect-submodules", "uvicorn",
           "--collect-submodules", "reportlab", "--hidden-import", "sqlalchemy.dialects.sqlite",
           "--copy-metadata", "email-validator", "--exclude-module", "psycopg2",
           "--exclude-module", "uvloop", "--exclude-module", "httptools",
           "--add-data", f"{tessdata / 'eng.traineddata'}{os.pathsep}tessdata"]
for name in ("tesseract", "pdftotext"):
    command += ["--add-binary", f"{ocr / (name + exe)}{os.pathsep}ocr"]
if os.name == "nt":
    for dll in ocr.glob("*.dll"):
        command += ["--add-binary", f"{dll}{os.pathsep}ocr"]
# Include redistributors' license texts along with their executables.
licenses = Path(os.environ.get("BILLFLOW_OCR_LICENSE_DIR", "/usr/share/doc"))
for package in ("tesseract-ocr", "poppler-utils", "tesseract-ocr-eng"):
    license_path = licenses / package / "copyright"
    if license_path.is_file():
        command += ["--add-data", f"{license_path}{os.pathsep}licenses/{package}"]
command += [str(root / "backend/desktop_entry.py")]
subprocess.run(command, cwd=root, check=True)
assert (root / "desktop-runtime/billflow-api" / ("billflow-api" + exe)).is_file()
