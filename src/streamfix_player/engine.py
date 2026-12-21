"""Streaming filters and PortAudio playback."""

import threading
import time

import numpy as np
from .declick import PERIOD, LiveTracker, repair_at
from .restore import Restorer
from .splice import Splicer
from .decoder import SR

CTX = 384  # LPC context samples on each side
MIN_CONF = 4.0  # grid must stand out this much before we touch anything
PREFILL_S = 1.5  # playback jitter buffer
FADE = 240  # 5 ms


class SimpleProcessor:
    def __init__(self, lo, hi):
        self.lo, self.hi = lo, hi
        self.enabled = True
        self.reset()

    def reset(self):
        self.tracker = LiveTracker(SR)
        self.buf = np.zeros((0, 2), np.float32)
        self.buf_start = 0  # absolute index of buf[0]
        self.emitted = 0  # absolute index of next sample to output
        self.next_b = None  # absolute index of next boundary to repair
        self.phase = None
        self.fixed = 0

    def push(self, x):
        """x: float32 [n,2]. Returns processed samples ready for output."""
        self.tracker.feed(x.mean(axis=1).astype(np.float64))
        self.buf = np.concatenate([self.buf, x])
        end = self.buf_start + len(self.buf)
        ph, conf = self.tracker.phase()
        active = self.enabled and self.tracker.running and conf > MIN_CONF
        if active:
            if self.phase != ph:
                self.phase = ph
                self.next_b = None
            if self.next_b is None:
                b = self.emitted - self.lo
                self.next_b = b + ((ph - b) % PERIOD)
            # repair every boundary whose right context has arrived
            while self.next_b + self.hi + CTX <= end:
                c = self.next_b - self.buf_start
                if c + self.lo - CTX >= 0:
                    for ch in range(2):
                        col = self.buf[:, ch].astype(np.float64)
                        if repair_at(col, c, lo=self.lo, hi=self.hi, ctx=CTX):
                            self.buf[:, ch] = col
                            self.fixed += 1
                self.next_b += PERIOD
            ready_until = (
                self.next_b + self.lo
            )  # don't emit samples of a pending boundary
        else:
            self.next_b = None
            ready_until = end
        ready_until = min(ready_until, end)
        out = self.buf[
            self.emitted - self.buf_start : ready_until - self.buf_start
        ].copy()
        self.emitted = max(self.emitted, ready_until)
        # keep only the history needed as left context
        keep_from = max(self.buf_start, self.emitted - 2 * CTX - PERIOD)
        self.buf = self.buf[keep_from - self.buf_start :]
        self.buf_start = keep_from
        self.status = (ph, conf, active)
        return out

    def finish(self):
        return self.buf[self.emitted - self.buf_start :]


class SpliceProcessor:
    """v2: pitch-synchronous re-splicing (see splice.py)."""

    def __init__(self):
        self.enabled = True
        self.reset()

    def reset(self):
        self.tracker = LiveTracker(SR)
        self.sp = Splicer()
        self.status = (0, 0.0, False)

    @property
    def fixed(self):
        return self.sp.n_voiced + self.sp.n_lpc

    def push(self, x):
        self.tracker.feed(x.mean(axis=1).astype(np.float64))
        ph, conf = self.tracker.phase()
        active = self.enabled and self.tracker.running and conf > MIN_CONF
        self.status = (ph, conf, active)
        return self.sp.push(x, ph, active).astype(np.float32)

    def finish(self):
        return self.sp.push(np.empty((0, 2)), None, False).astype(np.float32)


class RestoreProcessor(SpliceProcessor):
    """v3 uses the same streaming interface as v2."""

    def reset(self):
        self.tracker = LiveTracker(SR)
        self.sp = Restorer()
        self.status = (0, 0.0, False)

    @property
    def fixed(self):
        return self.sp.n_gap + self.sp.n_repeat


class CycleProcessor(RestoreProcessor):
    """Fixed-duration speech filter with a short acquisition buffer."""

    def __init__(self, *, refine=True):
        self.refine = refine
        super().__init__()

    def reset(self):
        from .cycles import Cycles

        self.tracker = LiveTracker(SR)
        self.sp = Cycles(refine=self.refine)
        self.status = (0, 0.0, False)

    def push(self, x):
        self.tracker.feed(x.mean(axis=1).astype(np.float64))
        phase, conf = self.tracker.phase()
        active = self.enabled and self.tracker.running and conf > MIN_CONF
        y = self.sp.push(x, phase, active, searching=self.enabled and not active)
        self.status = (phase, conf, self.sp.synced)
        return y.astype(np.float32)

    def finish(self):
        phase = self.sp.phase
        return self.sp.push(
            np.empty((0, 2)), phase, self.enabled and phase is not None, final=True
        ).astype(np.float32)


class Player:
    def __init__(self, device):
        self.q = np.zeros((0, 2), np.float32)
        self.lock = threading.Lock()
        self.playing = False
        self.draining = False
        self.under = 0
        self.hardware_under = 0
        self.fading_in = False
        self.ramp = np.linspace(0, 1, FADE, dtype=np.float32)[:, None]
        self.stream = None
        self.start(device)

    def start(self, device):
        """Open an output without discarding queued audio or resetting the filter."""
        import sounddevice as sd

        stream = sd.OutputStream(
            samplerate=SR,
            channels=2,
            dtype="float32",
            device=device,
            blocksize=1024,
            callback=self.cb,
        )
        try:
            self.fading_in = True
            stream.start()
        except BaseException:
            stream.close()
            raise
        self.stream = stream

    def close(self):
        stream, self.stream = self.stream, None
        if stream is not None:
            try:
                stream.abort()
            finally:
                stream.close()

    def drain(self, stopped):
        """Play the last part of a finite input, even if shorter than prefill."""
        with self.lock:
            self.playing = bool(len(self.q))
            self.draining = True
        while self.buffered() and not stopped():
            time.sleep(0.02)
        if not stopped() and self.stream is not None:
            self.stream.stop()

    def cb(self, outdata, frames, t, status):
        if status and status.output_underflow:
            self.hardware_under += 1
        with self.lock:
            if not self.playing:
                outdata.fill(0)
                return
            n = min(frames, len(self.q))
            outdata[:n] = self.q[:n]
            self.q = self.q[n:]
            k = min(n, FADE)
            if self.fading_in and k:
                outdata[:k] *= self.ramp[:k]
                self.fading_in = False
            if (not self.draining and len(self.q) < FADE) or not len(self.q):
                if k:
                    outdata[n - k : n] *= self.ramp[:k][::-1]
                outdata[n:] = 0
                self.under += int(not self.draining)
                self.playing = False

    def write(self, x):
        # The producer waits at 3.5 s. Preserve every frame of a decoder burst.
        with self.lock:
            self.q = np.concatenate([self.q, x])
            if not self.playing and len(self.q) >= PREFILL_S * SR:
                self.playing = True
                self.fading_in = True

    def buffered(self):
        with self.lock:
            return len(self.q) / SR
