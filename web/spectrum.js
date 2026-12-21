// v4.1 ringing suppression, matching cycles._reduce_ringing at 48 kHz.
// A frame has 192 samples (4 ms) and a hop of 48 samples (1 ms).
const N = 192, HOP = 48;
const cos = Float64Array.from({length: N}, (_, k) => Math.cos(2*Math.PI*k/N));
const sin = Float64Array.from({length: N}, (_, k) => Math.sin(2*Math.PI*k/N));
const window = cos.map(x => (1-x)/2);
const order = Uint8Array.from({length: 64}, (_, i) => {
  let index = 0;
  for (let b = 0; b < 6; b++) index = index*2 + ((i >> b) & 1);
  return index;
});

// Three interleaved 64-point transforms followed by a radix-3 stage.
// A worker processes one frame at a time, so scratch space can be reused.
const re = new Float64Array(N), im = new Float64Array(N);
const x = new Float64Array(N), y = new Float64Array(N);
function fft(sign) {
  for (let j = 0; j < 3; j++) {
    const base = j*64;
    for (let i = 0; i < 64; i++) {
      const t = 3*order[i]+j;
      x[base+i] = re[t];
      y[base+i] = im[t];
    }
    for (let size = 2; size <= 64; size *= 2) {
      for (let a = base; a < base+64; a += size) {
        for (let i = 0; i < size/2; i++) {
          const u = a+i, v = u+size/2, k = i*N/size;
          const r = x[v]*cos[k] - sign*y[v]*sin[k];
          const s = y[v]*cos[k] + sign*x[v]*sin[k];
          x[v] = x[u]-r;
          y[v] = y[u]-s;
          x[u] += r;
          y[u] += s;
        }
      }
    }
  }
  for (let k = 0; k < N; k++) {
    const i = k%64, p = 2*k%N;
    re[k] = x[i] + x[64+i]*cos[k] - sign*y[64+i]*sin[k]
                 + x[128+i]*cos[p] - sign*y[128+i]*sin[p];
    im[k] = y[i] + y[64+i]*cos[k] + sign*x[64+i]*sin[k]
                 + y[128+i]*cos[p] + sign*x[128+i]*sin[p];
  }
}

const hz = [0,1000,1500,2000,3000,3800,5500,7000,9500,11000,13500,16000,17000,24000];
const level = [0,0,.16,.47,.29,.135,.105,.1,.106,.135,.229,.31,.25,.1];
const noise = Float64Array.from({length: N/2+1}, (_, k) => {
  const f = k*48000/N;
  let j = 1;
  while (hz[j] < f) j++;
  const fraction = (f-hz[j-1])/(hz[j]-hz[j-1]);
  return (level[j-1] + fraction*(level[j]-level[j-1])) ** 2;
});
const power = new Float64Array(noise.length);
const residual = new Float64Array(960*2);

export function reduceRinging(pcm, start, stepPower) {
  if (!stepPower) return;
  residual.fill(0);
  for (let frame = 0; frame <= 16; frame++) {
    const offset = frame*HOP;
    const strength = stepPower * Math.exp(-(((Math.abs(offset-384)-55)/113)**2));
    // Pack stereo as L+iR. The mirrored bins together give the mean
    // energy of both channels. A common mask preserves stereo balance.
    for (let i = 0; i < N; i++) {
      re[i] = pcm[2*(start+offset+i)] * window[i];
      im[i] = pcm[2*(start+offset+i)+1] * window[i];
    }
    fft(-1);
    for (let i = 0; i <= N/2; i++) {
      const j = (N-i)%N;
      power[i] = (re[i]**2 + im[i]**2 + re[j]**2 + im[j]**2)/4;
    }
    for (let i = 0; i < N; i++) {
      const k = Math.min(i, N-i);
      const smooth = k === 0 || k === N/2 ? power[k]
        : 0.5*power[k] + 0.25*(power[k-1]+power[k+1]);
      const n = noise[k]*strength;
      const removed = n/(n+smooth+1e-14);
      re[i] *= removed;
      im[i] *= removed;
    }
    fft(1);
    for (let i = 0; i < N; i++) {
      const w = window[i]*2/(3*N);
      residual[2*(offset+i)] += re[i]*w;
      residual[2*(offset+i)+1] += im[i]*w;
    }
  }
  for (let i = 0; i < residual.length; i++) pcm[2*start+i] -= residual[i];
}
