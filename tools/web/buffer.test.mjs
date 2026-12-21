import { test } from 'node:test';
import assert from 'node:assert/strict';
import { PlaybackBuffer } from '../../web/test/buffer.js';

function setup(stable = false) {
  const starts = [];
  const buffers = [];
  const clock = {
    currentTime: 0,
    createBuffer(channels, n, rate) {
      const data = Array.from({length:channels}, () => new Float32Array(n));
      buffers.push(data);
      return {duration:n/rate, getChannelData: ch => data[ch]};
    },
    createBufferSource() {
      return {connect() {}, start(at) {starts.push(at);}};
    }
  };
  const queue = new PlaybackBuffer(clock, {}, stable);
  const push = (count, enabled = true) => {
    for (let i=0; i<count; i++) {
      queue.push({audio:new Float32Array(2*7680), enabled, active:enabled});
    }
  };
  return {clock,queue,starts,push,buffers};
}

test('quick start at one second, no repeated audio or gain steps between packets', () => {
  const {queue,starts,buffers} = setup();
  for (const n of [1152,1152,45695,1]) {
    assert.equal(starts.length,0);
    queue.push({audio:new Float32Array(n*2).fill(1), enabled:true, active:false});
  }
  assert.equal(starts.length,4);
  assert.ok(Math.abs(queue.end-starts[0]-1)<1e-10);
  const left = buffers.flatMap(b => Array.from(b[0]));
  assert.equal(left[0],0);
  assert.equal(left[1440],0.5);
  assert.ok(left.every((x,i) => i===0 || x>=left[i-1]));
  assert.ok(left.slice(2880).every(x=>x===1));
  for (const b of buffers) assert.deepEqual(b[0],b[1]);
});

test('an early slow delivery selects the longer reserve before playing', () => {
  const {queue,starts,push} = setup();
  push(2);
  queue.push({audio:new Float32Array(2*7680),wait:800});
  push(16);
  assert.equal(starts.length,0);
  push(1);
  assert.equal(starts.length,20);
  assert.equal(queue.underruns,0);
});

test('first quick start underrun returns to the stable reserve', () => {
  const {clock,queue,starts,push} = setup();
  push(7);
  clock.currentTime = 3;
  push(19);
  assert.equal(queue.target,3.2);
  assert.equal(starts.length,7);
  push(1);
  assert.equal(starts.length,27);
  assert.equal(queue.underruns,1);
});

test('stable mode waits for actual filtered frames and plays in order across a 2.4 s gap', () => {
  const {clock,queue,starts,push} = setup(true);
  push(2);
  clock.currentTime = 3;
  push(17);
  assert.equal(starts.length,0);
  push(1);
  assert.equal(starts.length,20);
  assert.equal(queue.current(), null);
  clock.currentTime += 2.4;
  assert.equal(queue.current().active,true);
  push(15,false);
  assert.equal(queue.underruns,0);
  for (let i=1;i<starts.length;i++) assert.ok(Math.abs(starts[i]-starts[i-1]-0.16)<1e-8);
  clock.currentTime = starts[20]+0.01;
  assert.equal(queue.current().enabled,false);
});

test('one starvation increases prefill once and restarts only after refill', () => {
  const {clock,queue,starts,push} = setup(true);
  push(20);
  clock.currentTime = 4;
  assert.equal(queue.current(),null);
  assert.equal(queue.current(),null);
  push(29);
  assert.equal(starts.length,20);
  assert.equal(queue.underruns,1);
  push(1);
  assert.equal(starts.length,50);
  for (let i=0;i<5;i++) {
    clock.currentTime += 10;
    push(40);
    assert.equal(queue.target,6.4);
  }
  assert.equal(queue.underruns,6);
});

test('a late callback with audio still scheduled does not insert a new delay', () => {
  const {clock,queue,starts,push} = setup();
  push(20);
  clock.currentTime = queue.end-0.018;
  const end = queue.end;
  push(1);
  assert.equal(starts[20],end);
  assert.equal(queue.underruns,0);
});
