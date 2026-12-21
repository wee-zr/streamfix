"""Reconstruct missing audio or merge a repeated tail on the 960-sample grid."""

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from scipy.linalg import solve_toeplitz
from scipy.signal import firwin

from .declick import PERIOD

GAP = 64
REPEAT = 448
EDGE = 16
WIDTH = GAP + 2 * EDGE


def fade(n):
    return (0.5 - 0.5 * np.cos(np.pi * (np.arange(n) + 0.5) / n))[:, None]


def similarity(a, b):
    return 2 * (a @ b) / (a @ a + b @ b + 1e-14)


def repeated(left, right, offset=0):
    a = left[-REPEAT + 48 : -36].mean(1)
    b = right[48 : REPEAT - 36].mean(1)
    r = similarity(a, b)
    if r < 0.66:
        return False
    slope = similarity(np.diff(a), np.diff(b))
    # A sustained vowel with a period near 256 can mimic an overlap.
    # Require stronger evidence when the output is running short.
    if offset < -960:
        return (r > 0.975 and slope > 0.55) or (r > 0.85 and slope > 0.87)
    return (r > 0.956 and slope > 0.2) or (r > 0.78 and slope > 0.72)


def predict(left, right, width=WIDTH):
    # Find another interval matching BOTH shoulders of the missing span.
    w = 96
    ref = np.concatenate((left[-w:], right[:w])).mean(1)
    length = 2 * w + width

    def search(x):
        m = x.mean(1)
        win = sliding_window_view(m, length)
        u, v = win[:, :w], win[:, -w:]
        score = (
            2
            * (u @ ref[:w] + v @ ref[w:])
            / (
                np.einsum("ij,ij->i", u, u)
                + np.einsum("ij,ij->i", v, v)
                + ref @ ref
                + 1e-14
            )
        )
        k = np.argmax(score)
        return x[k + w : k + w + width], score[k]

    a, ra = search(left)
    b, rb = search(right)
    weight = 1 / (1 + np.exp(12 * (rb - ra)))
    return a * weight + b * (1 - weight), max(ra, rb)


def lpc(left, right):
    # Minimize total AR residual over the gap, using both boundary conditions.
    order = 36
    r = np.zeros(order + 1)
    for ctx in (left[-360:], right[:360]):
        m = ctx.mean(1) * np.hanning(len(ctx))
        r += np.correlate(m, m, "full")[len(m) - 1 : len(m) + order]
    r[0] = r[0] * 1.0001 + 1e-12
    a = np.r_[1.0, -solve_toeplitz(r[:-1], r[1:])]
    kernel = np.correlate(a, a, "full")
    col = np.pad(kernel[order:], (0, WIDTH - order - 1))
    data = np.vstack((left[-order:], np.zeros((WIDTH, left.shape[1])), right[:order]))
    rhs = np.stack([np.convolve(ch, kernel, "valid") for ch in data.T], 1)
    return solve_toeplitz(col, -rhs).reshape(rhs.shape)


HIGH = firwin(49, 2100, fs=48000, pass_zero=False)
TAPER = np.minimum(
    1, np.minimum(np.arange(WIDTH), np.arange(WIDTH)[::-1])[:, None] / 18
)
TAPER = np.sin(np.pi * TAPER / 2) ** 0.65


def bridge(left, right):
    pre, post = left[:-EDGE], right[EDGE:]
    local = np.vstack((pre[-128:], post[:128]))
    if np.max(np.abs(local)) < 1e-6:
        return np.zeros_like(pre[:WIDTH])
    patch, score = predict(pre, post)
    ar = lpc(pre, post)
    weight = np.clip((score - 0.78) / 0.2, 0, 1)
    w = weight * TAPER**2
    fill = ar * (1 - w) + patch * w
    # Borrow the missing fricative energy from the neighbouring signal.
    u = pre[-WIDTH - 64 : -16]
    v = post[16 : WIDTH + 64]
    high = np.stack([np.convolve(ch, HIGH, "valid") for ch in np.vstack((u.T, v.T))], 1)
    h1, h2 = np.hsplit(high, 2)
    w = fade(WIDTH) * np.pi / 2
    fill += 1.04 * (1 - weight) * TAPER * (np.cos(w) * h1 + np.sin(w) * h2)
    limit = min(1.0, 1.6 * np.max(np.abs(local)))
    return np.clip(fill, -limit, limit)


