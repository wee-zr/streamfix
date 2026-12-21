"""Pitch-synchronous re-splicing of block boundaries (WSOLA-style).

At every block boundary c the stream content jumps in time (measured: ~64 samples), so voiced
speech gets a phase jump 50x per second (heard as rattle / vibrato). For voiced boundaries we
drop the damaged region [c-a, c+b), continue the previous block periodically (one pitch period
tiled) and cross-fade into the next block at the position where both are in phase. That changes
the length by D (+N*-a-b) or D-T; the choice keeps the accumulated offset near zero. Unvoiced /
quiet boundaries get a short LPC interpolation and are used to pay back the remaining offset.
"""
import numpy as np
from numpy.lib.stride_tricks import sliding_window_view as swv
from .declick import repair_at, PERIOD


def _ncc_lags(x, e, W, lags):
    """ncc between x[e-W:e] and x[e-W-T:e-T] for every T in lags (ascending ints)."""
    ref = x[e - W:e]
    lo, hi = lags[0], lags[-1]
    seg = x[e - W - hi:e - lo]                  # windows start at e-W-T
    win = swv(seg, W)[::-1]                     # row k -> T = lo + k
    num = win @ ref
    den = np.sqrt(np.einsum("ij,ij->i", win, win) * np.dot(ref, ref)) + 1e-12
    return num / den


def _ncc_slide(ext, post, n):
    """ncc of post against ext[N:N+len(post)] for N in 0..n-1."""
    L = len(post)
    win = swv(ext[:n - 1 + L], L)
    num = win @ post
    den = np.sqrt(np.einsum("ij,ij->i", win, win) * np.dot(post, post)) + 1e-12
    return num / den


def _fade(n):
    return 0.5 - 0.5 * np.cos(np.pi * (np.arange(n) + 0.5) / n)


class Splicer:
    def __init__(self, a=24, b=32, lov=96, tmin=80, tmax=480, W=192, head=16,
                 voiced_min=0.80, match_min=0.60, quiet=10 ** (-50 / 20), max_pay=320):
        self.a, self.b, self.lov, self.tmin, self.tmax, self.W, self.head = a, b, lov, tmin, tmax, W, head
        self.voiced_min, self.match_min, self.quiet, self.max_pay = voiced_min, match_min, quiet, max_pay
        self.fl, self.fh = _fade(lov)[:, None], _fade(head)[:, None]
        self.lags = np.arange(tmin, tmax + 1)
        self.reset()

    def reset(self):
        self.buf = np.zeros((0, 2), np.float64)
        self.start = 0          # abs index of buf[0]
        self.rd = 0             # abs index of next input sample to emit
        self.next_c = None
        self.offset = 0         # emitted - consumed (samples)
        self.n_voiced = self.n_lpc = self.n_pay = 0

    @property
    def hist_need(self):
        return self.a + self.W + self.tmax + 8

    def _x(self, i0, i1):
        return self.buf[i0 - self.start:i1 - self.start]

    def _can_splice(self, e):
        # The head fade starts at e, so a preceding push may emit up to e.
        return self.rd <= e

    def push(self, x, phase, active):
        self.buf = np.concatenate([self.buf, np.asarray(x, np.float64)])
        end = self.start + len(self.buf)
        out = []
        if not active or phase is None:
            out.append(self._x(self.rd, end)); self.rd = end; self.next_c = None
            self._trim(); return np.concatenate(out)
        if self.next_c is None or (self.next_c - phase) % PERIOD:
            base = max(self.rd, self.start + self.hist_need) + self.a
            self.next_c = base + ((phase - base) % PERIOD)
        need_fwd = self.b + self.tmax + 2 * self.lov + 8
        while self.next_c + need_fwd <= end:
            c = self.next_c; e = c - self.a
            if not self._can_splice(e):           # previous op ran into this region: plain repair
                self._lpc(c)
            else:
                out.append(self._x(self.rd, e)); self.rd = e
                if not self._voiced(c, out):
                    self._lpc(c)
                    self._payback(c, out)
            self.next_c += PERIOD
        stop = min(end, self.next_c - self.a)
        if stop > self.rd:
            out.append(self._x(self.rd, stop)); self.rd = stop
        self._trim()
        return np.concatenate(out) if out else np.zeros((0, 2))

    # ---------------------------------------------------------------- voiced re-splice
    def _voiced(self, c, out):
        a, b, lov, s0 = self.a, self.b, self.lov, self.start
        e = c - a
        m = self.buf.mean(axis=1)
        ei = e - s0
        if np.sqrt(np.mean(m[ei - self.W:ei] ** 2)) < self.quiet:
            return False
        r = _ncc_lags(m, ei, self.W, self.lags)
        k = int(np.argmax(r))
        # prefer the smallest lag that is nearly as good (avoid octave errors)
        good = np.where(r >= r[k] - 0.03)[0]
        k = int(good[0]) if len(good) else k
        if r[k] < self.voiced_min:
            return False
        T = int(self.lags[k])
        # periodic extension of the previous block (tile last period)
        reps = int(np.ceil((2 * T + lov + self.head) / T)) + 1
        ext = np.tile(self.buf[ei - T:ei], (reps, 1))
        extm = ext.mean(axis=1)
        post = m[c + b - s0:c + b + lov - s0]
        rr = _ncc_slide(extm, post, T)
        Ns = int(np.argmax(rr))
        if rr[Ns] < self.match_min:
            return False
        D1 = Ns - a - b
        cands = [(Ns + T, 0, D1 + T), (Ns, 0, D1)]
        if b + (T - Ns) + 2 * lov < PERIOD - a:
            cands.append((0, T - Ns, D1 - T))
        N, rshift, D = min(cands, key=lambda t: (abs(self.offset + t[2]), abs(t[2])))
        p = c + b + rshift
        S = ext[:N + lov].copy()
        h = self.head
        S[:h] = self._x(e, e + h) * (1 - self.fh) + S[:h] * self.fh
        S[N:N + lov] = S[N:N + lov] * (1 - self.fl) + self._x(p, p + lov) * self.fl
        out.append(S)
        self.rd = p + lov
        self.offset += D
        self.n_voiced += 1
        return True

    # ---------------------------------------------------------------- fallback & payback
    def _lpc(self, c):
        ci = c - self.start
        for ch in range(2):
            col = self.buf[:, ch]
            repair_at(col, ci, lo=-6, hi=10, ctx=256)
        self.n_lpc += 1

    def _payback(self, c, out):
        if self.offset == 0:
            return
        s = c + 200
        R = min(abs(self.offset), self.max_pay)
        if self.rd > s:
            return
        out.append(self._x(self.rd, s))
        if self.offset > 0:   # we emitted too much: skip R input samples
            S = self._x(s, s + self.lov) * (1 - self.fl) + self._x(s + R, s + R + self.lov) * self.fl
            self.rd = s + R + self.lov; self.offset -= R
        else:                 # emitted too little: repeat R samples
            S = self._x(s, s + self.lov) * (1 - self.fl) + self._x(s - R, s - R + self.lov) * self.fl
            self.rd = s - R + self.lov; self.offset += R
        out.append(S)
        self.n_pay += 1

    def _trim(self):
        keep = self.rd - (self.hist_need + self.max_pay + 2 * PERIOD)
        if keep > self.start:
            self.buf = self.buf[keep - self.start:]
            self.start = keep
