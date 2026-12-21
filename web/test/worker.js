import { Decoder } from '../decoder.js';
import { Filter } from '../filter.js';

const url = 'https://stream-master.studio-link.de/metaebene.mp3';
let enabled = true;
let started = false;

async function loadDecoder() {
  const wasm = await fetch('../decoder.wasm');
  if (!wasm.ok) throw Error('decoder');
  const { instance } = await WebAssembly.instantiate(await wasm.arrayBuffer());
  return new Decoder(instance);
}

async function listen() {
  const [decoder, response] = await Promise.all([
    loadDecoder(),
    fetch(url, { cache: 'no-store', credentials: 'omit', referrerPolicy: 'no-referrer' }),
  ]);
  const filter = new Filter();
  if (!response.ok || !response.body) throw Error('offline');
  const reader = response.body.getReader();
  let elapsed = 0, frames = 0, wait = 0;
  for (;;) {
    const before = performance.now();
    const { value, done } = await reader.read();
    const received = performance.now();
    wait = Math.max(wait, received-before);
    if (done) throw Error('offline');
    decoder.push(value, pcm => {
      frames += pcm.length / 2;
      const audio = filter.push(pcm, enabled);
      if (audio.length) self.postMessage({ audio, enabled, active: filter.active, wait }, [audio.buffer]);
    });
    elapsed += performance.now()-received;
    if (frames >= 48000) {
      // Processing ms per second of audio, excluding time spent awaiting fetch.
      self.postMessage({ cost: elapsed*48000/frames, wait });
      elapsed = frames = 0;
    }
  }
}

self.onmessage = event => {
  enabled = event.data;
  if (started) return;
  started = true;
  listen().catch(error => self.postMessage({ error: error.message }));
};
