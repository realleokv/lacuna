let context;

async function play(key) {
  const Audio = window.AudioContext || window.webkitAudioContext;
  context ??= new Audio();
  if (context.state !== 'running') await context.resume();
  const now = context.currentTime;
  const kick = key === 'a';
  const duration = kick ? 0.18 : 0.09;
  const gain = context.createGain();
  gain.gain.setValueAtTime(0.001, now);
  gain.gain.exponentialRampToValueAtTime(0.12, now + 0.004);
  gain.gain.exponentialRampToValueAtTime(0.001, now + duration);
  gain.connect(context.destination);
  let voice;
  if (kick) {
    voice = context.createOscillator();
    voice.frequency.setValueAtTime(145, now);
    voice.frequency.exponentialRampToValueAtTime(48, now + duration);
    voice.connect(gain);
  } else {
    voice = context.createBufferSource();
    voice.buffer = context.createBuffer(1, Math.ceil(context.sampleRate * duration), context.sampleRate);
    const noise = voice.buffer.getChannelData(0);
    for (let i = 0; i < noise.length; i++) noise[i] = Math.random() * 2 - 1;
    const filter = context.createBiquadFilter();
    filter.type = 'highpass';
    filter.frequency.value = 6000;
    voice.connect(filter).connect(gain);
  }
  voice.onended = () => { voice.disconnect(); gain.disconnect(); };
  voice.start(now);
  voice.stop(now + duration);
}

export function bindDrums(main) {
  main.addEventListener('keydown', (event) => {
    if (event.altKey || event.ctrlKey || event.metaKey || event.repeat) return;
    const pad = event.target.closest('button[data-pad]');
    if (!pad) return;
    const key = event.key.toLowerCase();
    if (key !== 'a' && key !== 's') return;
    event.preventDefault();
    pad.closest('fieldset').querySelector(`[data-pad="${key}"]`).click();
  });
  main.addEventListener('click', async (event) => {
    const pad = event.target.closest('[data-pad]');
    if (!pad) return;
    const kit = pad.closest('fieldset');
    const status = kit.querySelector('[role=status]');
    status.textContent = pad.dataset.pad === 'a' ? 'Bumbo' : 'Chimbal';
    if (!kit.querySelector('input').checked) return;
    try { await play(pad.dataset.pad); }
    catch { status.textContent += ' · Áudio indisponível.'; }
  });
}
