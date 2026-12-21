// Feed arbitrary fetch chunks to minimp3. Keep enough compressed data to
// identify a frame even when the connection starts mid-frame.
export class Decoder {
  used = 0;
  synced = false;

  constructor(instance) {
    this.wasm = instance.exports;
    const memory = this.wasm.memory.buffer;
    this.input = new Uint8Array(memory, this.wasm.input_ptr(), 16384);
    this.pcm = new Float32Array(memory, this.wasm.output_ptr(), 2304);
  }

  push(chunk, emit) {
    let pos = 0;
    while (pos < chunk.length) {
      const size = Math.min(chunk.length - pos, this.input.length - this.used);
      this.input.set(chunk.subarray(pos, pos + size), this.used);
      this.used += size;
      pos += size;
      // At 48 kHz, even a 320 kbit/s MPEG-1 frame needs just 961 bytes.
      while (this.used >= (this.synced ? 1536 : 8192)) {
        const count = this.wasm.decode(this.used);
        const consumed = this.wasm.consumed();
        if (count < 0 || consumed <= 0 || consumed > this.used) throw Error('MP3');
        if (count) {
          if (this.wasm.sample_rate() !== 48000 || this.wasm.channels() !== 2) {
            throw Error('format');
          }
          this.synced = true;
          emit(this.pcm.subarray(0, count*2));
        }
        this.input.copyWithin(0, consumed, this.used);
        this.used -= consumed;
      }
    }
  }
}
