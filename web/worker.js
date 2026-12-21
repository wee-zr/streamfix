import { Decoder } from './decoder.js';
import { Filter } from './filter-v3.js';

const url = 'https://stream-master.studio-link.de/metaebene.mp3';
let enabled = true;
let started = false;

async function listen() {
  const wasm = await fetch('./decoder.wasm');
  if (!wasm.ok) throw Error('decoder');
  const { instance } = await WebAssembly.instantiate(await wasm.arrayBuffer());
  const decoder = new Decoder(instance);
  const filter = new Filter();
  const response = await fetch(url, { cache: 'no-store', credentials: 'omit', referrerPolicy: 'no-referrer' });
  if (!response.ok || !response.body) throw Error('offline');
  const reader = response.body.getReader();
  for (;;) {
    const { value, done } = await reader.read();
    if (done) throw Error('offline');
    decoder.push(value, pcm => {
      const audio = filter.push(pcm, enabled);
      if (audio.length) self.postMessage({ audio, enabled, active: filter.active }, [audio.buffer]);
    });
  }
}

self.onmessage = event => {
  enabled = event.data;
  if (started) return;
  started = true;
  listen().catch(error => self.postMessage({ error: error.message }));
};
