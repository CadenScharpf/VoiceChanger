"""Bounded RVC v2 streaming pipeline. Runs in the inference process only."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import struct
import time
import warnings

import numpy as np
import onnxruntime as ort
import soxr
import torch
from safetensors.torch import load_file

from infer.module.models import SynthesizerTrnMs768NSFsid
from .quality import fix_octaves

ASSETS = Path(__file__).resolve().parents[1] / "assets"
ARCHES = {
    32000: [([10, 4, 2, 2, 2], [16, 8, 4, 4, 4]), ([10, 8, 2, 2], [16, 16, 4, 4])],
    40000: [([10, 10, 2, 2], [16, 16, 4, 4])],
    48000: [([10, 6, 2, 2, 2], [16, 12, 4, 4, 4]), ([12, 10, 2, 2], [24, 20, 4, 4])],
}
torch.set_num_threads(4)
torch.set_num_interop_threads(1)
torch.set_flush_denormal(True)


def network(folder, meta):
    rate, count = meta["rate"], meta["speakers"]
    if (meta["upsample"], meta["kernels"]) not in ARCHES.get(rate, []) or not 1 <= count <= 512:
        raise ValueError("Unsupported RVC decoder layout")
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=FutureWarning)
        net = SynthesizerTrnMs768NSFsid(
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
            meta["upsample"],
            512,
            meta["kernels"],
            count,
            256,
            rate,
            is_half=False,
        )
    del net.enc_q
    weights = load_file(str(folder / "voice.safetensors"))
    net.load_state_dict(weights, strict=True)
    net.eval()
    net.remove_weight_norm()
    for t in net.parameters():
        if not torch.isfinite(t).all():
            raise ValueError("Invalid tensor values")
    return net


class Retrieval:
    """Probe nearby IVF lists in the checked, data-only copy of a Flat L2 index."""

    def __init__(self, file):
        with open(file, "rb") as f:
            n, total = struct.unpack("<QQ", f.read(16))
            if not 1 <= n <= 32768 or not n <= total <= 600000:
                raise ValueError("Invalid index dimensions")
            counts = np.fromfile(f, dtype="<u8", count=n).astype(np.int64)
            self.offsets = np.r_[0, counts.cumsum()]
            if counts.min() < 0 or counts.max() > 16384 or self.offsets[-1] != total:
                raise ValueError("Invalid index offsets")
            centers = np.fromfile(f, dtype="<f4", count=n * 768).reshape(n, 768)
            self.vectors = np.memmap(file, dtype="<f4", mode="r", offset=f.tell(), shape=(total, 768))
        self.centers = torch.from_numpy(centers)
        self.norm = self.centers.square().sum(1)

    def blend(self, feat, amount):
        distances = self.norm - 2 * feat @ self.centers.T
        nearest = distances.topk(1, largest=False).indices.numpy()
        result = feat.clone()
        for i, ids in enumerate(nearest):
            v = np.concatenate([self.vectors[self.offsets[k] : self.offsets[k + 1]] for k in ids])
            if not len(v):
                continue
            samples = torch.from_numpy(v)
            d = (samples - feat[i]).square().sum(1)
            vals, ix = d.topk(min(8, len(d)), largest=False)
            weights = vals.clamp_min(1e-6).reciprocal().square()
            result[i].lerp_((samples[ix] * weights[:, None]).sum(0) / weights.sum(), amount)
        return result


def session(model, threads, adapter=None):
    options = ort.SessionOptions()
    options.intra_op_num_threads = threads
    options.inter_op_num_threads = 1
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    providers = ["CPUExecutionProvider"]
    if adapter is not None:
        options.enable_mem_pattern = False
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        providers.insert(0, ("DmlExecutionProvider", {"device_id": str(adapter)}))
    obj = ort.InferenceSession(str(ASSETS / model), options, providers=providers)
    if adapter is not None and "DmlExecutionProvider" not in obj.get_providers():
        raise RuntimeError(
            "DirectML unavailable. Check the graphics driver before reloading the voice."
        )
    return obj


def mel_filter():
    # 128 HTK triangular filters, Slaney area normalization, 30 Hz through 8 kHz.
    hz = np.geomspace(730.0, 8700.0, 130) - 700
    bins = np.linspace(0, 8000, 513)[None, :]
    rising = (bins - hz[:-2, None]) / np.diff(hz)[:-1, None]
    falling = (hz[2:, None] - bins) / np.diff(hz)[1:, None]
    return torch.from_numpy(
        (np.maximum(0, np.minimum(rising, falling)) * 2 / (hz[2:] - hz[:-2])[:, None]).astype("f")
    )


class Engine:
    def __init__(self, folder, ms=100, adapter=0, gpu_encoder=False):
        meta = json.loads((folder / "result.json").read_text("utf8"))
        net = network(folder, meta)
        self.source = net.dec.m_source
        graph = (folder / f"synth-{ms}.onnx").resolve()
        if not graph.exists():
            from .export import export

            temp = graph.with_suffix(".partial")
            export(net, ms // 10 + 10, meta["rate"], temp)
            temp.replace(graph)
        self.synth = session(graph, 5, adapter)
        del net
        self.rate = meta["rate"]
        self.index = Retrieval(folder / "retrieval.bin") if meta.get("index") else None
        self.content = session(
            "contentvec_768l12.onnx" if gpu_encoder else "contentvec_768l12_q8.onnx",
            4,
            adapter if gpu_encoder else None,
        )
        self.pitch = session("rmvpe.onnx", 4)
        self.pool = ThreadPoolExecutor(1)
        self.win = torch.hann_window(1024)
        self.mel = mel_filter()
        self.pitch_bins = np.arange(-4, 5)
        self.pitch_rows = np.arange(32)[:, None]
        self.step = ms // 10
        self.history = 64
        self.mask = np.ones((1, self.history * 160), dtype=np.int64)
        self.n = self.step * 480
        self.cross = 960
        self.seek = 480
        self.fade = np.sin(np.linspace(0, np.pi / 2, self.cross, dtype="f")) ** 2
        self.reset()

    def reset(self):
        self.x = np.zeros(self.history * 160, dtype="f")
        self.tail = np.zeros(self.cross, dtype="f")
        self.track = torch.zeros(self.history)
        self.previous = np.zeros(960, dtype="f")
        # No speech tail exists on startup or after a route / mute change.
        # Keep digital silence until the first active microphone block.
        self.quiet = 3

    @torch.inference_mode()
    def estimate_pitch(self):
        # 31 hops plus the centered STFT endpoint give exactly 32 RMVPE frames.
        spec = torch.stft(
            torch.from_numpy(self.x[-31 * 160 :]), 1024, 160, window=self.win, return_complex=True
        ).abs()
        mel = (self.mel @ spec).clamp_min_(1e-5).log_()
        probs = self.pitch.run(None, {"input": mel[None].numpy()})[0][0]
        best = probs.argmax(1)
        region = best[:, None] + self.pitch_bins
        weights = np.pad(probs, ((0, 0), (4, 4)))[self.pitch_rows, region + 4]
        cents = (weights * (1997.379408 + 20 * region)).sum(1) / np.maximum(weights.sum(1), 1e-8)
        f0 = np.where(probs.max(1) > 0.03, 10 * np.exp2(cents / 1200), 0).astype("f")
        return torch.from_numpy(fix_octaves(f0)[:-1])

    @torch.inference_mode()
    def convert(self, block, semitones=0, strength=0, force=False):
        if len(block) != self.n:
            raise ValueError("Incorrect block length")
        self.quiet = self.quiet + 1 if np.max(np.abs(block)) < 0.001 else 0
        if self.quiet > 2 and not force:
            self.x.fill(0)
            self.tail.fill(0)
            self.track.zero_()
            self.previous.fill(0)
            return np.zeros(self.n, "f")
        shift = self.step * 160
        self.x[:-shift] = self.x[shift:].copy()
        self.x[-shift - 160 :] = soxr.resample(
            np.concatenate((self.previous, block)), 48000, 16000, quality="LQ"
        )[160:]
        self.previous[:] = block[-960:]
        task = self.pool.submit(self.estimate_pitch)
        wave = self.x[None, :]
        feed = {"input_values": wave, "attention_mask": self.mask}
        feat = torch.from_numpy(self.content.run(None, feed)[0][0])
        if self.index and strength > 0:
            start = (self.history - self.step - 10) // 2
            feat[start:] = self.index.blend(feat[start:], float(strength))
        feat = torch.cat([feat, feat[-1:]]).repeat_interleave(2, dim=0)[: self.history]
        self.track[: -self.step] = self.track[self.step :].clone()
        self.track[-31:] = task.result()
        hz = self.track * (2 ** (semitones / 12))
        low, high = np.log1p(50 / 700), np.log1p(1100 / 700)
        pitch = (1 + (torch.log1p(hz / 700) - low) * 254 / (high - low)).round().clamp(1, 255).long()
        # Decode a short window with left context, 10 ms lookahead and overlap.
        length = self.step + 10
        source = self.source(hz[None, -length:], self.rate // 100)[0]
        audio = self.synth.run(
            None,
            dict(
                features=feat[None].numpy(),
                pitch=pitch[None].numpy(),
                noise=torch.randn(1, 192, min(self.history, length + 24)).numpy(),
                source=source.numpy(),
            ),
        )[0][0, 0]
        y = soxr.resample(audio, self.rate, 48000, quality="LQ")[6 * 480 :]
        if not np.isfinite(y).all():
            raise ValueError("Voice produced invalid samples")
        # Align adjacent blocks by normalized correlation to avoid phase jumps.
        q = y[: self.cross + self.seek]
        corr = np.correlate(q, self.tail)
        energy = np.cumsum(np.r_[np.float32(0), q * q])
        lag = int(
            np.argmax(corr / np.sqrt(np.maximum(1e-8, energy[self.cross :] - energy[: -self.cross])))
        )
        y = y[lag:]
        y[: self.cross] = self.tail * (1 - self.fade) + y[: self.cross] * self.fade
        self.tail = y[self.n : self.n + self.cross].copy()
        return y[: self.n].copy()

    def benchmark(self, count=5, strength=0.0):
        rng = np.random.default_rng(341)
        times = []
        for i in range(count + 2):
            data = rng.standard_normal(self.n, dtype="f") * 0.04
            t = time.perf_counter()
            out = self.convert(data, 0, strength, force=True)
            if len(out) != self.n or not np.isfinite(out).all() or np.max(np.abs(out)) == 0:
                raise RuntimeError("No usable conversion output")
            if i >= 2:
                times.append((time.perf_counter() - t) * 1000)
        self.reset()
        return np.round(times, 2).tolist()
