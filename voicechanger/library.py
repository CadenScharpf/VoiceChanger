"""Local imports are prepared in staging, checked and committed by rename."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import tempfile

from .sandbox import ROOT, execute
from .runtime import Runtime

HOME = ROOT / ".local"
LIBRARY = HOME / "voices"


def write_json(path, obj):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(obj, indent=2), "utf8")
    temp.replace(path)


def voices():
    return sorted(
        (p for p in LIBRARY.glob("*") if (p / "result.json").is_file()),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )


def metadata(folder):
    return json.loads((folder / "result.json").read_text("utf8"))


def title(name):
    return Path(name).stem.replace("_", " ").removesuffix(" rvc").strip().title()


def copy_file(src, dst, cancelled):
    with src.open("rb") as inp, dst.open("xb") as out:
        while chunk := inp.read(2**20):
            if cancelled():
                raise InterruptedError("Cancelled")
            out.write(chunk)


def install(
    source,
    label="",
    index=True,
    loose=None,
    attach=None,
    choice=None,
    progress=lambda s: None,
    cancelled=lambda: False,
):
    source = Path(source)
    is_zip = source.suffix.lower() == ".zip"
    if not is_zip and source.suffix.lower() != (".index" if attach else ".pth"):
        raise ValueError("Select an RVC ZIP or .pth. Use Attach index for a loose index.")
    if source.stat().st_size > 2 * 1024**3 or (loose and Path(loose).stat().st_size > 1800 * 1024**2):
        raise ValueError("File is above the supported size limit.")
    LIBRARY.mkdir(exist_ok=True, parents=True)
    free = shutil.disk_usage(HOME).free
    if free < source.stat().st_size + (2_000_000_000 if index else 0) + 400_000_000:
        raise ValueError("Free up disk space or skip the index.")
    with tempfile.TemporaryDirectory(dir=HOME) as temp:
        base = Path(temp)
        stage, clean = base / "incoming", base / "ready"
        stage.mkdir()
        clean.mkdir()
        progress("Copying selected files")
        copy_file(source, stage / "input.bin", cancelled)
        if index and loose:
            copy_file(Path(loose), stage / "loose.bin", cancelled)
        options = dict(
            archive=is_zip,
            attach=bool(attach),
            choice=choice,
            index=index,
            original=metadata(attach)["file"] if attach else source.name,
            index_name=Path(loose or source).name,
        )
        write_json(stage / "options.json", options)
        progress("Checking the model in an offline sandbox")
        execute(stage, cancelled)
        result = metadata(stage)
        if result.get("error"):
            raise ValueError(result["error"])
        if "choices" in result:
            return result
        if attach:
            result = {**metadata(attach), **result}
            result.pop("warning", None)
        else:
            result["name"] = (label.strip() or title(result["file"]))[:64]
        if cancelled():
            raise InterruptedError("Cancelled")
        progress("Preparing local voice files")
        if attach:
            copy_file(attach / "voice.safetensors", clean / "voice.safetensors", cancelled)
        else:
            (stage / "voice.safetensors").replace(clean / "voice.safetensors")
        if result.get("index"):
            (stage / "retrieval.bin").replace(clean / "retrieval.bin")
        digest = hashlib.sha256()
        for part in ["voice.safetensors", "retrieval.bin"]:
            if (clean / part).exists():
                with (clean / part).open("rb") as fp:
                    while chunk := fp.read(2**20):
                        digest.update(chunk)
                        if cancelled():
                            raise InterruptedError("Cancelled")
        target = LIBRARY / digest.hexdigest()
        if target.exists():
            return {"path": str(target), "duplicate": True, **metadata(target)}
        write_json(clean / "result.json", result)
        progress("Warming up DirectML and testing conversion")
        rt = Runtime(clean, cancelled)
        try:
            result["timings"] = rt.timings
        finally:
            rt.close()
        if cancelled():
            raise InterruptedError("Cancelled")
        write_json(clean / "result.json", result)
        clean.rename(target)
        return {"path": str(target), **result}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("file", type=Path)
    parser.add_argument("--skip-index", action="store_true")
    parser.add_argument("--name", default="")
    args = parser.parse_args()
    print(
        install(
            args.file,
            label=args.name,
            index=not args.skip_index,
            progress=lambda s: print(s, flush=True),
        )
    )
