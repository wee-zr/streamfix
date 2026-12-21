// Port of LiveTracker and Cycles v4.1. Positions count stereo frames at 48 kHz.
// Work on the original timeline, before Web Audio resamples for the speakers.
import { bridge, repairJump, fir, highpass } from './bridge.js';
import { reduceRinging } from './spectrum.js';

const PERIOD = 960;
const COUNT = 8, HALF = PERIOD/2, SPAN = COUNT*PERIOD, LOOK = 432, EDGE = 7;
const array = n => new Float64Array(n);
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

const detail = highpass(1700), ringing = highpass(3800);
const damp = array(436).map((_, i) => {
  const distance = Math.abs(i-217.5)-0.5;
  return 0.105 * Math.sin(Math.max(0, Math.min(1, (distance-32)/16))*Math.PI/2)**2
    * Math.exp(-Math.max(distance-48, 0)/85);
});

// Compare both copies away from the seam. Derivatives and fine detail
// disambiguate actual repetitions from vowels of similar pitch.
function evidence(m, start) {
  let dot = 0, power = 0, slope = 0, delta = 0, fine = 0, energy = 0;
  for (let i = start+80; i < start+440; i++) {
    const a = m[i], b = m[i+448];
    const u = fir(m, i-23, 1, detail), v = fir(m, i+448-23, 1, detail);
    dot += a*b;
    power += a*a+b*b;
    fine += u*v;
    energy += u*u+v*v;
    if (i > start+80) {
      const da = a-m[i-1], db = b-m[i+447];
      slope += da*db;
      delta += da*da+db*db;
    }
  }
  return 0.56*dot/(power+1e-12) + 0.56*slope/(delta+1e-12) + 0.88*fine/(energy+1e-12);
}

function jump(pcm, start) {
  let sum = 0, center = 0;
  for (let i = 350; i < 609; i++) {
    const t = 2*(start+i);
    const diff = (pcm[t+2]-pcm[t])**2 + (pcm[t+3]-pcm[t+1])**2;
    sum += diff;
    if (i === 479) center = diff;
  }
  return center/2 > 9*sum/(259*2)+1e-10;
}

function findStart(pcm, m, start) {
  let real = 0, imag = 0, total = 0, count = 0, jumps = 0;
  for (let i = 0; i < 4*COUNT; i++) {
    const p = start+i*PERIOD;
    if (jump(pcm, p)) jumps++;
    const strength = Math.max(evidence(m,p)-0.48, 0)**2;
    if (!strength) continue;
    count++;
    real += strength*Math.cos(2*Math.PI*i/COUNT);
    imag += strength*Math.sin(2*Math.PI*i/COUNT);
    total += strength;
  }
  if (jumps < 3 || count < 2 || Math.hypot(real,imag) < Math.max(0.01,0.24*total)) return null;
  const pos = Math.atan2(imag,real)*COUNT/(2*Math.PI)-(COUNT-1)/2;
  // Match numpy.rint at half-way positions.
  const nearest = Math.round(pos);
  return ((nearest-pos === 0.5 && nearest%2 ? nearest-1 : nearest)+COUNT)%COUNT;
}

function mix(pcm, a, b, n) {
  const out = array(n*2);
  for (let i = 0; i < n; i++) {
    const w = fade(i,n);
    for (let ch = 0; ch < 2; ch++) {
      out[2*i+ch] = pcm[2*(a+i)+ch]*(1-w) + pcm[2*(b+i)+ch]*w;
    }
  }
  return out;
}

function render(pcm, m, start, best) {
  // 7 gaps of +64 and one overlap of -448 leave the duration unchanged.
  // With no reliable overlap we try all eight gaps, then a quiet join.
  const out = array((SPAN + (best === COUNT ? 512 : 0))*2);
  let cursor = start, written = 0;
  const centers = [];
  function append(values) {
    out.set(values, written*2);
    written += values.length/2;
  }
  for (let k = 0; k < COUNT; k++) {
    const pos = start+HALF+k*PERIOD;
    const edge = k === best ? 352 : EDGE;
    append(pcm.subarray(2*cursor, 2*(pos-edge)));
    if (k === best) append(mix(pcm, pos-352, pos+96, 256));
    else {
      centers.push([written+39, pos]);
      append(bridge(pcm, m, pos));
    }
    cursor = pos+edge;
  }
  append(pcm.subarray(2*cursor, 2*(start+SPAN)));
  const padded = array((436+46)*2);
  for (const [center, pos] of centers) {
    const begin = (center-218)*2;
    padded.set(out.subarray(begin, begin+872), 46);
    for (let i = 0; i < 872; i++) out[begin+i] -= damp[i>>1]*fir(padded,i,2,ringing);
    const dl = pcm[2*pos]-pcm[2*pos-2], dr = pcm[2*pos+1]-pcm[2*pos-1];
    reduceRinging(out, center-HALF, (dl*dl+dr*dr)/2);
  }
  return out;
}

