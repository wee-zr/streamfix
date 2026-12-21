import { PlaybackBuffer } from './buffer.js?start=2';

const play = document.querySelector('#play');
const toggle = document.querySelector('#filter');
const prefill = document.querySelector('#prefill');
const state = document.querySelector('#state');
const canvas = document.querySelector('canvas');
const pen = canvas.getContext('2d');
const ink = getComputedStyle(canvas).getPropertyValue('--ink').trim();
const motion = matchMedia('(prefers-reduced-motion: reduce)');
let context, worker, analyser, watchdog, retry, queue, monitor;
let longestWait = 0, cost = null, received = false;
let tappedAt, firstStart;
const stats = Object.fromEntries(['delay','reserve','target','gaps','wait','cost'].map(id =>
  [id,document.getElementById(id)]));
const seconds = n => n.toFixed(1).replace('.',',') + ' s';
let animation, lastDraw = 0;
const waveform = new Float32Array(1024);

function draw(now = 0) {
  if (analyser && !motion.matches) {
    animation = requestAnimationFrame(draw);
    if (now && now - lastDraw < 50) return;
    lastDraw = now;
  }
  const w = canvas.clientWidth, h = canvas.clientHeight;
  const scale = Math.min(3, devicePixelRatio);
  if (canvas.width !== Math.round(w*scale) || canvas.height !== Math.round(h*scale)) {
    canvas.width = Math.round(w*scale);
    canvas.height = Math.round(h*scale);
  }
  pen.setTransform(scale, 0, 0, scale, 0, 0);
  pen.clearRect(0, 0, w, h);
  const live = analyser && !motion.matches && queue?.current();
  if (live) analyser.getFloatTimeDomainData(waveform);
  pen.lineWidth = 3;
  pen.lineCap = 'round';
  pen.strokeStyle = ink;
  pen.beginPath();
  const bars = Math.ceil(w/6);
  for (let i = 0; i < bars; i++) {
    const x = i / bars;
    let amp = 0;
    if (live) {
      for (let j = Math.floor(x*1024); j < (i+1)*1024/bars; j++) amp = Math.max(amp, Math.abs(waveform[j]));
      amp = Math.min(1, Math.sqrt(amp*1.65));
    } else {
      amp = (0.32 + 0.68*Math.abs(Math.sin(i*9.4 + i*i*0.024))) *
        (0.12 + 0.88*Math.sin(10*x + 0.5*Math.cos(23*x))**2);
    }
    const y = 1 + h*0.38*amp;
    pen.moveTo(i*6, h/2-y);
    pen.lineTo(i*6, h/2+y);
  }
  pen.stroke();
}

function status(message, active = false) {
  if (state.textContent !== message) state.textContent = message;
  state.toggleAttribute('data-active', active);
}

function disconnect() {
  clearTimeout(watchdog);
  clearTimeout(retry);
  worker?.terminate();
  worker = null;
}

function stop(message = 'Bereit') {
  disconnect();
  cancelAnimationFrame(animation);
  if (context) {
    context.onstatechange = null;
    context.close().catch(() => {});
  }
  context = analyser = null;
  clearInterval(monitor);
  queue = null;
  prefill.disabled = false;
  play.removeAttribute('data-playing');
  play.textContent = 'Live hören';
  status(message);
  draw();
}

function reconnect() {
  disconnect();
  status('Verbindung fehlt · Neuer Versuch in 3 s');
  retry = setTimeout(connect, 3000);
}

function update() {
  if (!queue || !worker || context.state !== 'running') return;
  const block = queue.current();
  stats.delay.textContent = firstStart == null ? '–' : seconds(firstStart);
  stats.reserve.textContent = seconds(queue.seconds);
  stats.target.textContent = seconds(queue.target);
  stats.gaps.textContent = String(queue.underruns);
  stats.wait.textContent = seconds(longestWait/1000);
  stats.cost.textContent = cost === null ? '–' : Math.round(cost)+' ms';
  if (!block) {
    if (received) status('Puffere … ' + seconds(queue.seconds) + ' / ' + seconds(queue.target));
  } else if (block.enabled !== toggle.checked) status('Schalte um …');
  else if (!block.enabled) status('Originalton');
  else if (block.active) status('Filter aktiv', true);
  else status('Suche Störsignal …');
}

function connect() {
  received = false;
  status('Verbinde …');
  const current = new Worker('./worker.js?start=2', { type: 'module' });
  worker = current;
  watchdog = setTimeout(reconnect, 12000);
  current.onerror = () => {
    if (worker === current) stop('Player konnte nicht geladen werden.');
  };
  current.onmessage = ({ data }) => {
    if (worker !== current) return;
    if (data.error === 'format') return stop('Benötigt 48 kHz Stereo.');
    if (data.error === 'decoder') return stop('MP3-Decoder fehlt.');
    if (data.error) return reconnect();
    if (data.cost !== undefined) {
      longestWait = Math.max(longestWait, data.wait);
      cost = data.cost;
      return;
    }
    clearTimeout(watchdog);
    watchdog = setTimeout(reconnect, 12000);
    // Keep scheduled audio bounded when iOS suspends the audio device.
    if (queue.seconds > 12) return stop('Bitte neu starten.');
    received = true;
    queue.push(data);
    if (firstStart == null && queue.end) {
      firstStart = (performance.now()-tappedAt)/1000 + queue.timeline[0].start-context.currentTime;
    }
  };
  current.postMessage(toggle.checked);
}

play.onclick = async () => {
  if (context) return stop();
  tappedAt = performance.now();
  firstStart = null;
  try { if (navigator.audioSession) navigator.audioSession.type = 'playback'; } catch {}
  try {
    const audio = new AudioContext();
    context = audio;
    prefill.disabled = true;
    analyser = audio.createAnalyser();
    analyser.fftSize = waveform.length;
    analyser.connect(audio.destination);
    play.textContent = 'Stopp';
    play.setAttribute('data-playing', '');
    status('Starte Audio …');
    audio.onstatechange = () => {
      if (audio.state !== 'running') status('Wiedergabe unterbrochen');
    };
    await audio.resume();
    if (audio !== context) return;
    queue = new PlaybackBuffer(audio, analyser, prefill.value === 'stable');
    longestWait = 0;
    cost = null;
    monitor = setInterval(update, 150);
    draw();
    connect();
  } catch {
    stop('Audiostart fehlgeschlagen.');
  }
};
toggle.onchange = () => {
  if (worker) {
    worker.postMessage(toggle.checked);
    status('Schalte um …');
  }
};
document.addEventListener('visibilitychange', () => {
  if (!document.hidden && context && context.state !== 'running') context.resume().catch(() => {});
});
window.addEventListener('pagehide', () => stop());
window.addEventListener('resize', () => { if (!analyser || motion.matches) draw(); });
draw();
if (location.protocol === 'file:') status('Bitte über einen Weblink öffnen.');
else if (window.AudioContext && window.Worker && window.WebAssembly) play.disabled = false;
else status('Bitte Safari aktualisieren.');
