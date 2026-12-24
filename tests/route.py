"""Measure fixture injection or pad trigger to VB-CABLE's recording endpoint.

Close chat clients and other cable users first. This test sends a low-level
numeric fixture to the cable. It never opens a microphone or headphones, saves
no recording and excludes physical capture and Discord transport latency.
Run with --trials 100 for the release check. A short smoke run is the default.
"""

import argparse
import time
from collections import deque
from contextlib import closing
from math import ceil
from tempfile import TemporaryDirectory

import numpy as np

from voicechanger.board import Board, Pad
from voicechanger.effects import EFFECTS, HOP, RATE, EffectRuntime
from voicechanger.runtime import BLOCKS, MS, Runtime

TARGETS = {"effects": 60, "pads": 60, "ai": 200}
THRESHOLD = 0.0001


def summarize(route, onsets):
    """Nearest-rank p95. Never silently remove failed or late trials."""
    if not onsets or not np.isfinite(onsets).all() or min(onsets) < 0:
        raise ValueError("Missing or invalid onset measurement")
    p95 = sorted(onsets)[ceil(len(onsets) * 0.95) - 1]
    return float(np.median(onsets)), p95, p95 <= TARGETS[route]


class CableProbe:
    """Keep only timestamps and peaks. No callback ever retains the samples."""

    def __init__(self):
        self.peaks = deque(maxlen=500)

    def measure(self, samples, frames, timing, status):
        self.peaks.append((time.perf_counter(), float(np.max(np.abs(samples))), bool(status)))

    def quiet(self, since):
        tail = [peak for t, peak, _ in tuple(self.peaks) if t >= since]
        if len(tail) < 5:
            raise RuntimeError("CABLE Output did not deliver enough audio")
        if not np.isfinite(tail).all() or max(tail) >= THRESHOLD:
            raise RuntimeError("CABLE Output is in use or did not fall silent after mute")

    def trial(self, start, stop):
        samples = [(t, p, fault) for t, p, fault in tuple(self.peaks) if t >= start]
        if any(fault or not np.isfinite(p) for _, p, fault in samples):
            raise RuntimeError("CABLE Output capture was interrupted. Repeat the measurement.")
        audible = [t for t, peak, _ in samples if peak >= THRESHOLD]
        if len(audible) < max(2, int((stop - start) / 0.04)):
            raise RuntimeError("No sustained cable signal. Check the route and selected voice.")
        first = audible[0]
        gaps = sum(first < t < stop and p < THRESHOLD for t, p, _ in samples)
        return (first - start) * 1000, gaps


def measure_route(route, runtime, cable, probe, trials, blend):
    # Import the WASAPI backend only when explicitly running a hardware test.
    from voicechanger.audio import Live

    live = Live(runtime, pitch=5 if route == "ai" else 0, strength=blend, gain=0.08)
    tick = HOP / RATE
    count = max(20, live.ticks * 6)
    fixture = np.random.default_rng(47).standard_normal((count, HOP, 1), dtype="f") * 0.04
    onsets = []
    gaps = 0
    with TemporaryDirectory() as folder:
        if route == "pads":
            # Do not read the user's board or starter sounds.
            live.board = Board(folder, defaults=folder)
            live.board.monitor = False
            live.board.pads[0] = Pad(
                name="Fixture", samples=fixture.ravel(), end=count * tick, gain=0.08
            ).checked()
        live.start(None, cable["send"], send=True, inject=True)
        try:
            for trial in range(trials + 1):
                probe.quiet(time.perf_counter() - 0.1)
                live.mute(route == "pads")
                start = time.perf_counter()
                if route == "pads" and not live.board.trigger(0, send=True):
                    raise RuntimeError("Pad did not start")
                for i, block in enumerate(fixture):
                    if i:
                        time.sleep(max(0, start + i * tick - time.perf_counter()))
                    live.capture(block, HOP, None, False)
                time.sleep(max(0, start + count * tick - time.perf_counter()))
                stop = time.perf_counter()
                live.mute(True)
                if live.board:
                    live.board.stop_all()
                # Continue presenting input while muted. No previous audio
                # or pending conversion may contaminate the next onset.
                for _ in range(30):
                    live.capture(fixture[0], HOP, None, False)
                    time.sleep(tick)
                if not live.healthy():
                    raise RuntimeError(live.error)
                probe.quiet(time.perf_counter() - 0.1)
                onset, empty = probe.trial(start, stop)
                if trial == 0:
                    baseline = live.misses
                    underruns = live.output_underruns
                    continue
                onsets.append(onset)
                gaps += empty
        finally:
            live.stop()

    p50, p95, passed = summarize(route, onsets)
    print(
        f"{route} ({trials} starts)  p50 {p50:.1f} ms  p95 {p95:.1f} ms  "
        f"target <={TARGETS[route]} ms  {'PASS' if passed else 'FAIL'}  "
        f"dropouts {live.misses - baseline}  output underruns {live.output_underruns - underruns}  "
        f"quiet callbacks during signal {gaps}",
        flush=True,
    )
    return passed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--route", choices=("all", *TARGETS), default="all")
    parser.add_argument("--trials", type=int, default=5)
    parser.add_argument("--ms", type=int, choices=BLOCKS, default=MS)
    parser.add_argument("--effect", choices=EFFECTS, default="radio")
    parser.add_argument("--blend", type=float, default=0)
    args = parser.parse_args()
    if args.trials < 1 or not 0 <= args.blend <= 1:
        parser.error("Use at least one trial and a blend between 0 and 1.")

    import sounddevice as sd

    from voicechanger.audio import devices, stream_options
    from voicechanger.library import voices

    _, _, cable = devices()
    if "send" not in cable or "receive" not in cable:
        raise RuntimeError("Set up the standard VB-CABLE pair before measuring.")
    routes = list(TARGETS) if args.route == "all" else [args.route]
    models = voices() if "ai" in routes else []
    if "ai" in routes and not models:
        parser.error("Prepare an AI voice, or specify --route effects or --route pads.")
    probe = CableProbe()
    passed = True
    with sd.InputStream(callback=probe.measure, **stream_options(cable["receive"], "input")):
        start = time.perf_counter()
        time.sleep(0.4)
        probe.quiet(start)
        for route in routes:
            if route == "ai":
                print(f"AI block {args.ms} ms, index blend {args.blend}", flush=True)
                worker = Runtime(models[0], ms=args.ms, strength=args.blend)
            else:
                if route == "effects":
                    print(f"Effect {args.effect}", flush=True)
                worker = EffectRuntime(args.effect)
            with closing(worker):
                passed &= measure_route(route, worker, cable, probe, args.trials, args.blend)
    if not passed:
        raise SystemExit("One or more routes exceeded the p95 latency target.")


if __name__ == "__main__":
    main()