class Restorer:
    """Streaming dual-channel reconstruction with one block of lookahead.

    rd is the next absolute input sample to emit. offset is emitted - rd.
    Reserve 352 samples before the next grid point for a possible overlap.
    Edits must finish by c + 608 even when correcting the duration.
    """

    def __init__(self):
        self.buf = np.empty((0, 2))
        self.start = self.rd = self.offset = 0
        self.n_repeat = self.n_gap = self.n_pay = 0
        self.next_c = None

    def _x(self, a, b):
        return self.buf[a - self.start : b - self.start]

    def push(self, x, phase, active):
        self.buf = np.concatenate((self.buf, x))
        end = self.start + len(self.buf)
        out = []
        if not active or phase is None:
            self.next_c = None
            stop = end
        else:
            if self.next_c is None or (self.next_c - phase) % PERIOD:
                first = max(self.start + PERIOD, self.rd + 352)
                self.next_c = first + (phase - first) % PERIOD
            while self.next_c + PERIOD <= end:
                c = self.next_c
                self.next_c += PERIOD
                left, right = self._x(c - 896, c), self._x(c, c + 896)
                if (
                    np.max(abs(left[-352:])) < 0.002
                    and np.max(abs(right[:608])) < 0.002
                ):
                    d = int(np.clip(self.offset, -256, 256))
                    out.append(self._x(self.rd, c - 48))
                    w = fade(96)
                    out.append(
                        self._x(c - 48, c + 48) * (1 - w)
                        + self._x(c - 48 + d, c + 48 + d) * w
                    )
                    self.rd = c + 48 + d
                    self.offset -= d
                    self.n_pay += int(d != 0)
                    continue
                if self.offset >= -1600 and repeated(left, right, self.offset):
                    out.append(self._x(self.rd, c - 320))
                    w = fade(192)
                    out.append(left[-320:-128] * (1 - w) + right[128:320] * w)
                    self.rd = c + 320
                    self.offset -= REPEAT
                    self.n_repeat += 1
                else:
                    out.append(self._x(self.rd, c - EDGE))
                    out.append(bridge(left, right))
                    self.rd = c + EDGE
                    self.offset += GAP
                    self.n_gap += 1
                self._balance(c, right, out)
            stop = min(end, self.next_c - 352)
        if stop > self.rd:
            out.append(self._x(self.rd, stop))
            self.rd = stop
        keep = max(self.start, self.rd - 2 * PERIOD)
        self.buf = self.buf[keep - self.start :]
        self.start = keep
        return np.concatenate(out) if out else np.empty((0, 2))

    def _balance(self, c, right, out):
        # Use silence first. Otherwise, crossfade at a locally similar lag
        # after 20 ms of drift, forcing compensation above 33 ms.
        quiet = np.max(abs(right[96:608])) < 0.003
        if (quiet and abs(self.offset) >= 64) or abs(self.offset) > 960:
            # balance at a low-error lag
            s = max(self.rd, c + 96)
            m = right.mean(1)
            k = s - c
            lags = np.arange(128, min(384, 608 - k - 144) + 1)
            windows = sliding_window_view(m[k:], 144)[lags]
            u = m[k : k + 144]
            score = (
                (windows @ u)
                * 2
                / (np.einsum("ij,ij->i", windows, windows) + u @ u + 1e-12)
            )
            d = int(lags[np.argmax(score)])
            if quiet:
                d = min(608 - k - 144, abs(self.offset))
            if quiet or score.max() > 0.72 or abs(self.offset) > 1600:
                out.append(self._x(self.rd, s))
                a, b = s, s + d
                if self.offset < 0:
                    a, b = b, a
                    out.append(self._x(s, a))
                w = fade(144)
                out.append(self._x(a, a + 144) * (1 - w) + self._x(b, b + 144) * w)
                self.rd = b + 144
                self.offset += a - b
                self.n_pay += 1
