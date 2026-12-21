// Port of LiveTracker and Restorer v3. Positions count stereo frames at 48 kHz.
// Work on the original timeline, before Web Audio resamples for the speakers.
const PERIOD = 960;
const WIDTH = 96;
const ORDER = 36;
const array = n => new Float64Array(n);
const clamp = (x, lo, hi) => Math.max(lo, Math.min(hi, x));
const fade = (i, n) => 0.5 - 0.5 * Math.cos(Math.PI * (i + 0.5) / n);
const grid = x => ((x % PERIOD) + PERIOD) % PERIOD;
const B = [0.3468218078469381, -1.3872872313877525, 2.080930847081629,
           -1.3872872313877525, 0.3468218078469381];
const A = [1, -1.968427786938518, 1.735860709208886, -0.7244708295073623, 0.1203895998962444];

function peak(profile) {
  const smooth = array(PERIOD);
  let p = 0;
  for (let i = 0; i < PERIOD; i++) {
    smooth[i] = (profile[grid(i - 1)] + profile[i] + profile[grid(i + 1)]) / 3;
    if (smooth[i] > smooth[p]) p = i;
  }
  const sorted = smooth.slice().sort();
  const floor = (sorted[479] + sorted[480]) / 2;
  return { smooth, p, floor, confidence: smooth[p] / (floor + 1e-12) };
}

class Tracker {
  acc = array(PERIOD);
  recent = array(PERIOD);
  state = array(5);
  window = 0;
  energy = 0;
  blocks = 0;
  misses = 0;
  phase = null;

  feed(pcm, pos) {
    const profile = array(PERIOD);
    const z = this.state;
    const count = pcm.length / 2;
    let sum = 0;
    for (let i = 0; i < count; i++) {
      const x = Math.fround((pcm[2*i] + pcm[2*i+1]) * 0.5);
      const y = z[0] + B[0] * x;
      for (let j = 1; j <= 4; j++) z[j-1] = z[j] + B[j] * x - A[j] * y;
      profile[(pos + i) % PERIOD] += Math.abs(y);
      sum += Math.abs(y);
      this.energy += x*x;
    }
    const decay = 0.995 ** (count / PERIOD);
    for (let i = 0; i < PERIOD; i++) {
      const d = profile[i] / (sum / count + 1e-9);
      this.acc[i] = this.acc[i] * decay + d;
      this.recent[i] += d;
    }
    this.blocks += count / PERIOD;
    this.window += count;
    if (this.window >= 20 * PERIOD) this.checkRecent();
    const { p, confidence } = peak(this.acc);
    if (confidence > 4) {
      if (this.phase === null) {
        if (this.blocks > 100) this.phase = p;
      } else if (Math.min(grid(p - this.phase), grid(this.phase - p)) > 6) {
        this.phase = p;
      }
    }
    return confidence > 4 ? this.phase : null;
  }

  checkRecent() {
    const { smooth, p, floor } = peak(this.recent);
    const strong = smooth[p] > Math.max(8 * floor, 24);
    if (this.phase === null) {
      if (strong) this.phase = p;
    } else {
      let around = 0;
      for (let j = -6; j <= 6; j++) around = Math.max(around, smooth[grid(this.phase + j)]);
      if (strong && smooth[p] > 2.5 * around) {
        this.acc.set(this.recent);
        this.phase = p;
        this.misses = 0;
      } else if (floor > 2 && around < 2.5 * floor && this.energy > 0.0001 * this.window) {
        if (++this.misses >= 3) {
          this.acc.fill(0);
          this.blocks = this.misses = 0;
          this.phase = null;
        }
      } else this.misses = 0;
    }
    this.window = this.energy = 0;
    this.recent.fill(0);
  }
}

// Levinson recursion for a symmetric positive definite Toeplitz system.
function solve(column, rhs) {
  const n = rhs.length;
  const x = array(n), a = array(n), prev = array(n);
  let error = column[0];
  x[0] = rhs[0] / error;
  for (let k = 1; k < n; k++) {
    let residual = rhs[k], reflection = column[k];
    for (let j = 1; j <= k; j++) {
      residual -= column[j] * x[k-j];
      if (j < k) reflection -= column[k-j] * a[j];
    }
    a[k] = reflection / error;
    prev.set(a);
    for (let j = 1; j < k; j++) a[j] -= a[k] * prev[k-j];
    error *= 1 - a[k] * a[k];
    x[k] = residual / error;
    for (let j = 0; j < k; j++) x[j] -= a[k-j] * x[k];
  }
  return x;
}

