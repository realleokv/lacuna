import { bindCamera } from './drum-camera.js';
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
  bindCamera(main);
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
    const control = event.target.closest('[data-pad], [data-drum-mode], [data-drum-retry], [data-drum-rest-pattern], [data-drum-rest]');
    if (!control) return;
    const kit = control.closest('fieldset');
    const guide = kit.querySelector('#drum-guide');
    const mode = kit.querySelector('[data-drum-mode]');
    const status = kit.querySelector('[role=status]');
    const steps = guide.querySelectorAll('li');
    const restPattern = kit.querySelector('[data-drum-rest-pattern]');
    const rest = guide.querySelector('[data-drum-rest]');
    function setStep(index) {
      guide.dataset.step = String(index);
      const next = guide.hidden ? null : steps[index]?.textContent;
      rest.hidden = next !== 'Pausa';
      for (const pad of kit.querySelectorAll('[data-pad]')) {
        const name = pad.dataset.pad === 'a' ? 'Bumbo' : 'Chimbal';
        pad.toggleAttribute('data-next', name === next);
      }
    }
    const prompt = index => `Tempo ${index + 1} de ${steps.length}: ${steps[index].textContent}.`;
    if (!control.hasAttribute('data-pad') && control !== rest) {
      if (control === mode || control === restPattern) {
        const withRest = control === restPattern;
        const pattern = withRest ? ['Bumbo', 'Pausa', 'Chimbal', 'Bumbo'] : ['Bumbo', 'Chimbal', 'Bumbo', 'Chimbal'];
        steps.forEach((step, index) => step.textContent = pattern[index]);
        guide.querySelector('[data-rest-help]').hidden = !withRest;
        guide.hidden = !guide.hidden;
        restPattern.hidden = !guide.hidden;
        mode.setAttribute('aria-expanded', String(!guide.hidden));
        mode.textContent = guide.hidden ? 'Praticar padrão' : 'Voltar ao toque livre';
      }
      setStep(0);
      status.textContent = guide.hidden ? 'Toque livre.' : prompt(0);
      kit.querySelector('[data-pad=a]').focus();
      return;
    }
    if (control.closest('.camera-on') && !matchMedia('(prefers-reduced-motion: reduce)').matches && document.body.dataset.reducedMotion !== 'true') {
      const model = control.querySelector('i');
      if (control.dataset.pad === 'a') {
        model.animate([{scale:'0.96 0.90'}, {scale:'1'}], {duration:140, easing:'ease-out'});
      } else {
        model.animate([{rotate:'-5deg'}, {rotate:'3deg'}, {rotate:'0deg'}],
          {duration:210, easing:'ease-out', pseudoElement:'::before'});
      }
    }
    const name = control === rest ? 'Pausa' : control.dataset.pad === 'a' ? 'Bumbo' : 'Chimbal';
    if (guide.hidden) {
      status.textContent = name;
    } else {
      const index = Number(guide.dataset.step);
      if (index >= steps.length) return;
      if (name !== steps[index].textContent) {
        status.textContent = `Você tocou ${name}. ${prompt(index)}`;
      } else {
        setStep(index + 1);
        status.textContent = index + 1 === steps.length
          ? 'Padrão concluído! Você completou os quatro tempos.'
          : prompt(index + 1);
        if (control === rest) kit.querySelector('[data-next]')?.focus();
      }
    }
    if (control === rest || !kit.querySelector('input').checked) return;
    try { await play(control.dataset.pad); }
    catch { status.textContent += ' · Áudio indisponível.'; }
  });
}
