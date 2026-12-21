import { test } from 'node:test';
import assert from 'node:assert/strict';
import { PlaybackBuffer } from '../../web/test/buffer.js';

function setup() {
  const starts = [];
  const clock = {
    currentTime: 0,
    createBuffer(channels, n, rate) {
      return {duration:n/rate, getChannelData: () => new Float32Array(n)};
    },
    createBufferSource() {
      return {connect() {}, start(at) {starts.push(at);}};
    }
  };
  const queue = new PlaybackBuffer(clock, {});
  const push = (count, enabled = true) => {
    for (let i=0; i<count; i++) {
      queue.push({audio:new Float32Array(2*7680), enabled, active:enabled});
    }
  };
  return {clock,queue,starts,push};
}

test('wait for actual filtered frames and play in order across a 2.4 s gap', () => {
  const {clock,queue,starts,push} = setup();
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
  const {clock,queue,starts,push} = setup();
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
