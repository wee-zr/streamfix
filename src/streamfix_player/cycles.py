"""Fixed-duration speech repair for the 48 kHz, 960-sample stream defect.

Seven missing 64-sample spans balance one 448-sample overlap. The overlap
moves around within the cycle. Resolve its position before editing anything.
"""

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from scipy.linalg import cho_factor, cho_solve, solve_toeplitz
from scipy.signal import firwin, lfilter

from .declick import PERIOD, repair_at
from .restore import GAP, REPEAT, fade, predict

COUNT = 8
SPAN = COUNT * PERIOD
HALF = PERIOD // 2
LOOK = 432
EDGE = 7
WIDTH = GAP + 2 * EDGE
ORDER = 104
OVERLAP_FADE = fade(256)
DETAIL = firwin(47, 1700, fs=48000, pass_zero=False)
FRICATIVE = firwin(47, 2550, fs=48000, pass_zero=False)
RINGING = firwin(47, 3800, fs=48000, pass_zero=False)
T = np.arange(WIDTH)[:, None]
TAPER = np.sin(np.minimum(1, np.minimum(T, WIDTH - 1 - T) / 18) * np.pi / 2) ** 1.1
ANGLE = T / (WIDTH - 1) * np.pi / 2
# Mild attenuation of high-frequency pre/post echo just outside each gap.
RADIUS = np.arange(-218, 218)
DIST = np.abs(RADIUS + 0.5) - 0.5
DAMP = (
    0.105
    * np.sin(np.clip((DIST - 32) / 16, 0, 1) * np.pi / 2) ** 2
    * np.exp(-np.maximum(DIST - 48, 0) / 85)
)[:, None]


def _corr(a, b):
    return 2 * (a * b).sum(-1) / ((a * a + b * b).sum(-1) + 1e-12)


def evidence(frames):
    """Compare two copies of the putative overlap away from the seam.
    A periodic vowel can match in waveform alone, so check fine detail too.
    """
    z = frames.mean(2)
    a, b = z[:, 80:440], z[:, 528:888]
    h = lfilter(DETAIL, [1.0], z, axis=1)
    return (
        0.28 * _corr(a, b)
        + 0.28 * _corr(np.diff(a), np.diff(b))
        + 0.44 * _corr(h[:, 103:463], h[:, 551:911])
    )


def find_start(scores):
    """Center a cycle on the circular mean of confident repeat positions."""
    power = np.maximum(scores - 0.48, 0) ** 2
    v = power @ np.exp(2j * np.pi * np.arange(len(scores)) / COUNT)
    if np.count_nonzero(power) < 2 or abs(v) < max(0.01, 0.24 * power.sum()):
        return None
    return int(np.rint(np.angle(v) * COUNT / (2 * np.pi) - (COUNT - 1) / 2)) % COUNT


def _interpolate(left, right):
    # Fit one regularized forward/backward predictor, solve for the missing
    # samples in each channel separately. Never replace stereo with mid.
    rows = np.ascontiguousarray(
        np.vstack(
            [
                sliding_window_view(x.mean(1), ORDER + 1)
                for x in (left[-448:], right[:448])
            ]
        )
    )
    q = rows.T @ rows
    q += q[::-1, ::-1].copy()
    q.flat[:: ORDER + 2] += 1e-4 * q[0, 0] + 1e-12
    a = np.r_[
        1.0,
        -cho_solve(
            cho_factor(q[1:, 1:], check_finite=False), q[0, 1:], check_finite=False
        ),
    ]
    kernel = np.correlate(a, a, "full")
    data = np.vstack((left[-ORDER:], np.zeros((WIDTH, left.shape[1])), right[:ORDER]))
    rhs = np.stack([np.convolve(ch, kernel, "valid") for ch in data.T], 1)
    return solve_toeplitz(kernel[ORDER : ORDER + WIDTH], -rhs).reshape(rhs.shape)


def _filter(x, kernel, mode):
    return np.stack([np.convolve(ch, kernel, mode) for ch in x.T], 1)