function correlate(data, out, order) {
  for (let lag = 0; lag <= order; lag++) {
    let sum = 0;
    for (let i = lag; i < data.length; i++) sum += data[i] * data[i-lag];
    out[lag] += sum;
  }
}

function lpc(pcm, mono, pre, post) {
  const r = array(ORDER + 1), window = array(360);
  for (const start of [pre - 360, post]) {
    for (let i = 0; i < 360; i++) window[i] = mono[start+i] * (0.5 - 0.5*Math.cos(2*Math.PI*i/359));
    correlate(window, r, ORDER);
  }
  r[0] = r[0] * 1.0001 + 1e-12;
  const a = array(ORDER + 1);
  a[0] = 1;
  a.set(solve(r, r.subarray(1)).map(x => -x), 1);
  const kernel = array(WIDTH);
  correlate(a, kernel, ORDER);
  return [0, 1].map(ch => {
    const rhs = array(WIDTH);
    for (let i = 0; i < ORDER; i++) {
      for (let j = i + 1; j <= ORDER; j++) {
        rhs[i] -= pcm[(pre+i-j)*2+ch] * kernel[j];
        rhs[WIDTH-1-i] -= pcm[(post+j-i-1)*2+ch] * kernel[j];
      }
    }
    return solve(kernel, rhs);
  });
}

// Score candidates against both shoulders of the missing interval.
function search(m, pre, post, start, end) {
  let score = -Infinity, pos = 0;
  for (let k = start + WIDTH; k <= end - 2*WIDTH; k++) {
    let dot = 0, power = 0;
    for (let i = 0; i < WIDTH; i++) {
      const a = m[k-WIDTH+i], b = m[k+WIDTH+i];
      const u = m[pre-WIDTH+i], v = m[post+i];
      dot += a*u + b*v;
      power += a*a + b*b + u*u + v*v;
    }
    const s = 2*dot / (power + 1e-14);
    if (s > score) { score = s; pos = k; }
  }
  return {score, pos};
}

// Equivalent to scipy.signal.firwin(49, 2100, fs=48000, pass_zero=False).
const high = array(49);
let gain = 0;
for (let i = 0; i < 49; i++) {
  const x = (i-24)*Math.PI;
  high[i] = (i === 24 ? 1 - 4200/48000 : -Math.sin(x*4200/48000)/x)
    * (0.54 - 0.46*Math.cos(2*Math.PI*i/48));
  gain += (i % 2 ? -1 : 1) * high[i];
}
for (let i = 0; i < 49; i++) high[i] /= gain;

function peakLevel(pcm, start, end) {
  let max = 0;
  for (let i = start*2; i < end*2; i++) max = Math.max(max, Math.abs(pcm[i]));
  return max;
}

function bridge(pcm, m, c, out, dest) {
  const pre = c-16, post = c+16;
  const max = Math.max(peakLevel(pcm, pre-128, pre), peakLevel(pcm, post, post+128));
  if (max < 1e-6) return;
  const limit = Math.min(1, 1.6*max);
  const left = search(m, pre, post, c-896, pre);
  const right = search(m, pre, post, post, c+896);
  const mix = 1 / (1 + Math.exp(12 * (right.score - left.score)));
  const weight = clamp((Math.max(left.score, right.score) - 0.78) / 0.2, 0, 1);
  const ar = lpc(pcm, m, pre, post);
  for (let i = 0; i < WIDTH; i++) {
    const taper = Math.sin(Math.PI/2 * Math.min(1, i/18, (WIDTH-1-i)/18)) ** 0.65;
    const w = weight*taper*taper;
    const angle = fade(i, WIDTH)*Math.PI/2;
    for (let ch = 0; ch < 2; ch++) {
      const patch = pcm[(left.pos+i)*2+ch]*mix + pcm[(right.pos+i)*2+ch]*(1-mix);
      let h1 = 0, h2 = 0;
      for (let j = 0; j < high.length; j++) {
        h1 += high[j] * pcm[(pre-160+i+j)*2+ch];
        h2 += high[j] * pcm[(post+16+i+j)*2+ch];
      }
      const fill = ar[ch][i]*(1-w) + patch*w +
        1.04*(1-weight)*taper*(Math.cos(angle)*h1 + Math.sin(angle)*h2);
      out[(dest+i)*2+ch] = Number.isFinite(fill) ? clamp(fill, -limit, limit) : 0;
    }
  }
}

