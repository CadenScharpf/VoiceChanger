"""Run 'python setup_dev.py' with 64-bit CPython 3.12 on Windows.

Sets up the developer environment and shared inference assets. No elevation,
driver changes, user voice downloads, microphone capture or Discord access.
"""

import hashlib
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import zipfile

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
BASE = (
    "https://huggingface.co/TigreGotico/voiceclonnx-rvc/resolve/"
    "7b37aff13712bad07640a3ea22e8d07c1f6ffa9d/"
)
MODELS = {
    "contentvec_768l12.onnx": "cbddd8fa9352b3128df6359e2e3da6be0f9072e768e51e3efc3004e5030ea97f",
    "contentvec_768l12_q8.onnx": "23d4914b29779cd68af19191405423e82ec978fafe9c12227df23d3ebe04d421",
    "rmvpe.onnx": "5370e71ac80af8b4b7c793d27efd51fd8bf962de3a7ede0766dac0befa3660fd",
}
READER_URL = "https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip"
READER_HASH = "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3"


def verify(path, expected):
    with path.open("rb") as src:
        actual = hashlib.file_digest(src, "sha256").hexdigest()
    if actual != expected:
        raise SystemExit(f"SHA-256 mismatch for {path}. Check the file before retrying.")


def fetch(url, dest, expected):
    print(f"Checking {dest.name}", flush=True)
    if dest.exists():
        verify(dest, expected)
        return
    with TemporaryDirectory(prefix=".fetch-", dir=dest.parent) as tmp:
        part = Path(tmp) / dest.name
        curl = Path(os.environ["SystemRoot"]) / "System32" / "curl.exe"
        subprocess.run(
            [
                str(curl),
                "--disable",
                "--fail",
                "--location",
                "--proto",
                "=https",
                "--proto-redir",
                "=https",
                "--retry",
                "3",
                "--connect-timeout",
                "30",
                "--output",
                str(part),
                url,
            ],
            check=True,
        )
        verify(part, expected)
        part.rename(dest)


def setup_reader():
    archive = ROOT / "work" / "python.zip"
    archive.parent.mkdir(exist_ok=True)
    fetch(READER_URL, archive, READER_HASH)
    dest = ASSETS / "reader"
    with zipfile.ZipFile(archive) as z:
        if not dest.exists():
            with TemporaryDirectory(prefix=".fetch-", dir=ASSETS) as tmp:
                extracted = Path(tmp) / "reader"
                z.extractall(extracted)
                extracted.rename(dest)
            return
        # sandbox.execute copies this entire runtime. Reject unexpected files too.
        expected = {i.filename for i in z.infolist() if not i.is_dir()}
        actual = {p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file()}
        if dest.is_symlink() or dest.is_junction() or expected != actual:
            raise SystemExit(f"Unexpected contents in {dest}. Move it aside and rerun setup.")
        for name in expected:
            if (dest / name).read_bytes() != z.read(name):
                raise SystemExit(f"Changed reader component {name}. Move {dest} aside and rerun setup.")


def main():
    if sys.platform != "win32" or sys.version_info[:2] != (3, 12) or sys.maxsize < 2**32:
        raise SystemExit("Run setup with Windows x64 Python 3.12.")
    if not PYTHON.exists():
        subprocess.run([sys.executable, "-I", "-m", "venv", str(ROOT / ".venv")], check=True)
    subprocess.run(
        [
            str(PYTHON),
            "-I",
            "-c",
            "import sys, sysconfig\n"
            "if sys.version_info[:2] != (3,12) or sysconfig.get_platform() != 'win-amd64':\n"
            "    sys.exit('The project environment must be Windows x64 Python 3.12.')",
        ],
        check=True,
    )
    pip = [str(PYTHON), "-I", "-m", "pip", "--isolated", "--disable-pip-version-check"]
    subprocess.run(
        pip
        + ["install", "--require-hashes", "--only-binary=:all:", "-r", str(ROOT / "requirements.txt")],
        check=True,
    )
    subprocess.run(pip + ["check"], check=True)
    ASSETS.mkdir(exist_ok=True)
    setup_reader()
    for name, digest in MODELS.items():
        fetch(BASE + name, ASSETS / name, digest)
    print(f"Developer setup complete. Use {PYTHON} to run the app.")


if __name__ == "__main__":
    main()