def bridge(left, right, *, refine=True):
    pre, post = left[:-EDGE], right[EDGE:]
    local = np.vstack((pre[-180:], post[:180]))
    limit = np.minimum(1.0, 1.7 * np.max(np.abs(local), axis=0))
    if limit.max() < 1e-6:
        return np.zeros_like(pre[:WIDTH])
    try:
        fill = _interpolate(pre, post)
    except np.linalg.LinAlgError:
        fill = None
    if fill is None or not np.isfinite(fill).all():
        return np.linspace(pre[-1], post[0], WIDTH + 2)[1:-1]
    patch, score = predict(pre, post, width=WIDTH)
    weight = np.clip((score - 0.79) / 0.2, 0, 1)
    fill += weight * TAPER * (patch - fill)
    # Reuse neighbouring fricative texture, less on voiced vowels where
    # the pitch-matched patch already explains much of the signal.
    a = _filter(pre[-WIDTH - 66 : -20], FRICATIVE, "valid")
    b = _filter(post[20 : WIDTH + 66], FRICATIVE, "valid")
    high = a * np.cos(ANGLE) + b * np.sin(ANGLE)
    if refine:
        # A click next to a gap should not be replayed as a fricative.
        # Estimate sustained high-band energy from 12 short blocks.
        edges = np.vstack(
            (
                _filter(pre[-286:], FRICATIVE, "valid"),
                _filter(post[:286], FRICATIVE, "valid"),
            )
        )
        energy = np.mean(edges.reshape(12, 40, -1) ** 2, axis=(1, 2))
        cap = 2.8 * np.median(energy) + 1e-10
        level = np.mean(high**2)
        if level > cap:
            high *= np.sqrt(cap / level)
    ratio = np.std(high) / (np.std(local) + 1e-9)
    fill += (1 - weight) * TAPER * high * 1.02 * min(1, 0.61 + ratio * 1.6)
    return np.clip(fill, -limit, limit)


def _jumps(frames):
    diff = np.diff(frames[:, 350:610], axis=1)
    return (
        np.mean(diff[:, 129] ** 2, axis=1) > 9 * np.mean(diff**2, axis=(1, 2)) + 1e-10
    )


def _quiet_join(y):
    # If multiple steps are certain but no copy matches, try shortening
    # the expanded cycle only in a quiet or nearly identical interval.
    skip = REPEAT + GAP
    win = 320
    diff = np.sum((y[:-skip] - y[skip:]) ** 2, axis=1)
    total = np.r_[0.0, np.cumsum(diff)]
    cost = total[win:] - total[:-win]
    i = int(cost.argmin())
    if cost[i] > 0.12 * win * np.sum(y * y) / len(y):
        return None
    w = fade(win)
    mix = y[i : i + win] * (1 - w) + y[i + skip : i + skip + win] * w
    return np.vstack((y[:i], mix, y[i + skip + win :]))


# Estimated magnitude of the short noise burst around a unit step, measured
# on the 48 kHz stream. Keep the low voice band untouched. A 192-sample
# Hann window spans 4 ms and advances by 1 ms. The outer frames taper
# the correction to zero before the next possible repair.
_WINDOW = np.hanning(193)[:-1]
_STEP_SPECTRUM = np.interp(
    np.fft.rfftfreq(len(_WINDOW), 1 / 48000),
    [
        0,
        1000,
        1500,
        2000,
        3000,
        3800,
        5500,
        7000,
        9500,
        11000,
        13500,
        16000,
        17000,
        24000,
    ],
    [0, 0, 0.16, 0.47, 0.29, 0.135, 0.105, 0.1, 0.106, 0.135, 0.229, 0.31, 0.25, 0.1],
)
_OFFSETS = np.arange(-8, 9) * 48
_ENVELOPE = np.exp(-0.5 * ((np.abs(_OFFSETS) - 55) / 113) ** 2)[:, None]
_NOISE_POWER = (_STEP_SPECTRUM * _ENVELOPE) ** 2


def _reduce_ringing(region, delta):
    """Apply a soft, stereo-linked spectral attenuation around a repaired gap."""
    frames = sliding_window_view(region, len(_WINDOW), axis=0)[::48]
    spectrum = np.fft.rfft(frames * _WINDOW, axis=2)
    power = np.mean(spectrum.real**2 + spectrum.imag**2, axis=1)
    noise = _NOISE_POWER * np.mean(delta**2)
    # Include adjacent bins to protect strong voice harmonics.
    power[:, 1:-1] = 0.5 * power[:, 1:-1] + 0.25 * (power[:, 2:] + power[:, :-2])
    removed = noise / (noise + power + 1e-14)
    # Four overlapping squared Hann windows sum to 3/2. Subtract only
    # the estimated residual so an unmodified frequency stays unchanged.
    residual = np.fft.irfft(spectrum * removed[:, None, :], axis=2) * _WINDOW * (2 / 3)
    for k in range(4):
        seq = residual[k::4].transpose(0, 2, 1).reshape(-1, region.shape[1])
        region[k * 48 : k * 48 + len(seq)] -= seq


