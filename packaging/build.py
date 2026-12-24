"""Build the Windows x64 offline installer. Run with the project's CPython 3.12."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
from setup_dev import MODELS, READER_HASH, READER_URL, fetch, verify

WORK = ROOT / "work" / "package"
DIST = ROOT / "dist"
STAGE = WORK / "stage"
BASE = WORK / "base.zip"
LOCK = ROOT / "requirements.txt"
DRIVER = ROOT / "work" / "VBCABLE_Driver_Pack46.zip"
DRIVER_HASH = "bc44e8974191a5a2427d6c979e2dab08dbb09925f3f435dfa2f0ba3e45b6eb90"
DRIVER_URL = "https://download.vb-audio.com/Download_CABLE/VBCABLE_Driver_Pack46.zip"
CSC = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
RUNTIME_CONFIG = "python312.zip\n.\nLib\\site-packages\n..\n"


def checksum(file):
    with file.open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest()


def require_signature(path, publisher):
    command = (
        "$signature=Get-AuthenticodeSignature -LiteralPath $env:VC_SIGNED_PATH\n"
        "if ($signature.Status -ne 'Valid' -or !$signature.SignerCertificate.Subject."
        "Contains($env:VC_PUBLISHER)) {throw 'Unexpected Authenticode signature'}"
    )
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0"
    subprocess.run([str(powershell / "powershell.exe"),
                    "-NoProfile", "-NonInteractive", "-Command", command], check=True,
                   env={**os.environ, "PSMODULEPATH":str(powershell/"Modules"),
                        "VC_SIGNED_PATH": str(path), "VC_PUBLISHER": publisher})


def wheels():
    """Use only exact bytes covered by the lock. Reuse cached pip wheels when possible."""
    expected = {line.split("--hash=sha256:")[1].strip(): line.split()[0]
                for line in LOCK.read_text("utf8").splitlines() if "--hash=sha256:" in line}
    if not any(name.startswith("soundfile==") for name in expected.values()):
        raise SystemExit("soundfile must be pinned in requirements.txt")
    found = {}

    def consider(file):
        with file.open("rb") as f:
            if f.read(2) != b"PK":
                return
        digest = checksum(file)
        if digest in expected:
            found[digest] = file

    folder = WORK / "wheels"
    for file in folder.glob("*.whl"):
        consider(file)
    cache = Path(os.environ["LOCALAPPDATA"]) / "pip/cache/http-v2"
    if len(found) != len(expected):
        for file in cache.rglob("*.body"):
            consider(file)
    if len(found) != len(expected):
        subprocess.run([sys.executable, "-I", "-m", "pip", "--isolated", "download", "-r", str(LOCK),
                        "--require-hashes", "--only-binary=:all:", "--dest", str(folder)], check=True)
        for file in folder.glob("*.whl"):
            consider(file)
    missing = [expected[key] for key in expected.keys() - found.keys()]
    if missing:
        raise SystemExit(f"Missing locked wheels: {missing}")
    for digest in expected:
        yield expected[digest], found[digest]


def build_base():
    print("Verifying shared assets and vendor packages", flush=True)
    python_zip = ROOT / "work" / "python.zip"
    fetch(READER_URL, python_zip, READER_HASH)
    fetch(DRIVER_URL, DRIVER, DRIVER_HASH)
    for name, digest in MODELS.items():
        verify(ROOT / "assets" / name, digest)
    with zipfile.ZipFile(DRIVER) as driver:
        setup = Path(driver.extract("VBCABLE_Setup_x64.exe", WORK / "driver-check"))
        require_signature(setup, "BUREL VINCENT")
    target = BASE.with_suffix(".partial")
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as out:
        with zipfile.ZipFile(python_zip) as py:
            for member in py.namelist():
                data = py.read(member)
                out.writestr("assets/reader/" + member, data)
                if member != "python312._pth":
                    out.writestr("runtime/" + member, data)
            out.writestr("runtime/python312._pth", RUNTIME_CONFIG)
        for title, file in wheels():
            print("Staging", title, flush=True)
            with zipfile.ZipFile(file) as wheel:
                for item in wheel.infolist():
                    name = item.filename
                    if (item.is_dir() or name.endswith((".lib", ".pdb", ".pyc", ".whl"))
                            or name.startswith(("torch/include/", "torch/share/", "distutils-precedence.pth"))):
                        continue
                    if ".data/data/" in name:
                        name = name.split(".data/data/")[-1]
                    data = wheel.read(item)
                    out.writestr("runtime/Lib/site-packages/" + name, data)
                    # Native dependencies of torch and DirectML load before Qt in the spawned worker.
                    if re.fullmatch(r"PySide6/(?:msvcp|concrt|vccorlib|vcomp|vcamp)140[^/]*\.dll",name):
                        out.writestr("runtime/" + Path(name).name, data)
        for name in MODELS:
            out.write(ROOT / "assets" / name, "assets/" + name)
        out.write(DRIVER, "driver/" + DRIVER.name, compress_type=zipfile.ZIP_STORED)
        out.write(LOCK, "notices/requirements.txt")
    target.replace(BASE)
    (WORK / "base.json").write_text(json.dumps({"lock": checksum(LOCK), "base": checksum(BASE)}))


def refresh_base():
    stamp = json.loads((WORK / "base.json").read_text())
    if checksum(LOCK) != stamp["lock"] or checksum(BASE) != stamp["base"]:
        raise SystemExit("Build inputs changed. Rerun without --refresh.")


def sources():
    yield ROOT / "app.py", "app.py"
    for voice in ("robot", "natural", "radio", "helium", "deep", "high", "echo",
                  "demonic", "megaphone", "soundboard"):
        artwork = ROOT / "assets/art" / (voice + ".webp")
        if not artwork.is_file() or artwork.is_symlink():
            raise ValueError(f"Missing artwork for {voice}")
        yield artwork, artwork.relative_to(ROOT).as_posix()
    for pad in ("Applause", "Buzzer", "Spring"):
        data = ROOT / "assets/pads" / (pad + ".wav")
        if not data.is_file() or data.is_symlink():
            raise ValueError(f"Missing starter pad {pad}")
        yield data, data.relative_to(ROOT).as_posix()
    icon = ROOT / "assets/VoiceChanger.ico"
    if icon.is_file():
        yield icon, "assets/VoiceChanger.ico"
    for pkg in ("infer", "voicechanger"):
        for file in sorted((ROOT / pkg).rglob("*.py")):
            if not file.is_symlink() and "__pycache__" not in file.parts:
                yield file, file.relative_to(ROOT).as_posix()
    yield ROOT / "infer/LICENSE", "notices/RVC-LICENSE.txt"
    yield HERE / "INSTALL.md", "INSTALL.md"


def check_package(z):
    paths = {f.filename.casefold() for f in z.infolist()}
    if len(paths) != len(z.infolist()):
        raise ValueError("Duplicate entries")
    for name in paths:
        if (".." in name.split("/") or ":" in name or "\\" in name or name.startswith("/")
                or any(x in name.split("/") for x in (".local", ".venv", "work", "voices", "__pycache__"))
                or "miku" in name or name.endswith((".safetensors", ".index", ".pth", ".pyc", ".log"))):
            raise ValueError(f"Unexpected entry {name}")
    required = ("app.py", "assets/reader/python.exe", "runtime/pythonw.exe", "voicechanger/ui.py",
                "runtime/lib/site-packages/soundfile.py", "driver/" + DRIVER.name.lower())
    for path in required:
        assert path in paths, path
    assert any("_soundfile_data/" in p and p.endswith("dll") for p in paths)
    assert hashlib.sha256(z.read("driver/" + DRIVER.name)).hexdigest() == DRIVER_HASH
    print(f"Package audit passed. {len(paths):,} files, {sum(x.file_size for x in z.infolist())/1e9:.2f} GB installed.",flush=True)


def package():
    payload = WORK / "payload.zip"
    shutil.copyfile(BASE, payload)
    with zipfile.ZipFile(payload, "a", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
        for src, name in sources():
            z.write(src, name)
        check_package(z)
    return payload


def compile_installer(payload, skip_smoke):
    require_signature(CSC, "Microsoft")
    stub = WORK / "Setup.exe"
    constants = WORK / "Generated.cs"
    constants.write_text(
        'internal static class Package {\n'
        f'    internal const long Size = {payload.stat().st_size}L;\n'
        f'    internal const string Digest = "{checksum(payload)}";\n'
        f'    internal const string Driver = "{DRIVER_HASH}";\n'
        '}\n')
    icon = ROOT / "assets/VoiceChanger.ico"
    subprocess.run([str(CSC), "/nologo", "/optimize+", "/target:winexe", "/platform:x64",
                    *(["/win32icon:" + str(icon)] if icon.is_file() else []),
                    "/r:System.Windows.Forms.dll", "/r:System.Drawing.dll", "/r:System.IO.Compression.dll",
                    "/r:System.IO.Compression.FileSystem.dll", "/r:Microsoft.CSharp.dll",
                    "/win32manifest:" + str(HERE / "setup.manifest"),
                    "/out:" + str(stub), str(HERE / "Setup.cs"), str(constants)], cwd=WORK, check=True)
    final = DIST / "VoiceChanger-Setup.exe"
    exe = WORK / "VoiceChanger-Setup.exe"
    with exe.open("wb") as out:
        for source in (stub, payload):
            with source.open("rb") as stream:
                shutil.copyfileobj(stream, out, length=1024**2)
    subprocess.run([str(exe), "/verify"], cwd=WORK, check=True, timeout=150)
    if not skip_smoke:
        smoke(exe)
    exe.replace(final)
    final.with_suffix(".sha256").write_text(checksum(final) + "  " + final.name + "\n")
    print(f"Built {final} ({final.stat().st_size / 1e6:.1f} MB)",flush=True)


def smoke(exe):
    # A fresh staging directory prevents tests or previous settings from leaking into a build.
    with tempfile.TemporaryDirectory(dir=WORK, prefix="runtime-") as folder:
        test = WORK / "SmokeExtract.exe"
        subprocess.run([str(CSC),"/nologo","/target:exe","/platform:x64","/out:"+str(test),
                        str(HERE / "SmokeExtract.cs")], cwd=WORK, check=True)
        folder = Path(folder) / "Test User" / "VoiceChanger"
        subprocess.run([str(test), str(exe), str(folder)], cwd=WORK, check=True, timeout=300)
        cmd = [str(Path(folder) / "runtime/python.exe"), "-B", str(HERE / "smoke.py")]
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONDONTWRITEBYTECODE="1",
                   PATH=os.environ["SystemRoot"] + r"\System32;" + os.environ["SystemRoot"])
        subprocess.run(cmd, cwd=folder, env=env, check=True, timeout=180)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--refresh", action="store_true", help="Reuse the checked base and repack current app code")
    parser.add_argument("--base-only", action="store_true", help="Stage the base archive alone")
    parser.add_argument("--skip-smoke", action="store_true", help="Skip the runtime test when only app code changed")
    args = parser.parse_args()
    WORK.mkdir(parents=True, exist_ok=True)
    DIST.mkdir(exist_ok=True)
    if args.refresh:
        refresh_base()
    else:
        build_base()
    if not args.base_only:
        archive = package()
        compile_installer(archive, args.skip_smoke)
