"""Hardware integration test. No mic input, speaker output, recording or calls.
Run locally with all chat clients closed and the cable unused.
"""

import time
import numpy as np
import sounddevice as sd
from voicechanger.audio import devices, Live, stream_options
from voicechanger.library import voices
from voicechanger.runtime import Runtime


def main():
    inputs, _, cable = devices()
    assert "send" in cable and "receive" in cable
    mic = next(iter(inputs.values()))
    sd.check_input_settings(
        **{k: v for k, v in stream_options(mic, "input").items() if k not in ("latency", "blocksize")}
    )
    rt = Runtime(voices()[0])
    print("Inference warmup", rt.timings, flush=True)
    peaks = []

    def measure(x, frames, stamp, status):
        peaks.append((time.perf_counter(), float(np.max(np.abs(x)))))

    try:
        with sd.InputStream(callback=measure, **stream_options(cable["receive"], "input")):
            time.sleep(0.4)
            assert peaks and max(p for _, p in peaks) < 0.0001, "Cable is already in use"
            for strength in (0, 0.15):
                live = Live(rt, 5, strength, 0.08)
                rng = np.random.default_rng(47)
                live.start(None, cable["send"], send=True, inject=True)
                t0 = time.perf_counter()
                try:
                    for k in range(400):
                        time.sleep(max(0, t0 + k * 0.01 - time.perf_counter()))
                        # Numeric test fixture, confined to the virtual endpoint.
                        live.capture(0.04 * rng.standard_normal((480, 1), dtype="f"), 480, None, False)
                    live.mute(True)
                    time.sleep(0.4)
                    assert not live.error, live.error
                    arrival = [t - t0 for t, p in peaks if t > t0 and p > 0.0001]
                    print(
                        "Retrieval",
                        strength,
                        "first arrival ms",
                        round(arrival[0] * 1000) if arrival else None,
                        "blocks",
                        len(live.times),
                        "median/p95",
                        np.percentile(live.times, [50, 95]),
                        "misses",
                        live.misses,
                        "muted peak",
                        max(p for t, p in peaks[-10:]),
                        flush=True,
                    )
                    assert len(arrival) > 200, "No sustained signal"
                    assert max(p for _, p in peaks[-10:]) < 0.0001, "Mute leak"
                finally:
                    live.stop()
    finally:
        rt.close()


if __name__ == "__main__":
    main()