class Cycles:
    def __init__(self, *, refine=True):
        self.refine = refine
        self.buf = np.empty((0, 2))
        self.start = self.rd = 0
        self.n_gap = self.n_repeat = self.n_join = 0
        self.phase = None
        self.synced = False
        self.misses = 0

    def _render(self, c, best):
        cursor = c
        parts = []
        centers = []
        for k in range(COUNT):
            t = c + HALF + k * PERIOD
            if k == best:
                parts.append(self.buf[cursor : t - 352])
                w = OVERLAP_FADE
                parts.append(
                    (1 - w) * self.buf[t - 352 : t - 96]
                    + w * self.buf[t + 96 : t + 352]
                )
                cursor = t + 352
            else:
                parts.append(self.buf[cursor : t - EDGE])
                parts.append(
                    bridge(
                        self.buf[max(0, t - HALF - LOOK) : t],
                        self.buf[t : t + HALF + LOOK],
                        refine=self.refine,
                    )
                )
                center = (
                    HALF + GAP // 2 + k * (PERIOD + GAP) - (REPEAT + GAP) * (k > best)
                )
                centers.append((center, t))
                cursor = t + EDGE
        parts.append(self.buf[cursor : c + SPAN])
        y = np.concatenate(parts)
        for t, pos in centers:
            region = y[t - 218 : t + 218]
            region -= DAMP * _filter(region, RINGING, "same")
            if self.refine:
                _reduce_ringing(
                    y[t - HALF : t + HALF], self.buf[pos] - self.buf[pos - 1]
                )
        return y

    def _group(self, c):
        frames = self.buf[c : c + SPAN].reshape(COUNT, PERIOD, 2)
        score = evidence(frames)
        best = int(np.argmax(score))
        if score[best] >= 0.36:
            self.misses = 0
            self.n_repeat += 1
            self.n_gap += COUNT - 1
            return self._render(c, best)
        self.misses += 1
        jumps = _jumps(frames)
        if jumps.sum() >= 3:
            joined = _quiet_join(self._render(c, COUNT))
            if joined is not None:
                self.n_join += 1
                self.n_gap += COUNT
                return joined
        result = frames.copy()
        for i in np.flatnonzero(jumps):
            for ch in result[i].T:
                repair_at(ch, HALF, lo=-8, hi=8, ctx=320)
        return result.reshape(-1, 2)

    def push(self, x, phase, active, *, searching=False, final=False):
        """Keep up to four cycles while acquiring lock. Emit full cycles
        thereafter. rd tracks the first unplayed sample within buf.
        """

        self.buf = np.concatenate((self.buf, x))
        out = []
        cursor = self.rd
        if not active or phase is None:
            self.phase = None
            self.synced = False
            self.rd = max(self.rd, len(self.buf) - (4 * SPAN if searching else 0))
        elif phase != self.phase:
            self.phase = phase
            self.synced = False
        while active and phase is not None:
            if not self.synced:
                # The tracker peaks one sample after the discontinuity.
                self.rd += (phase - 1 - HALF - self.start - self.rd) % PERIOD
                if self.rd + 4 * SPAN > len(self.buf):
                    break
                frames = self.buf[self.rd : self.rd + 4 * SPAN].reshape(-1, PERIOD, 2)
                offset = find_start(evidence(frames))
                if offset is None or _jumps(frames).sum() < 3:
                    self.rd += SPAN
                    continue
                self.rd += offset * PERIOD
                self.synced = True
                self.misses = 0
            if self.rd + SPAN + (0 if final else LOOK) > len(self.buf):
                break
            out.append(self.buf[cursor : self.rd])
            out.append(self._group(self.rd))
            self.rd += SPAN
            cursor = self.rd
            if self.misses >= 3:
                self.synced = False
        if final:
            self.rd = len(self.buf)
            self.synced = False
        # Keep a fixed amount of history regardless of decoder packet size.
        self.rd = min(self.rd, len(self.buf))
        out.append(self.buf[cursor : self.rd])
        discard = max(self.rd - LOOK, 0)
        self.start += discard
        self.buf = self.buf[discard:].copy()
        self.rd -= discard
        return np.concatenate(out)
