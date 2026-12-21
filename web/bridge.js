// Gap reconstruction shared by both channels. All indices except fir()
// count stereo frames, with samples interleaved as left/right pairs.
const WIDTH = 78, ORDER = 104;
const array = n => new Float64Array(n);
const clamp = (x, lo, hi) => Math.max(lo, Math.min(hi, x));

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

// Score candidates against both shoulders of the missing interval.
function search(m, pre, post, start, end) {
  let score = -Infinity, pos = 0;
  for (let k = start + 96; k <= end - 96 - WIDTH; k++) {
    let dot = 0, power = 0;
    for (let i = 0; i < 96; i++) {
      const a = m[k-96+i], b = m[k+WIDTH+i];
      const u = m[pre-96+i], v = m[post+i];
      dot += a*u + b*v;
      power += a*a + b*b + u*u + v*v;
    }
    const s = 2*dot / (power + 1e-14);
    if (s > score) { score = s; pos = k; }
  }
  return {score, pos};
}

// Hamming-windowed high-pass, normalized at Nyquist like firwin(47).
export function highpass(hz) {
  const taps = array(47);
  let gain = 0;
  for (let i = 0; i < taps.length; i++) {
    const x = (i-23)*Math.PI;
    taps[i] = (i === 23 ? 1-hz/24000 : -Math.sin(x*hz/24000)/x)
      * (0.54 - 0.46*Math.cos(2*Math.PI*i/46));
    gain += (i%2 ? 1 : -1)*taps[i];
  }
  return taps.map(v => v/gain);
}

export function fir(samples, start, stride, taps) {
  let sum = 0;
  for (let j = 0; j < 47; j++) sum += samples[start+j*stride]*taps[j];
  return sum;
}

// Compute the forward/backward covariance of the 105-sample windows.
// Moving down a diagonal only changes one product per end of each context.
const size = ORDER+1;
const q = array(size*size);
function predictor(m, pre, post) {
  const a = pre-448, b = post, rows = 448-ORDER;
  for (let lag = 0; lag <= ORDER; lag++) {
    let v = 0;
    for (let k = 0; k < rows; k++) v += m[a+k]*m[a+k+lag]+m[b+k]*m[b+k+lag];
    for (let i = 0; i <= ORDER-lag; i++) {
      q[(i+lag)*size+i] = v;
      if (i === ORDER-lag) break;
      const l = a+i, r = b+i;
      v += m[l+rows]*m[l+rows+lag] + m[r+rows]*m[r+rows+lag]
         - m[l]*m[l+lag] - m[r]*m[r+lag];
    }
  }
  const ridge = 1e-4*(q[0]+q[q.length-1])+1e-12;
  // Store the symmetrized matrix in the unused upper triangle before
  // overwriting the lower triangle with its Cholesky factor.
  for (let i = 0; i <= ORDER; i++) {
    for (let j = i; j <= ORDER; j++) {
      if (j === i && i > ORDER/2) continue;
      const value = q[j*size+i]+q[(ORDER-i)*size+ORDER-j];
      q[i*size+j] = value;
      if (j === i) q[(ORDER-i)*size+ORDER-i] = value;
    }
  }
  const coeff = array(size);
  coeff[0] = 1;
  for (let i = 1; i <= ORDER; i++) {
    const row = i*size;
    let v = -q[i];
    for (let j = 1; j <= i; j++) {
      let d = q[j*size+i];
      for (let k = 1; k < j; k++) d -= q[row+k]*q[j*size+k];
      if (j === i) q[row+i] = Math.sqrt(d+ridge);
      else {
        q[row+j] = d/q[j*size+j];
        v -= q[row+j]*coeff[j];
      }
    }
    coeff[i] = v/q[row+i];
  }
  for (let i = ORDER; i > 0; i--) {
    for (let j = i+1; j <= ORDER; j++) coeff[i] -= q[j*size+i]*coeff[j];
    coeff[i] /= q[i*size+i];
  }
  return coeff;
}

function interpolate(pcm, mono, pre, post) {
  const kernel = array(size);
  correlate(predictor(mono, pre, post), kernel, ORDER);
  return [0, 1].map(ch => {
    const rhs = array(WIDTH);
    for (let i = 0; i < WIDTH; i++) {
      for (let j = i+1; j <= ORDER; j++) {
        rhs[i] -= pcm[(pre+i-j)*2+ch]*kernel[j];
        rhs[WIDTH-1-i] -= pcm[(post+j-i-1)*2+ch]*kernel[j];
      }
    }
    return solve(kernel, rhs);
  });
}

function deviation(x) {
  let sum = 0, power = 0;
  for (let i = 0; i < x.length; i++) {
    sum += x[i];
    power += x[i]*x[i];
  }
  return Math.sqrt(Math.max(0, power/x.length-(sum/x.length)**2));
}

const fricative = highpass(2550);
const taper = array(WIDTH).map((_, i) =>
  Math.sin(Math.min(1, i/18, (WIDTH-1-i)/18)*Math.PI/2)**1.1);

