"""Measure live conversion with in-memory frames and no Windows audio endpoint."""

import argparse
import threading
import time
from collections import deque

import numpy as np

from tests.test_audio import audio
from voicechanger.library import voices
from voicechanger.quality import assess_buffer
from voicechanger.runtime import BLOCKS, Runtime

# Reuse the private copy loaded with a stub backend. Even importing the real
# sounddevice module can enumerate Windows endpoints.
Live, TICK = audio.Live, audio.TICK


def exercise(runtime, blocks, blend, trials=4):
    if trials < 1 or blocks < trials * 6:
        raise ValueError("Use at least six active blocks per trial.")
    live = Live(runtime, 4, blend)
    # Retain the full test window rather than only the last 100 live blocks.
    live.times = deque(maxlen=blocks + 6 * trials)
    rng = np.random.default_rng(620)
    data = rng.standard_normal((512, TICK, 1), dtype="f") * 0.04
    zero = np.zeros_like(data[0])
    dest = np.empty((TICK, 2), "f")
    live.active = True
    live.thread = threading.Thread(target=live._process, daemon=True)
    live.thread.start()
    try:
        onset = []
        gaps = total = 0
        # Alternate quiet and busy so the test also covers restarting conversion.
        ticks = live.ticks
        span = (blocks // trials + 6) * ticks
        epoch = time.perf_counter()
        for k in range(span * trials):
            time.sleep(max(0, epoch + k * 0.01 - time.perf_counter()))
            pos = k % span
            active = pos >= 6 * ticks
            if pos == 6 * ticks:
                t = time.perf_counter()
                first = True
            live.capture(data[k % len(data)] if active else zero, TICK, None, False)
            live.play(dest, TICK, None, False)
            if k < 6 * ticks or 5 * ticks <= pos < 6 * ticks:
                assert not dest.any(), "Unexpected output before active block"
            if live.error:
                raise RuntimeError(live.error)
            if active:
                audible = np.max(np.abs(dest)) > 1e-5
                if first and audible:
                    onset.append(round(1000 * (time.perf_counter() - t)))
                    first = False
                if pos >= 11 * ticks:
                    gaps += int(not audible)
                    total += 1
        assert len(onset) == trials, f"Missing converted output: {onset}"
        report = assess_buffer(runtime.ms, tuple(live.times), misses=live.misses)
        print(
            "block",
            runtime.ms,
            "index",
            blend,
            "warm starts",
            len(onset),
            "onset p50/95",
            np.round(np.percentile(onset, [50, 95]), 1),
            "processing p50/95",
            np.round([report.p50, report.p95], 1),
            "jitter (p95 - median) ms",
            round(report.jitter, 1),
            "over-budget blocks",
            report.overruns,
            "misses",
            live.misses,
            "empty frames in active region",
            gaps,
            "of",
            total,
            report.recommendation,
            flush=True,
        )
    finally:
        live.stop()


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("--ms", type=int, choices=BLOCKS, default=60)
    args.add_argument("--blocks", type=int, help="Total active blocks across all trials")
    args.add_argument("--blend", type=float, default=0.0)
    args.add_argument("--trials", type=int, default=4)
    options = args.parse_args()
    if options.blocks is None:
        options.blocks = max(100, options.trials * 12)
    if options.trials < 1 or options.blocks < options.trials * 6 or not 0 <= options.blend <= 1:
        args.error("Use at least six active blocks per trial and a blend between 0 and 1.")
    models = voices()
    if not models:
        args.error("Prepare an AI voice before measuring.")
    engine = Runtime(models[0], ms=options.ms, strength=options.blend)
    try:
        exercise(engine, options.blocks, options.blend, options.trials)
    finally:
        engine.close()