function quietJoin(y) {
  const total = array(SPAN+1);
  let energy = 0, cost = Infinity, at = 0;
  for (let i = 0; i < y.length; i++) energy += y[i]*y[i];
  for (let i = 0; i < SPAN; i++) {
    const a = i*2;
    total[i+1] = total[i] + ((y[a]-y[a+1024])**2 + (y[a+1]-y[a+1025])**2);
    if (i < 319) continue;
    const v = total[i+1]-total[i-319];
    if (v < cost) { cost = v; at = i-319; }
  }
  if (cost > 0.12*320*energy/(y.length/2)) return null;
  y.set(mix(y, at, at+512, 320), 2*at);
  y.copyWithin(2*(at+320), 2*(at+832));
  return y.subarray(0, 2*SPAN);
}

export class Filter {
  tracker = new Tracker();
  history = new Float32Array(0);
  start = 0;
  read = 0;
  phase = null;
  active = false;
  misses = 0;
  gaps = 0;
  repeats = 0;
  joins = 0;

  group(pcm, m, start) {
    let best = 0, score = -Infinity;
    for (let k = 0; k < COUNT; k++) {
      const s = evidence(m, start+k*PERIOD);
      if (s > score) { best = k; score = s; }
    }
    if (score >= 0.36) {
      this.misses = 0;
      this.repeats++;
      this.gaps += COUNT-1;
      return render(pcm, m, start, best);
    }
    this.misses++;
    const jumps = [];
    for (let k = 0; k < COUNT; k++) {
      if (jump(pcm,start+k*PERIOD)) jumps.push(k);
    }
    if (jumps.length >= 3) {
      const joined = quietJoin(render(pcm, m, start, COUNT));
      if (joined) {
        this.joins++;
        this.gaps += COUNT;
        return joined;
      }
    }
    const result = Float64Array.from(pcm.subarray(2*start,2*(start+SPAN)));
    for (const k of jumps) repairJump(result, k*PERIOD+HALF);
    return result;
  }

  push(frame, enabled = true, final = false) {
    const pos = this.start + this.history.length/2;
    const phase = final ? this.phase : this.tracker.feed(frame, pos);
    const pcm = new Float32Array(this.history.length + frame.length);
    pcm.set(this.history);
    pcm.set(frame, this.history.length);
    const end = pcm.length/2;
    let read = this.read;
    if (!enabled || phase === null) {
      this.phase = null;
      this.active = false;
      read = Math.max(read, end - (enabled ? 4*SPAN : 0));
    } else if (this.phase !== phase) {
      this.phase = phase;
      this.active = false;
    }

    // Only construct the mono analysis signal when there is enough context.
    let m, out;
    while (enabled && phase !== null) {
      if (!this.active) read += grid(phase-1-HALF-this.start-read);
      const required = this.active ? SPAN+(final ? 0 : LOOK) : 4*SPAN;
      if (read+required > end) break;
      if (!m) {
        m = array(end);
        for (let i = 0; i < end; i++) m[i] = (pcm[i*2]+pcm[i*2+1])/2;
      }
      if (!this.active) {
        const offset = findStart(pcm,m,read);
        if (offset === null) {
          read += SPAN;
          continue;
        }
        read += offset*PERIOD;
        this.active = true;
        this.misses = 0;
      }
      out ??= pcm.slice(this.read*2);
      out.set(this.group(pcm,m,read), (read-this.read)*2);
      read += SPAN;
      if (this.misses >= 3) this.active = false;
    }
    if (final) {
      read = end;
      this.active = false;
    }
    read = Math.min(end,read);
    const discard = Math.max(0,read-LOOK);
    this.start += discard;
    this.history = pcm.slice(2*discard);
    const emitted = out ? out.slice(0,2*(read-this.read)) : pcm.slice(2*this.read,2*read);
    this.read = read-discard;
    return emitted;
  }

  finish() {
    return this.push(new Float32Array(0), true, true);
  }
}
