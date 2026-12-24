"""Measure live conversion with in-memory frames and no Windows audio endpoint."""

import argparse
import threading
import time

import numpy as np
from voicechanger.audio import Live, TICK
from voicechanger.library import voices
from voicechanger.runtime import Runtime, BLOCKS


def exercise(runtime, blocks, blend, trials=4):
    if trials < 1 or blocks < trials * 6:
        raise ValueError("Use at least six active blocks per trial.")
    live = Live(runtime, 4, blend)
    rng = np.random.default_rng(620)
    data = rng.standard_normal((TICK, 1), dtype="f") * 0.04
    zero = np.zeros_like(data)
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
            live.capture(data if active else zero, TICK, None, False)
            live.play(dest, TICK, None, False)
            if k < 6 * ticks:
                assert not dest.any(), "Unexpected output before first active block"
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
        print(
            "block",
            runtime.ms,
            "index",
            blend,
            "warm onsets (ms)",
            onset,
            "onset p50/95",
            np.round(np.percentile(onset, [50, 95]), 1),
            "processing p50/95",
            np.round(np.percentile(live.times, [50, 95]), 1),
            "misses",
            live.misses,
            "empty frames in active region",
            gaps,
            "of",
            total,
            flush=True,
        )
    finally:
        live.stop()


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("--ms", type=int, choices=BLOCKS, default=60)
    args.add_argument("--blocks", type=int, default=100)
    args.add_argument("--blend", type=float, default=0.0)
    args.add_argument("--trials", type=int, default=4)
    options = args.parse_args()
    engine = Runtime(voices()[0], ms=options.ms)
    try:
        exercise(engine, options.blocks, options.blend, options.trials)
    finally:
        engine.close()
