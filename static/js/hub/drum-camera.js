// Compare small local frames. A stroke needs an upper entry, a lower exit,
// and a quiet interval before the same zone can trigger again.
const rows = 36;
const halfBand = 3;

function watchMotion(video, stage, targetRow, liftRows, warning, firstStroke) {
  const canvas = document.createElement('canvas');
  canvas.width = 48;
  canvas.height = rows;
  const ctx = canvas.getContext('2d', {willReadFrequently: true});
  const zones = [0, 1].map(() => ({top: -Infinity, last: -Infinity, locked: false}));
  // Grid and tab order both follow DOM order. Map it to the raw camera frame.
  const pads = Array.from(stage.querySelectorAll('[data-pad]'));
  if (video.classList.contains('mirrored')) pads.reverse();
  const cues = pads.map(pad => pad.querySelector('[data-rearm]'));
  function updateCue(zone, side, now) {
    const text = !zone.locked && now - zone.top < 550 ? 'Desça para tocar' : 'Levante a mão';
    if (cues[side].textContent !== text) cues[side].textContent = text;
  }
  zones.forEach((zone, side) => {
    updateCue(zone, side, performance.now());
    cues[side].hidden = false;
  });
  let previous;
  let lowLight = false;
  let lightChangedAt;
  function meanLight(frame) {
    // Sample one pixel per 4×4 block of the existing preview.
    let total = 0;
    for (let y = 2; y < rows; y += 4) {
      for (let x = 2; x < canvas.width; x += 4) {
        const i = 4 * (y * canvas.width + x);
        total += (frame[i] + 2 * frame[i + 1] + frame[i + 2]) / 4;
      }
    }
    return total / ((rows / 4) * (canvas.width / 4));
  }
  function updateLight(mean, now) {
    if (lowLight ? mean < 40 : mean >= 20) {
      lightChangedAt = undefined;
      return;
    }
    lightChangedAt ??= now;
    if (now - lightChangedAt < 1200) return;
    lowLight = !lowLight;
    lightChangedAt = undefined;
    warning.textContent = lowLight ? 'Pouca luz. Ilumine as mãos para facilitar o gesto.' : '';
  }
  let frameReady = true;
  let pendingFrame;
  let mean;
  const timer = setInterval(() => {
    if (video.readyState < 2) return;
    const now = performance.now();
    if (!frameReady) {
      // The preview still shows the last frame. Only elapsed-time cues can change.
      updateLight(mean, now);
      zones.forEach((zone, side) => {
        if (now - zone.last > 450) zone.locked = false;
        updateCue(zone, side, now);
      });
      return;
    }
    if (video.requestVideoFrameCallback) {
      frameReady = false;
      pendingFrame = video.requestVideoFrameCallback(() => {
        frameReady = true;
        pendingFrame = undefined;
      });
    }
    // Match the stage's 4:3 cover crop and the preview's orientation.
    const w = Math.min(video.videoWidth, video.videoHeight * 4 / 3);
    const h = w * 3 / 4;
    ctx.drawImage(video, (video.videoWidth-w)/2, (video.videoHeight-h)/2, w,h, 0,0,48,36);
    const frame = ctx.getImageData(0,0,48,36).data;
    mean = meanLight(frame);
    updateLight(mean, now);
    if (previous) zones.forEach((zone, side) => {
      let count = 0, sum = 0;
      for (let y=2; y<34; y++) for (let x=side*24+2; x<side*24+22; x++) {
        const i = 4*(48*y+x);
        // Average RGB change so a stroke need not contrast in green alone.
        const change = Math.abs(frame[i] - previous[i])
          + Math.abs(frame[i + 1] - previous[i + 1])
          + Math.abs(frame[i + 2] - previous[i + 2]);
        if (change > 3 * 30) { count++; sum += y; }
      }
      if (count < 7) {
        if (now-zone.last > 450) zone.locked = false;
        return;
      }
      zone.last = now;
      if (count > 210) { zone.locked = true; zone.top = -Infinity; }
      if (zone.locked) return;
      const center = sum/count;
      if (center < targetRow - liftRows) zone.top = now;
      if (Math.abs(center - targetRow) <= halfBand && now-zone.top < 550) {
        zone.locked = true;
        zone.top = -Infinity;
        if (!firstStroke.textContent) firstStroke.textContent = 'Batida detectada.';
        pads[side].click();
      }
    });
    zones.forEach((zone, side) => updateCue(zone, side, now));
    previous = frame;
  }, 65);
  return () => {
    clearInterval(timer);
    if (pendingFrame !== undefined) video.cancelVideoFrameCallback(pendingFrame);
  };
}