function similarity(m, a, b, n, slope = false) {
  let dot = 0, power = 0;
  for (let i = slope ? 1 : 0; i < n; i++) {
    const x = m[a+i] - (slope ? m[a+i-1] : 0);
    const y = m[b+i] - (slope ? m[b+i-1] : 0);
    dot += x*y;
    power += x*x + y*y;
  }
  return 2*dot / (power + 1e-14);
}

function repeated(m, c, offset) {
  const r = similarity(m, c-400, c+48, 364);
  if (r < 0.66) return false;
  const slope = similarity(m, c-400, c+48, 364, true);
  if (offset < -960) return (r > 0.975 && slope > 0.55) || (r > 0.85 && slope > 0.87);
  return (r > 0.956 && slope > 0.2) || (r > 0.78 && slope > 0.72);
}

export class Filter {
  tracker = new Tracker();
  history = new Float32Array(0);
  start = 0;
  read = 0;
  next = null;
  offset = 0;
  gaps = 0;
  repeats = 0;
  active = false;

  // One interleaved MP3 frame per call. Keep two periods of left context
  // and reserve 352 frames before each possible edit in the output.
  push(frame, enabled = true) {
    const base = this.start;
    const phase = this.tracker.feed(frame, base + this.history.length/2);
    this.active = enabled && phase !== null;
    const pcm = new Float32Array(this.history.length + frame.length);
    pcm.set(this.history);
    pcm.set(frame, this.history.length);
    const end = pcm.length/2;
    const out = new Float32Array(pcm.length*2);
    let read = this.read - base, written = 0;
    function copy(stop) {
      if (stop <= read) return;
      out.set(pcm.subarray(2*read, 2*stop), written*2);
      written += stop - read;
      read = stop;
    }
    const crossfade = (a, b, n) => {
      copy(a);
      for (let i = 0; i < n; i++) {
        const w = fade(i, n);
        for (let ch = 0; ch < 2; ch++) {
          out[written*2+ch] = pcm[(a+i)*2+ch]*(1-w) + pcm[(b+i)*2+ch]*w;
        }
        written++;
      }
      read = b+n;
      this.offset += a-b;
    };

    if (!this.active) {
      this.next = null;
      copy(end);
    } else {
      const m = array(end);
      for (let i = 0; i < end; i++) m[i] = (pcm[i*2] + pcm[i*2+1])/2;
      if (this.next === null || grid(this.next - phase)) {
        const first = Math.max(base + PERIOD, this.read + 352);
        this.next = first + grid(phase - first);
      }
      while (this.next + PERIOD <= base + end) {
        const c = this.next - base;
        this.next += PERIOD;
        if (peakLevel(pcm, c-352, c+608) < 0.002) {
          crossfade(c-48, c-48 + clamp(this.offset, -256, 256), 96);
          continue;
        }
        if (this.offset >= -1600 && repeated(m, c, this.offset)) {
          crossfade(c-320, c+128, 192);
          this.repeats++;
        } else {
          copy(c-16);
          bridge(pcm, m, c, out, written);
          written += WIDTH;
          read = c+16;
          this.offset += 64;
          this.gaps++;
        }
        // Pay back accumulated duration changes in quiet or similar regions.
        const quiet = peakLevel(pcm, c+96, c+608) < 0.003;
        const drift = Math.abs(this.offset);
        if ((quiet && drift >= 64) || drift > 960) {
          const s = Math.max(read, c+96), maxLag = c+608-s-144;
          let d = Math.min(maxLag, drift), best = -Infinity;
          if (!quiet) {
            for (let lag = 128; lag <= Math.min(384, maxLag); lag++) {
              const score = similarity(m, s, s+lag, 144);
              if (score > best) { best = score; d = lag; }
            }
          }
          if (quiet || best > 0.72 || drift > 1600) {
            if (this.offset < 0) crossfade(s+d, s, 144);
            else crossfade(s, s+d, 144);
          }
        }
      }
      copy(Math.min(end, this.next - base - 352));
    }
    this.read = base + read;
    const discard = Math.max(0, read - 2*PERIOD);
    this.history = pcm.slice(2*discard);
    this.start += discard;
    return out.slice(0, written*2);
  }
}
