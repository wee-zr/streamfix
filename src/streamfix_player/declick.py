"""Grid-locked declicker for periodic block-boundary discontinuities (e.g. every 960 samples)."""
import numpy as np
from scipy import signal
from scipy.linalg import solve_toeplitz

PERIOD = 960


class PhaseTracker:
    """Finds the position of the artifact within the PERIOD grid from the signal itself."""

    def __init__(self, sr, period=PERIOD, decay=0.995):
        self.period = period
        self.acc = np.zeros(period)
        self.decay = decay  # per block of `period` samples -> ~4 s memory at 20 ms
        self.b, self.a = signal.butter(4, 6000 / (sr / 2), "high")
        self.zi = None
        self.pos = 0  # absolute sample index of next incoming sample
        self.blocks = 0

    def feed(self, x):
        if self.zi is None:
            self.zi = signal.lfilter_zi(self.b, self.a) * 0
        hp, self.zi = signal.lfilter(self.b, self.a, x, zi=self.zi)
        d = np.abs(hp)
        # normalise per block so loud passages don't dominate
        idx = (np.arange(len(x)) + self.pos) % self.period
        prof = np.bincount(idx, weights=d, minlength=self.period)
        n = len(x) / self.period
        self.acc = self.acc * (self.decay ** n) + prof / (np.mean(d) + 1e-9)
        self.pos += len(x)
        self.blocks += n

    def phase(self):
        """Returns (phase, confidence). Phase is the grid offset of the step (abs index % period)."""
        # The HP filter delays/rings a bit: smooth and take max
        a = self.acc
        sm = np.convolve(np.concatenate([a[-3:], a, a[:3]]), np.ones(3) / 3, "same")[3:-3]
        p = int(np.argmax(sm))
        conf = sm[p] / (np.median(sm) + 1e-12)
        return p, conf


def _lpc(seg, order):
    seg = seg * np.hanning(len(seg))
    r = np.correlate(seg, seg, "full")[len(seg) - 1 : len(seg) + order]
    if r[0] <= 1e-12:
        return None
    r = r.copy(); r[0] *= 1.001  # regularise
    try:
        return solve_toeplitz(r[:-1], r[1:])
    except Exception:
        return None


def _extrap(ctx, a, n):
    p = len(a)
    buf = np.zeros(p + n); buf[:p] = ctx[-p:]
    for i in range(n):
        buf[p + i] = np.dot(a, buf[p + i - 1 :: -1][:p]) if i + p - 1 >= p - 1 else 0
    return buf[p:]


def repair_at(x, c, lo=-6, hi=10, ctx=384, order=24, thresh=1e-4):
    """Replace x[c+lo : c+hi] in place with forward/backward LPC interpolation (mono 1-D array)."""
    g0, g1 = c + lo, c + hi
    if g0 - ctx < 0 or g1 + ctx > len(x):
        return False
    left = x[g0 - ctx : g0]; right = x[g1 : g1 + ctx]
    if np.sqrt(np.mean(left ** 2)) < thresh and np.sqrt(np.mean(right ** 2)) < thresh:
        return False
    n = g1 - g0
    af = _lpc(left, order); ab = _lpc(right[::-1], order)
    if af is None or ab is None:
        return False
    fwd = _extrap(left, af, n)
    bwd = _extrap(right[::-1], ab, n)[::-1]
    w = 0.5 - 0.5 * np.cos(np.pi * (np.arange(n) + 0.5) / n)  # 0 -> 1
    fill = fwd * (1 - w) + bwd * w
    # guard against unstable extrapolation
    lim = 2 * max(np.max(np.abs(left[-64:])), np.max(np.abs(right[:64])))
    if not np.all(np.isfinite(fill)) or np.max(np.abs(fill)) > lim:
        fill = np.linspace(left[-1], right[0], n + 2)[1:-1]
    x[g0:g1] = fill
    return True


def repair_buffer(x, phase, start_abs, period=PERIOD, **kw):
    """Repair every grid boundary fully inside x (2-D [n, ch]). start_abs = absolute index of x[0]."""
    first = (phase - start_abs) % period
    cnt = 0
    for c in range(first, x.shape[0], period):
        for ch in range(x.shape[1]):
            cnt += repair_at(x[:, ch], c, **kw)
    return cnt


class LiveTracker(PhaseTracker):
    """Keep long-term stability but check for a new grid every ~400 ms."""

    def __init__(self, sr):
        super().__init__(sr)
        self.recent = np.zeros(self.period)
        self.window = 0
        self.locked = None
        self.misses = 0
        self.energy = 0.0

    @property
    def running(self):
        return self.locked is not None

    def feed(self, x):
        prev = self.acc
        n = len(x) / self.period
        super().feed(x)
        self.recent += self.acc - prev * self.decay**n
        self.window += n
        self.energy += x @ x
        if self.window < 20:
            return
        a = self.recent
        sm = (np.roll(a, -1) + a + np.roll(a, 1)) / 3
        p = int(np.argmax(sm))
        floor = np.median(sm)
        strong = sm[p] > max(8 * floor, 24)
        if self.locked is not None:
            around = sm[(self.locked + np.arange(-6, 7)) % self.period].max()
            if strong and sm[p] > 2.5 * around:
                self.acc = a.copy()
                self.locked = p
                self.misses = 0
            elif floor > 2 and around < 2.5 * floor and self.energy > .01**2 * self.window * self.period:
                self.misses += 1
                if self.misses >= 3:
                    self.acc.fill(0)
                    self.blocks = 0
                    self.locked = None
                    self.misses = 0
            else:
                self.misses = 0
        elif strong:
            self.locked = p
        self.window = 0
        self.recent.fill(0)
        self.energy = 0.0

    def phase(self):
        p, conf = super().phase()
        if self.locked is None and self.blocks > 100 and conf > 4:
            self.locked = p
        if self.locked is not None:
            if min((p-self.locked)%self.period,(self.locked-p)%self.period) > 6 and conf > 4:
                self.locked = p
            p = self.locked
        return p, conf
