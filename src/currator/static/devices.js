// Routing is private to this tab. Never persist or transmit browser device IDs.
window.NshutiDevices = (() => {
  const el = id => document.getElementById(id);
  const mic = el('mic-input');
  const speaker = el('speaker-output');
  const panel = el('sound-panel');
  const status = el('device-status');
  const media = navigator.mediaDevices;
  const canRoute = Boolean(window.HTMLMediaElement?.prototype.setSinkId && media?.enumerateDevices);
  let stop, testVoice;
  let voiceAvailable = () => true;
  let busy = false;
  let revision = 0;
  let inputs = new Set();
  let outputs = new Set();

  const unavailable = () => (speaker.value && !outputs.has(speaker.value)) ||
    (mic.value && !inputs.has(mic.value));
  function update() {
    el('sound-open').disabled = busy;
    mic.disabled = busy || !media?.getUserMedia;
    speaker.disabled = busy || !canRoute;
    el('sound-access').disabled = busy || !media?.getUserMedia;
    el('sound-choose').disabled = busy;
    el('sound-test').disabled = busy || !testVoice || !voiceAvailable() || Boolean(unavailable());
    el('sound-summary').textContent = unavailable() ? 'Device disconnected' :
      speaker.value ? speaker.selectedOptions[0].textContent : 'Sound settings';
  }

  function options(select, devices, defaultLabel, kind) {
    const old = select.value;
    const ids = new Set();
    const choices = [new Option(defaultLabel, '')];
    for (const d of devices) {
      if (d.kind !== kind || !d.deviceId || d.deviceId === 'default' || ids.has(d.deviceId)) continue;
      ids.add(d.deviceId);
      const label = kind === 'audioinput' ? 'Microphone' : 'Speaker';
      choices.push(new Option(d.label || label + ' ' + ids.size, d.deviceId));
    }
    if (old && !ids.has(old)) {
      const missing = new Option('Disconnected — choose again', old);
      missing.disabled = true;
      choices.push(missing);
    }
    select.replaceChildren(...choices);
    select.value = old;
    return ids;
  }

  async function refresh() {
    if (!media?.enumerateDevices) return;
    const version = ++revision;
    try {
      const devices = await media.enumerateDevices();
      if (version !== revision) return;
      inputs = options(mic, devices, 'System microphone', 'audioinput');
      outputs = options(speaker, devices, 'System speaker', 'audiooutput');
      if (unavailable()) {
        stop?.();
        status.textContent = 'A selected device disconnected. Reconnect it or choose another.';
        el('hint').textContent = 'Device disconnected. Check Sound settings before continuing.';
      }
      update();
    } catch {
      status.textContent = 'Could not list devices. Check browser permissions.';
    }
  }

  function connect(stopPlayback, playTest, canTest = () => true) {
    stop = stopPlayback;
    testVoice = playTest;
    voiceAvailable = canTest;
    el('allow-pindo').onchange = () => {
      stop();
      update();
      status.textContent = voiceAvailable() ? 'Ready to test the speaker.' : 'Voice is off.';
    };
    el('sound-choose').hidden = !canRoute || !media?.selectAudioOutput;
    el('sound-open').onclick = () => {
      status.textContent = !canRoute ? 'Choose the robot speaker in your computer’s sound settings.' :
        !testVoice ? 'Spoken output is unavailable in this mode.' :
        !voiceAvailable() ? 'Enable the optional Pindo voice to try it without a Gemini key.' :
        'Test the speaker before your first question.';
      panel.showModal();
      void refresh();
    };
    el('sound-access').onclick = async () => {
      try {
        // A short permission request reveals labels. Do not record or upload any samples.
        const stream = await media.getUserMedia({audio: true});
        stream.getTracks().forEach(track => track.stop());
        status.textContent = 'Choose the computer microphone and the robot speaker below.';
        await refresh();
      } catch {
        status.textContent = 'Microphone permission was denied. You can still type a question.';
      }
    };
    el('sound-choose').onclick = async () => {
      try {
        const selected = await media.selectAudioOutput();
        stop();
        await refresh();
        if (!outputs.has(selected.deviceId)) throw new Error();
        speaker.value = selected.deviceId;
        speaker.onchange();
      } catch {
        status.textContent = 'No new speaker selected. Check the browser’s sound permissions.';
      }
    };
    mic.onchange = speaker.onchange = () => {
      stop();
      status.textContent = 'Selection updated for this tab.';
      update();
    };
    el('sound-test').onclick = () => {
      if (!testVoice || unavailable()) return;
      panel.close();
      testVoice();
    };
    media?.addEventListener?.('devicechange', refresh);
    update();
  }

  function captureOptions() {
    const audio = {echoCancellation: true, noiseSuppression: true, channelCount: 1};
    if (mic.value) audio.deviceId = {exact: mic.value};
    return {audio};
  }

  async function route(player) {
    if (!speaker.value) return;
    if (!canRoute || !outputs.has(speaker.value)) {
      throw new Error('Robot speaker disconnected. Open Sound settings to reconnect.');
    }
    try {
      await player.setSinkId(speaker.value);
    } catch {
      // Never quietly switch the answer to the computer speakers.
      throw new Error('Cannot use the selected speaker. Check Sound settings and try again.');
    }
  }

  return {connect, captureOptions, route, setBusy(value) { busy = value; update(); }};
})();
