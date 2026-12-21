import { test } from 'node:test';
import assert from 'node:assert/strict';
import { Filter } from '../../web/filter.js';
import { bridge } from '../../web/bridge.js';
import { reduceRinging } from '../../web/spectrum.js';

test('spectral correction leaves a zero step unchanged', () => {
  const pcm = Float64Array.from({ length: 1920 }, (_,i) => Math.sin(i*0.154));
  const original = pcm.slice();
  reduceRinging(pcm, 0, 0);
  assert.deepEqual(pcm, original);
});

test('short high-frequency burst over speech is reduced with stereo balance intact', () => {
  const pcm = new Float64Array(1920);
  let before = 0, after = 0;
  for (let i = 0; i < 960; i++) {
    const t = i-480;
    const burst = 0.002*Math.sin(2*Math.PI*t*12500/48000)*Math.exp(-0.5*((t-55)/55)**2);
    pcm[2*i] = 0.2*Math.sin(t*Math.PI/48)+burst;
    pcm[2*i+1] = -0.7*pcm[2*i];
    before += burst*burst;
  }
  reduceRinging(pcm, 0, (0.5**2+0.35**2)/2);
  for (let i = 0; i < 960; i++) {
    after += (pcm[2*i]-0.2*Math.sin((i-480)*Math.PI/48))**2;
    assert.ok(Math.abs(pcm[2*i+1]+0.7*pcm[2*i]) < 1e-12);
  }
  assert.ok(after < 0.35**2*before);
});

test('an isolated click is not repeated as a fricative', () => {
  const m = new Float64Array(896);
  m[448+90] = 0.35;
  const pcm = Float32Array.from({length: 1792}, (_, i) => m[i>>1]);
  assert.ok(bridge(pcm,m,448).every(v => Math.abs(v) < 0.005));
});

test('bypass and end of stream drain all pending audio exactly once', () => {
  const filter = new Filter();
  const pcm = Float32Array.from({length: 68000}, (_,i) => Math.sin(i*0.013)*0.01);
  const a = filter.push(pcm.subarray(0,66000));
  const b = filter.push(pcm.subarray(66000,67000), false);
  const c = filter.push(pcm.subarray(67000));
  const d = filter.finish();
  assert.deepEqual(Float32Array.of(...a,...b,...c,...d), pcm);
  assert.equal(filter.finish().length, 0);
});
