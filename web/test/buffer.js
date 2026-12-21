// Buffer decoded stereo by sample count. A timer alone can't tell us whether
// Safari has received enough data, especially after v4.1 re-acquires its grid.
const RATE = 48000;
const QUICK = 1;
const STABLE = 3.2;
const MAX_TARGET = 6.4;
const FADE = Math.round(0.06*RATE);

export class PlaybackBuffer {
  pending = [];
  queued = 0;
  timeline = [];
  underruns = 0;
  end = 0;
  fadePosition = 0;

  constructor(context, output, stable = false) {
    this.context = context;
    this.output = output;
    this.target = stable ? STABLE : QUICK;
  }

  get seconds() {
    return this.queued / RATE + Math.max(0, this.end - this.context.currentTime);
  }

  // Use the playback clock, independent of the order in which the UI thread
  // receives source.onended events. Count each true starvation just once.
  current() {
    const now = this.context.currentTime;
    if (this.end && this.end <= now) {
      this.underruns++;
      this.target = Math.min(MAX_TARGET, Math.max(STABLE, this.target + 1.6));
      this.end = 0;
      this.fadePosition = 0;
      this.timeline.length = 0;
    }
    while (this.timeline.length > 1 && this.timeline[1].start <= now) this.timeline.shift();
    const first = this.timeline[0];
    return first && first.start <= now ? first : null;
  }

  push({audio, enabled, active, wait = 0}) {
    const n = audio.length/2;
    if (!n) return;
    this.current();
    // A long wait between network chunks while filling is an early warning.
    // Never pause audio that is already playing to enlarge the reserve.
    if (!this.end && wait >= 700) this.target = Math.max(this.target, STABLE);
    const buffer = this.context.createBuffer(2, n, RATE);
    const left = buffer.getChannelData(0), right = buffer.getChannelData(1);
    for (let i = 0; i < n; i++) {
      // Fade a single continuous timeline, even if the first packet is tiny.
      const gain = this.fadePosition < FADE
        ? 0.5 - 0.5*Math.cos(Math.PI*this.fadePosition++/FADE) : 1;
      left[i] = audio[2*i]*gain;
      right[i] = audio[2*i+1]*gain;
    }
    this.pending.push({buffer,enabled,active});
    this.queued += n;
    if (!this.end && this.queued < Math.round(RATE*this.target)) return;
    if (!this.end) this.end = this.context.currentTime + 0.06;
    for (const block of this.pending) {
      const node = this.context.createBufferSource();
      node.buffer = block.buffer;
      node.connect(this.output);
      node.onended = () => node.disconnect();
      node.start(this.end);
      this.timeline.push({start:this.end, enabled:block.enabled, active:block.active});
      this.end += block.buffer.duration;
    }
    this.pending.length = this.queued = 0;
  }
}
