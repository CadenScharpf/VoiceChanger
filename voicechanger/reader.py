"""Disposable, stdlib-only RVC import worker. No unpickling or FAISS deserialization."""

import io
import json
import math
import pickletools
from pathlib import Path
import re
import stat
import struct
import zipfile

MB = 1024**2
MAX_MODEL = 160 * MB
MAX_INDEX = 1800 * MB
MAX_PACKAGE = 2048 * MB


def check(condition, message="Unsupported or damaged RVC export"):
    if not condition:
        raise ValueError(message)


def members(z):
    files = z.infolist()
    check(len(files) <= 4096 and sum(f.file_size for f in files) <= MAX_PACKAGE, "Archive is too large")
    names = set()
    for item in files:
        name = item.orig_filename.replace("\\", "/")
        check(
            len(name) <= 512
            and not name.startswith("/")
            and ":" not in name
            and ".." not in name.split("/")
            and "\x00" not in name
            and not item.flag_bits & 1
            and not stat.S_ISLNK(item.external_attr >> 16)
            and name.casefold() not in names
            and item.compress_type in (0, 8),
            "Unsafe, duplicate, encrypted or unsupported ZIP entry",
        )
        names.add(name.casefold())
    return files


def metadata(data):
    """Interpret only the protocol-2 data subset used in original RVC exports.
    GLOBAL is just a string here. REDUCE never calls anything supplied by a file.
    """
    stack, marks, memo = [], [], {}
    for count, (op, a, _) in enumerate(pickletools.genops(data)):
        k = op.name
        check(count < 140000 and len(stack) < 12000 and len(marks) < 32)
        if k == "PROTO":
            check(a == 2)
        elif k in ("BINUNICODE", "BININT", "BININT1", "BININT2", "BINFLOAT"):
            check(not isinstance(a, str) or len(a) < 1024)
            stack.append(a)
        elif k == "GLOBAL":
            check(
                a
                in (
                    "collections OrderedDict",
                    "torch._utils _rebuild_tensor_v2",
                    "torch HalfStorage",
                    "torch FloatStorage",
                ),
                "Unsupported checkpoint object",
            )
            stack.append(a)
        elif k in ("BINPUT", "LONG_BINPUT"):
            memo[a] = stack[-1]
        elif k in ("BINGET", "LONG_BINGET"):
            stack.append(memo[a])
        elif k == "MARK":
            marks.append(len(stack))
        elif k in ("NEWFALSE", "NEWTRUE", "EMPTY_TUPLE", "EMPTY_LIST", "EMPTY_DICT", "NONE"):
            stack.append(
                dict(
                    NEWFALSE=False,
                    NEWTRUE=True,
                    EMPTY_TUPLE=(),
                    EMPTY_LIST=[],
                    EMPTY_DICT={},
                    NONE=None,
                )[k]
            )
        elif k in ("SETITEMS", "APPENDS", "TUPLE"):
            start = marks.pop()
            items = stack[start:]
            del stack[start:]
            if k == "TUPLE":
                stack.append(tuple(items))
            elif k == "APPENDS":
                check(type(stack[-1]) is list and len(stack[-1]) + len(items) < 64)
                stack[-1].extend(items)
            else:
                check(type(stack[-1]) is dict and len(items) % 2 == 0)
                for key, value in zip(items[::2], items[1::2]):
                    check(type(key) is str and key not in stack[-1])
                    stack[-1][key] = value
        elif k in ("TUPLE1", "TUPLE2", "TUPLE3"):
            n = int(k[-1])
            stack[-n:] = [tuple(stack[-n:])]
        elif k == "BINPERSID":
            check(type(stack[-1]) is tuple and stack[-1][0] == "storage")
        elif k == "REDUCE":
            args, tag = stack.pop(), stack.pop()
            if tag == "collections OrderedDict":
                check(args == ())
                stack.append({})
            else:
                check(tag == "torch._utils _rebuild_tensor_v2" and len(args) == 6)
                stack.append(args[:4])
        elif k == "STOP":
            check(len(stack) == 1 and not marks)
            return stack[0]
        else:
            raise ValueError(f"Unsupported checkpoint instruction {k}")
    raise ValueError("Incomplete checkpoint")