export function bindCamera(main) {
  const settingsKey = 'lacuna:drum-camera:v1';
  const unavailable = 'Câmera indisponível. Os pads continuam disponíveis.';
  let session;
  function saveSettings() {
    const panel = session.calibration;
    try {
      if (panel.querySelector('[data-remember-camera]').checked) {
        sessionStorage.setItem(settingsKey, JSON.stringify({
          row: panel.querySelector('[data-zone-row]').value,
          range: panel.querySelector('[data-gesture-range]').value,
          swapped: panel.querySelector('[data-swap-pads]').checked
        }));
      } else {
        sessionStorage.removeItem(settingsKey);
      }
    } catch { /* Camera controls also work when browser storage is unavailable. */ }
  }
  function restoreSettings(panel, stage) {
    let saved;
    try { saved = JSON.parse(sessionStorage.getItem(settingsKey)); } catch {}
    for (const [selector, value] of [['[data-zone-row]', saved?.row], ['[data-gesture-range]', saved?.range]]) {
      const select = panel.querySelector(selector);
      const option = Array.from(select.options).find(item => item.value === value);
      select.value = (option || select.querySelector('[selected]')).value;
    }
    panel.querySelector('[data-remember-camera]').checked = Boolean(saved);
    panel.querySelector('[data-swap-pads]').checked = saved?.swapped === true;
    stage.append(stage.querySelector(saved?.swapped === true ? '[data-pad=a]' : '[data-pad=s]'));
  }
  function close() {
    if (!session) return;
    const {stream, button, video, options, calibration, stopMotion} = session;
    session = null;
    stopMotion?.();
    stream?.getTracks().forEach(track => track.stop());
    video.srcObject = null;
    video.parentElement.querySelectorAll('[data-rearm]').forEach(cue => cue.hidden = true);
    video.hidden = true;
    video.parentElement.classList.remove('camera-on', 'stage-expanded');
    options.querySelector('[data-stage-size]').textContent = 'Ampliar palco';
    options.querySelector('[data-light-warning]').textContent = '';
    options.hidden = true;
    calibration.hidden = true;
    calibration.open = false;
    options.querySelector('details').open = true;
    options.querySelector('[data-first-stroke]').textContent = '';
    options.querySelector('[data-gesture]').checked = false;
    const swap = calibration.querySelector('[data-swap-pads]');
    if (swap.checked) {
      const stage = video.parentElement;
      stage.append(stage.querySelector('[data-pad=s]'));
      swap.checked = false;
    }
    button.textContent = 'Abrir câmera 3D';
    button.setAttribute('aria-expanded', 'false');
  }
  window.addEventListener('pagehide', close);
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) close();
  });
  new MutationObserver(() => {
    if (session && !session.button.isConnected) close();
  }).observe(main, {childList:true, subtree:true});
  function align() {
    const {video, options, calibration} = session;
    const stage = video.parentElement;
    const liftRows = Number(calibration.querySelector('[data-gesture-range]').value);
    const row = Number(calibration.querySelector('[data-zone-row]').value);
    stage.style.setProperty('--strike-height', (100 * row / rows) + '%');
    stage.style.setProperty('--strike-band', (200 * halfBand / rows) + '%');
    stage.querySelectorAll('[data-rearm]').forEach(cue => cue.hidden = true);
    const warning = options.querySelector('[data-light-warning]');
    warning.textContent = '';
    session.stopMotion?.();
    session.stopMotion = undefined;
    if (options.querySelector('[data-gesture]').checked)
      session.stopMotion = watchMotion(video, stage, row, liftRows, warning, options.querySelector('[data-first-stroke]'));
  }
  main.addEventListener('change', event => {
    if (!session) return;
    if (session.calibration.contains(event.target)) saveSettings();
    if (event.target.matches('[data-swap-pads]')) {
      const stage = session.video.parentElement;
      stage.append(stage.querySelector(event.target.checked ? '[data-pad=a]' : '[data-pad=s]'));
      align();
    } else if (event.target.matches('[data-gesture], [data-zone-row], [data-gesture-range]')) align();
  });
  main.addEventListener('click', async event => {
    const sizeButton = event.target.closest('[data-stage-size]');
    if (session && sizeButton) {
      const expanded = session.video.parentElement.classList.toggle('stage-expanded');
      sizeButton.textContent = expanded ? 'Voltar ao tamanho normal' : 'Ampliar palco';
      return;
    }
    if (session && event.target.closest('[data-zone-reset]')) {
      session.calibration.querySelector('[data-zone-row]').selectedIndex = 1;
      saveSettings();
      align();
      return;
    }
    const button = event.target.closest('[data-camera]');
    if (!button) return;
    if (session) { close(); return; }
    const kit = button.closest('fieldset');
    const video = kit.querySelector('video');
    const current = {button, video, options:kit.querySelector('.camera-options'), calibration:kit.querySelector('.camera-calibration')};
    session = current;
    button.textContent = 'Cancelar abertura';
    try {
      const stream = await navigator.mediaDevices.getUserMedia({audio:false, video:{facingMode:{ideal:'user'}}});
      if (session !== current) { stream.getTracks().forEach(track => track.stop()); return; }
      current.stream = stream;
      const track = stream.getVideoTracks()[0];
      track.addEventListener('ended', () => { if (session === current) close(); }, {once:true});
      video.classList.toggle('mirrored', track.getSettings().facingMode !== 'environment');
      video.srcObject = stream;
      await video.play();
      if (session !== current) return;
      video.hidden = false;
      video.parentElement.classList.add('camera-on');
      restoreSettings(current.calibration, video.parentElement);
      align();
      const status = kit.querySelector('[role=status]');
      if (status.textContent === unavailable)
        status.textContent = status.dataset.beforeCameraError || 'Toque livre.';
      delete status.dataset.beforeCameraError;
      current.options.hidden = false;
      current.calibration.hidden = false;
      button.textContent = 'Fechar câmera';
      button.setAttribute('aria-expanded', 'true');
    } catch {
      if (session !== current) return;
      close();
      const status = kit.querySelector('[role=status]');
      if (status.textContent !== unavailable) status.dataset.beforeCameraError = status.textContent;
      status.textContent = unavailable;
    }
  });
}
