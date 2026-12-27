// Resume a playback context during the visitor's gesture, before recording or HTTP work.
// A context belongs to one output only. Never send a selected speaker's reply to default.
window.NshutiPlayback = (() => {
  let output = null;
  const selected = () => document.getElementById('speaker-output').value;
  const Context = window.AudioContext || window.webkitAudioContext;

  function prime() {
    const sink = selected();
    if (output && (output.sink !== sink || output.context.state === 'closed')) {
      void output.context.close().catch(() => {});
      output = null;
    }
    if (!Context?.prototype?.decodeAudioData || (sink && !Context.prototype.setSinkId)) return;
    try {
      if (!output) output = {context: new Context(), sink};
      if (output.context.state !== 'running') void output.context.resume().catch(() => {});
    } catch {
      // HTML media remains available on browsers without a usable Web Audio context.
    }
  }

  function player(url) {
    const prefix = 'data:audio/wav;base64,';
    const context = output?.context;
    if (context?.state !== 'running' || output.sink !== selected() ||
        !url.startsWith(prefix)) return new Audio(url);
    let source;
    let cancelled = false;
    let startTime = 0;
    return {
      get currentTime() { return source ? context.currentTime - startTime : 0; },
      setSinkId: id => context.setSinkId(id),
      async play() {
        const bytes = Uint8Array.from(atob(url.slice(prefix.length)), c => c.charCodeAt(0));
        const buffer = await context.decodeAudioData(bytes.buffer);
        if (cancelled) return;
        if (context.state !== 'running' || output?.context !== context ||
            output.sink !== selected()) throw new Error('Check the selected speaker.');
        source = context.createBufferSource();
        source.buffer = buffer;
        source.connect(context.destination);
        source.onended = () => { if (!cancelled) this.onended?.(); };
        startTime = context.currentTime;
        source.start();
        this.onplaying?.();
      },
      pause() {
        cancelled = true;
        if (!source) return;
        source.onended = null;
        source.stop();
        source.disconnect();
      },
    };
  }

  // Browser speech synthesis cannot target a specific speaker. Only use an installed
  // voice when the visitor chose the system output. No remote voices or translations.
  function localVoice(lang) {
    if (selected() || !window.speechSynthesis || !window.SpeechSynthesisUtterance) return null;
    const matches = window.speechSynthesis.getVoices().filter(voice =>
      voice.localService && voice.lang.toLowerCase().split(/[-_]/)[0] === lang);
    if (lang === 'en') {
      const natural = matches.find(voice => /\b(natural|neural|premium|enhanced)\b/i.test(voice.name));
      if (natural) return natural;
    }
    return matches[0] || null;
  }

  function localPlayer(text, lang) {
    const voice = localVoice(lang);
    if (!voice) return null;
    const utterance = new window.SpeechSynthesisUtterance(text);
    utterance.voice = voice;
    utterance.lang = voice.lang;
    let playing = false;
    return {
      local: true,
      play() {
        return new Promise((resolve, reject) => {
          if (selected()) return reject(new Error('Check the selected speaker.'));
          utterance.onstart = () => { this.onplaying?.(); resolve(); };
          utterance.onend = () => { playing = false; resolve(); this.onended?.(); };
          utterance.onerror = () => {
            playing = false;
            reject(new Error('The installed voice could not play.'));
            this.onerror?.();
          };
          playing = true;
          window.speechSynthesis.speak(utterance);
        });
      },
      pause() {
        if (playing) window.speechSynthesis.cancel();
      },
    };
  }

  return {prime, player, localPlayer, localVoice};
})();
