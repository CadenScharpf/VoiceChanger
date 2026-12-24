"""Offline staging check. Run in the extracted application using its private interpreter."""
import importlib
import json
import multiprocessing as mp
from pathlib import Path
import sys
import tempfile


def worker(pipe):
    from voicechanger.engine import ARCHES
    import torch
    import io
    graph = io.BytesIO()
    torch.onnx.export(torch.nn.Identity(), (torch.zeros(1, 2),), graph,
                      opset_version=17, dynamo=False)
    pipe.send_bytes(b"ok" if 40000 in ARCHES and graph.getvalue() else b"error")


def main():
    root = Path.cwd().resolve()
    assert Path(sys.executable).resolve().parent == root / "runtime"
    assert all(Path(item).resolve().is_relative_to(root) for item in sys.path), sys.path
    assert not (root / ".local").exists(), "Personal data in setup"
    import torch
    import onnx
    import onnxruntime as ort
    import soundfile
    import sounddevice
    import soxr
    import safetensors.torch
    from PySide6.QtWidgets import QApplication
    from PySide6.QtNetwork import QLocalServer, QLocalSocket
    from PySide6.QtGui import QImageReader, QIcon
    assert {"WAV","MP3","OGG"} <= set(soundfile.available_formats())
    assert "DmlExecutionProvider" in ort.get_available_providers()
    qt = QApplication([])
    assert {b"jpeg", b"ico", b"webp"} <= {bytes(v) for v in QImageReader.supportedImageFormats()}
    if (root / "assets/VoiceChanger.ico").is_file():
        assert not QIcon("assets/VoiceChanger.ico").isNull()
    for module in ("voicechanger.ui", "voicechanger.engine", "voicechanger.export",
                   "voicechanger.library", "voicechanger.runtime", "voicechanger.audio"):
        importlib.import_module(module)
    for module in ("board", "board_ui", "effects", "desktop", "tiles", "catalog", "checkup"):
        importlib.import_module("voicechanger." + module)
    for clip in (root / "assets/pads").glob("*.wav"):
        assert soundfile.info(clip).frames > 0
    from voicechanger import ui
    from PySide6.QtCore import Qt
    qt.setStyle("Fusion")
    qt.setStyleSheet(ui.STYLE)
    win = ui.Main()
    win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    win.show()
    for i in range(4):
        win.navigate(i)
        qt.processEvents()
        assert not win.grab().isNull()
    assert win.key == "robot" and not win.live and not win.idle
    assert all(not tile.image.isNull() for tile in win.tiles.values())
    assert sum(p.loaded for p in win.board.pads)==3
    win.close()
    qt.processEvents()
    ctx = mp.get_context("spawn")
    pipe, other = ctx.Pipe()
    proc = ctx.Process(target=worker, args=(other,))
    proc.start()
    other.close()
    assert pipe.poll(60) and pipe.recv_bytes() == b"ok"
    proc.join(20)
    assert proc.exitcode == 0
    from voicechanger.sandbox import execute
    local = root / ".local"
    local.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=local) as tmp:
        stage = Path(tmp)
        (stage / "options.json").write_text(json.dumps(
            dict(archive=False,attach=False,index=False,original="smoke.pth")))
        (stage / "input.bin").write_bytes(b"invalid input")
        execute(stage)
        result = json.loads((stage / "result.json").read_text())
        assert "error" in result, result
    print("Embedded runtime, Qt, audio libraries, DirectML provider, RVC and offline reader loaded.",flush=True)
    qt.quit()


if __name__ == "__main__":
    main()