def convert(raw):
    check(
        len(raw) <= MAX_MODEL and raw.startswith(b"PK"),
        "Choose an exported RVC v2 .pth, not a training checkpoint",
    )
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        records = [f for f in members(z) if f.filename.endswith("/data.pkl")]
        check(len(records) == 1 and records[0].file_size <= 2 * MB)
        root = records[0].filename[:-8]
        model = metadata(z.read(records[0]))
        check(
            model.get("version") == "v2" and model.get("f0") == 1,
            "This build supports pitch-guided RVC v2 models",
        )
        cfg = model["config"]
        check(
            type(cfg) is list
            and len(cfg) == 18
            and cfg[2:8] == [192, 192, 768, 2, 6, 3]
            and cfg[9:12] == ["1", [3, 7, 11], [[1, 3, 5]] * 3]
            and cfg[13] == 512
            and cfg[-2] == 256
            and cfg[-1] in (32000, 40000, 48000),
            "Unsupported RVC architecture",
        )
        rate = cfg[-1]
        weights = model["weight"]
        check(100 < len(weights) < 1200)
        header, chunks, offset = {}, [], 0
        for key, (storage, base, shape, stride) in weights.items():
            check(re.fullmatch(r"(enc_p|dec|flow|emb_g)\.[a-zA-Z0-9_.]+", key))
            marker, kind, ident, _, length = storage
            check(marker == "storage" and re.fullmatch(r"[0-9]{1,6}", ident))
            dtype, size = {"torch HalfStorage": ("F16", 2), "torch FloatStorage": ("F32", 4)}[kind]
            check(1 <= len(shape) <= 4 and all(type(x) is int and 0 < x <= 65536 for x in shape))
            check(
                base == 0
                and math.prod(shape) == length
                and len(shape) == len(stride)
                and all(shape[i] == 1 or math.prod(shape[i + 1 :]) == s for i, s in enumerate(stride))
            )
            info = z.getinfo(root + "data/" + ident)
            end = offset + length * size
            check(end <= MAX_MODEL and info.file_size == end - offset)
            chunks.append(info)
            header[key] = dict(dtype=dtype, shape=shape, data_offsets=[offset, end])
            offset = end
        check(header["enc_p.emb_phone.weight"]["shape"] == (192, 768))
        spk, width = header["emb_g.weight"]["shape"]
        check(width == 256 and 1 <= spk <= 512)
        packed = json.dumps(header, separators=(",", ":")).encode()
        packed += b" " * (-len(packed) % 8)
        with open("voice.safetensors", "wb") as out:
            out.write(struct.pack("<Q", len(packed)))
            out.write(packed)
            for chunk in chunks:
                out.write(z.read(chunk))
        return {"rate": rate, "speakers": spk, "upsample": cfg[12], "kernels": cfg[14]}


def import_index(stream, size):
    """Read only standard little-endian, full-list IVF Flat L2. Discard IDs."""
    check(size <= MAX_INDEX, "Index exceeds the 1,800 MiB limit")

    def read(n):
        chunk = stream.read(n)
        check(len(chunk) == n, "Truncated index")
        return chunk

    def u64(data, off):
        return struct.unpack_from("<Q", data, off)[0]

    header = read(98)
    total, n = u64(header, 8), u64(header, 37)
    check(
        header[:8] == b"IwFl\x00\x03\x00\x00"
        and header[32:37] == b"\x01\x01\0\0\0"
        and header[53:61] == b"IxF2\x00\x03\x00\x00"
        and 1 <= n <= 32768
        and n <= total <= 600000
        and u64(header, 61) == n
        and u64(header, 90) == n * 768,
        "Expected a 768-dimensional RVC v2 IVF Flat index",
    )
    centers = read(n * 3072)
    flags = read(41)
    check(
        flags[:9] == bytes(9)
        and flags[9:13] == b"ilar"
        and u64(flags, 13) == n
        and u64(flags, 21) == 3072
        and flags[29:33] == b"full"
        and u64(flags, 33) == n
    )
    counts = read(n * 8)
    sizes = struct.unpack(f"<{n}Q", counts)
    check(sum(sizes) == total and size == 139 + n * 3080 + total * 3080)
    with open("retrieval.bin", "wb") as out:
        out.write(struct.pack("<QQ", n, total))
        out.write(counts)
        out.write(centers)
        for count in sizes:
            check(count <= 16384)
            out.write(read(count * 3072))
            read(count * 8)
    check(not stream.read(1))


def run():
    options = json.loads(Path("options.json").read_text("utf-8"))
    archive = options["archive"]
    src = Path("input.bin")
    result = {}
    model, index = None, None
    if archive:
        with zipfile.ZipFile(src) as z:
            files = members(z)
            models = [x for x in files if x.filename.lower().endswith(".pth")]
            indexes = [x for x in files if x.filename.lower().endswith(".index")]
            if not options["attach"]:
                check(models, "No RVC .pth inside this ZIP")
                model = next((x for x in models if x.filename == options.get("choice")), None)
                if model is None and len(models) > 1:
                    return {"choices": [x.filename for x in models]}
                model = model or models[0]
                check(model.file_size <= MAX_MODEL)
                result = convert(z.read(model))
                result["file"] = Path(model.filename).name
            name = Path(result.get("file", options["original"])).stem.lower()
            matches = [
                i
                for i in indexes
                if re.search(r"(?:^|_)" + re.escape(name) + r"(_v2)?$", Path(i.filename).stem.lower())
            ]
            if options["attach"] and len(indexes) == 1:
                matches = indexes
            if options["index"] and indexes:
                if len(matches) == 1:
                    index = matches[0]
                    try:
                        with z.open(index) as f:
                            import_index(f, index.file_size)
                        result["index"] = Path(index.filename).name
                    except Exception as exc:
                        result["warning"] = str(exc) or "Unsupported index"
                else:
                    result["warning"] = "No unique matching index. Attach a loose index later."
    elif not options["attach"]:
        check(src.stat().st_size <= MAX_MODEL)
        result = convert(src.read_bytes())
        result["file"] = options["original"]
    if Path("loose.bin").exists() or (options["attach"] and not archive):
        local = src if options["attach"] else Path("loose.bin")
        try:
            with local.open("rb") as f:
                import_index(f, local.stat().st_size)
            result["index"] = options["index_name"]
        except Exception as exc:
            result["warning"] = str(exc) or "Unsupported index"
    if options["attach"]:
        check(result.get("index"), result.get("warning", "No matching index"))
    return result


if __name__ == "__main__":
    try:
        status = run()
    except Exception as exc:
        status = {"error": str(exc)[:240] or "Invalid RVC package"}
    Path("result.json").write_text(json.dumps(status), "utf-8")
