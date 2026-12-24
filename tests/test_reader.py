"""Offline fixtures for the import boundary. No model download or inference."""

import io
import json
import os
import pickle
import stat
import struct
import tempfile
import unittest
import zipfile
from collections import Counter, OrderedDict
from contextlib import chdir
from pathlib import Path
from unittest.mock import patch

from voicechanger import reader


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "work"


def package(*entries):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in entries:
            archive.writestr(name, content)
    return out.getvalue()


def tiny_index():
    """One 768-D center, one list, one vector and one ID."""
    header = bytearray(98)
    struct.pack_into("<4sIQ", header, 0, b"IwFl", 768, 1)
    struct.pack_into("<BIQQ", header, 32, 1, 1, 1, 1)
    struct.pack_into("<4sIQ", header, 53, b"IxF2", 768, 1)
    struct.pack_into("<Q", header, 90, 768)
    directory = struct.pack("<9x4sQQ4sQQ", b"ilar", 1, 3072, b"full", 1, 1)
    return bytes(header) + bytes(3072) + directory + bytes(3072) + struct.pack("<Q", 73)


class FormatTests(unittest.TestCase):
    def test_protocol_two_metadata_is_decoded_as_data(self):
        meta = OrderedDict(version="v2", f0=1, rates=[32000, 40000, 48000])
        self.assertEqual(reader.metadata(pickle.dumps(meta, protocol=2)), meta)

    def test_unsupported_object_is_rejected_without_calling_its_constructor(self):
        # A harmless standard-library object exercises the unknown GLOBAL path.
        data = pickle.dumps(Counter({"a": 1}), protocol=2)
        with patch.object(Counter, "__init__") as init:
            with self.assertRaisesRegex(ValueError, "Unsupported checkpoint object"):
                reader.convert(package(("voice/data.pkl", data)))
            init.assert_not_called()

    def test_rejects_non_v2_and_unpitched_models_before_reading_weights(self):
        for version, f0 in [("v1", 1), ("v2", 0)]:
            with self.subTest(version=version, f0=f0):
                data = pickle.dumps(dict(version=version, f0=f0), protocol=2)
                with self.assertRaisesRegex(ValueError, "pitch-guided RVC v2"):
                    reader.convert(package(("voice/data.pkl", data)))

    def test_no_dangerous_or_ambiguous_archive_members(self):
        link = zipfile.ZipInfo("linked.pth")
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        for name in (
            "../other.pth",
            r"dir\..\other.pth",
            "/absolute.pth",
            "C:/folder/drive.pth",
            "file:stream",
            "VOICE.PTH",
            link,
        ):
            with self.subTest(name=name):
                data = package(("voice.pth", b""), (name, b""))
                with zipfile.ZipFile(io.BytesIO(data)) as archive:
                    with self.assertRaises(ValueError):
                        reader.members(archive)

    def test_bounds_apply_to_expanded_size(self):
        data = package(("voice.pth", bytes(1000)), ("voice.index", bytes(1000)))
        with patch.object(reader, "MAX_PACKAGE", 1500):
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                with self.assertRaisesRegex(ValueError, "too large"):
                    reader.members(archive)


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        WORK.mkdir(exist_ok=True)
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory(dir=WORK)))
        self.enterContext(chdir(self.folder))

    def read(self, *entries, **options):
        Path("input.bin").write_bytes(package(*entries))
        config = dict(original="voice.zip", archive=True, index=True, attach=False)
        Path("options.json").write_text(json.dumps({**config, **options}), "utf8")
        # Only stand in for the neural weights. Exercise real ZIP and IVF parsing.
        with patch.object(reader, "convert", return_value={"rate": 40000}):
            return reader.run()

    def test_conversion_keeps_exact_shapes_and_bytes_in_a_data_only_file(self):
        from safetensors.numpy import load_file

        # Minimal data fixture, with no trained weights or executable model.
        def tensor(key, rows, columns):
            storage = ("storage", "torch HalfStorage", key, "cpu", rows * columns)
            return storage, 0, (rows, columns), (columns, 1)

        weights = {"enc_p.emb_phone.weight": tensor("0", 192, 768), "emb_g.weight": tensor("1", 1, 256)}
        weights.update({f"dec.unit_{i}": tensor("2", 1, 1) for i in range(100)})
        cfg = [
            1025,
            32,
            192,
            192,
            768,
            2,
            6,
            3,
            0,
            "1",
            [3, 7, 11],
            [[1, 3, 5]] * 3,
            [10, 10, 2, 2],
            512,
            [16, 16, 4, 4],
            1,
            256,
            40000,
        ]
        meta = dict(version="v2", f0=1, weight=weights, config=cfg)
        data = package(
            ("voice/data.pkl", pickle.dumps(meta, protocol=2)),
            ("voice/data/0", bytes(192 * 768 * 2)),
            ("voice/data/1", bytes(256 * 2)),
            ("voice/data/2", struct.pack("<e", 0.25)),
        )
        result = reader.convert(data)
        self.assertEqual((result["rate"], result["speakers"]), (40000, 1))
        restored = load_file("voice.safetensors")
        self.assertEqual(restored["enc_p.emb_phone.weight"].shape, (192, 768))
        self.assertEqual(restored["dec.unit_0"].item(), 0.25)

    def test_nested_reverse_order_pairs_by_stem_and_discards_vector_ids(self):
        name = "added_IVF1_Flat_nprobe_1_miku_default_rvc_v2.index"
        result = self.read(
            ("pack/logs/voice/" + name, tiny_index()), ("pack/weights/miku_default_rvc.pth", b"fixture")
        )
        self.assertEqual(result["index"], name)
        self.assertEqual(result["file"], "miku_default_rvc.pth")
        self.assertEqual(
            Path("retrieval.bin").read_bytes(), struct.pack("<QQQ", 1, 1, 1) + bytes(2 * 3072)
        )

    def test_skip_index_does_not_parse_the_index(self):
        with patch.object(reader, "import_index") as parse:
            result = self.read(("foo.pth", b""), ("foo.index", b"invalid"), index=False)
            parse.assert_not_called()
        self.assertNotIn("index", result)
        self.assertNotIn("warning", result)

    def test_ambiguous_or_damaged_index_leaves_voice_available_without_retrieval(self):
        for files in [
            (("a/foo.index", tiny_index()), ("b/foo.index", tiny_index())),
            (("foo.index", tiny_index()[:-8]),),
            (("other.index", tiny_index()),),
        ]:
            with self.subTest(count=len(files)):
                result = self.read(("foo.pth", b""), *files)
                self.assertIn("warning", result)
                self.assertEqual(result["file"], "foo.pth")
                self.assertNotIn("index", result)

    def test_multiple_voices_require_selection(self):
        entries = [("A/first.pth", b"a"), ("B/second.pth", b"b")]
        self.assertEqual(self.read(*entries), {"choices": ["A/first.pth", "B/second.pth"]})
        result = self.read(*entries, choice="B/second.pth")
        self.assertEqual(result["file"], "second.pth")


@unittest.skipUnless(
    os.name == "nt" and (ROOT / "assets/reader/python.exe").exists(),
    "Requires the Windows sandbox runtime",
)
class SandboxTests(unittest.TestCase):
    def test_appcontainer_rejection_cleans_staging_and_preserves_inputs_and_library(self):
        from voicechanger import library

        WORK.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=WORK) as tmp:
            home = Path(tmp)
            installed = home / "voices" / "previous"
            installed.mkdir(parents=True)
            (installed / "result.json").write_text("{}", "utf8")
            source = home / "bad.pth"
            data = package(("voice/data.pkl", pickle.dumps(Counter({"a": 1}), 2)))
            source.write_bytes(data)
            with patch.multiple(library, HOME=home, LIBRARY=installed.parent):
                with patch.object(library, "Runtime") as runtime:
                    with self.assertRaisesRegex(ValueError, "Unsupported checkpoint object"):
                        library.install(source, index=False)
                    runtime.assert_not_called()
                self.assertEqual(library.voices(), [installed])
            self.assertEqual(set(home.iterdir()), {source, installed.parent})
            self.assertEqual(source.read_bytes(), data)