// Bound the borrowed high frequencies by the median of twelve neighbouring
// blocks, so a single click does not get copied into a reconstructed gap.
function texture(pcm, pre, post) {
  const energy = array(12), edges = array(960);
  for (let i = 0; i < 480; i++) {
    const pos = (i < 240 ? pre-286+i : post+i-240)*2;
    for (let ch = 0; ch < 2; ch++) {
      const v = fir(pcm, pos+ch, 2, fricative);
      edges[2*i+ch] = v;
      energy[Math.floor(i/40)] += v*v/80;
    }
  }
  energy.sort();
  const cap = 2.8*(energy[5]+energy[6])/2+1e-10;
  const high = array(WIDTH*2);
  let power = 0;
  for (let i = 0; i < WIDTH; i++) {
    const angle = i*Math.PI/(2*(WIDTH-1));
    for (let ch = 0; ch < 2; ch++) {
      const v = edges[(142+i)*2+ch]*Math.cos(angle) + edges[(260+i)*2+ch]*Math.sin(angle);
      high[2*i+ch] = v;
      power += v*v;
    }
  }
  power /= high.length;
  if (power > cap) {
    const gain = Math.sqrt(cap/power);
    for (let i = 0; i < high.length; i++) high[i] *= gain;
  }
  return high;
}

export function bridge(pcm, m, center) {
  const pre = center-7, post = center+7;
  const local = array(720), limit = [0, 0], out = array(WIDTH*2);
  local.set(pcm.subarray(2*(pre-180), 2*pre));
  local.set(pcm.subarray(2*post, 2*(post+180)), 360);
  for (let i = 0; i < local.length; i++) {
    limit[i%2] = Math.min(1, Math.max(limit[i%2], 1.7*Math.abs(local[i])));
  }
  if (Math.max(...limit) < 1e-6) return out;
  const ar = interpolate(pcm, m, pre, post);
  if (!ar.every(channel => channel.every(Number.isFinite))) {
    for (let i = 0; i < WIDTH; i++) {
      const w = (i+1)/(WIDTH+1);
      for (let ch = 0; ch < 2; ch++) out[2*i+ch] =
        pcm[2*(pre-1)+ch]*(1-w) + pcm[2*post+ch]*w;
    }
    return out;
  }
  const left = search(m, pre, post, Math.max(0,center-912), pre);
  const right = search(m, pre, post, post, Math.min(m.length,center+912));
  const mix = 1/(1+Math.exp(12*(right.score-left.score)));
  const weight = clamp((Math.max(left.score,right.score)-0.79)/0.2, 0, 1);
  const high = texture(pcm, pre, post);
  const ratio = deviation(high)/(deviation(local)+1e-9);
  const gain = (1-weight)*1.02*Math.min(1, 0.61+ratio*1.6);
  for (let i = 0; i < WIDTH; i++) {
    for (let ch = 0; ch < 2; ch++) {
      const patch = pcm[(left.pos+i)*2+ch]*mix + pcm[(right.pos+i)*2+ch]*(1-mix);
      const v = ar[ch][i] + weight*taper[i]*(patch-ar[ch][i]) + gain*taper[i]*high[2*i+ch];
      out[2*i+ch] = clamp(v, -limit[ch], limit[ch]);
    }
  }
  return out;
}

// Conservative 16-sample fallback from declick.repair_at for an isolated
// discontinuity in a cycle without a reliable overlap.
function extrapolate(x) {
  const r = array(25);
  correlate(x.map((v,i) => v*(0.5-0.5*Math.cos(2*Math.PI*i/319))), r, 24);
  if (r[0] <= 1e-12) return null;
  r[0] *= 1.001;
  const a = solve(r, r.subarray(1));
  const result = array(40);
  result.set(x.subarray(296));
  for (let i = 24; i < 40; i++) {
    for (let j = 0; j < 24; j++) result[i] += a[j]*result[i-j-1];
  }
  return result.subarray(24);
}

export function repairJump(pcm, center) {
  for (let ch = 0; ch < 2; ch++) {
    const left = array(320), right = array(320);
    let l = 0, r = 0, limit = 0;
    for (let i = 0; i < 320; i++) {
      left[i] = pcm[2*(center-328+i)+ch];
      right[i] = pcm[2*(center+327-i)+ch];
      l += left[i]**2;
      r += right[i]**2;
      if (i >= 256) limit = Math.max(limit, 2*Math.abs(left[i]), 2*Math.abs(right[i]));
    }
    if (Math.max(l,r) < 320e-8) continue;
    const fwd = extrapolate(left), back = extrapolate(right);
    if (!fwd || !back) continue;
    const fill = fwd.map((v,i) => {
      const w = 0.5-0.5*Math.cos(Math.PI*(i+0.5)/16);
      return v*(1-w)+back[15-i]*w;
    });
    const good = fill.every(v => Math.abs(v) <= limit);
    for (let i = 0; i < 16; i++) pcm[(center-8+i)*2+ch] =
      good ? fill[i] : left[319] + (i+1)/17*(right[319]-left[319]);
  }
}
