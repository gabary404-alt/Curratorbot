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

  function canStream() {
    return output?.context.state === 'running' && output.sink === selected() &&
      typeof output.context.createBuffer === 'function';
  }

  // Gemini supplies signed 16-bit, mono, 24 kHz samples. Scheduling all buffers
  // against one clock keeps word boundaries intact even when HTTP chunks arrive in bursts.
  function streamPlayer(clip) {
    const context = output?.context;
    const sources = new Set();
    let stopped = false;
    let complete = false;
    let start = 0;
    let until = 0;
    let bytes = 0;
    const finish = () => {
      if (!stopped && complete && !sources.size) {
        stopped = true;
        player.onended?.();
      }
    };
    const schedule = data => {
      if (stopped || context !== output?.context || !canStream()) {
        throw new Error('Check the selected speaker.');
      }
      const pcm = atob(data);
      bytes += pcm.length;
      if (!pcm.length || pcm.length % 2 || bytes > 2400000) throw new Error('Invalid speech.');
      const buffer = context.createBuffer(1, pcm.length / 2, 24000);
      const samples = buffer.getChannelData(0);
      for (let i = 0; i < samples.length; i++) {
        const value = pcm.charCodeAt(i * 2) | (pcm.charCodeAt(i * 2 + 1) << 8);
        samples[i] = (value << 16 >> 16) / 32768;
      }
      const source = context.createBufferSource();
      source.buffer = buffer;
      source.connect(context.destination);
      sources.add(source);
      source.onended = () => {
        sources.delete(source);
        source.disconnect();
        finish();
      };
      if (!until) start = until = context.currentTime + 0.045;
      const when = Math.max(until, context.currentTime);
      source.start(when);
      until = when + buffer.duration;
    };
    const receive = async () => {
      while (!stopped && clip.feed) {
        const event = await clip.feed.next();
        if (stopped) return;
        if (event.voice_end === true) {
          clip.feed.close();
          clip.feed = null;
          break;
        }
        if (typeof event.pcm !== 'string') throw new Error('Interrupted voice.');
        schedule(event.pcm);
        clip.frames.push(event.pcm);
      }
      complete = true;
      finish();
    };
    const player = {
      get currentTime() { return Math.max(0, Math.min(context.currentTime, until) - start); },
      setSinkId: id => context.setSinkId(id),
      async play() {
        for (const frame of clip.frames) schedule(frame);
        this.onplaying?.();
        void receive().catch(() => { if (!stopped) this.onerror?.(); });
      },
      pause() {
        stopped = true;
        clip.feed?.close();
        for (const source of sources) {
          source.onended = null;
          source.stop();
          source.disconnect();
        }
        sources.clear();
      },
    };
    return player;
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

  return {prime, player, localPlayer, localVoice, canStream, streamPlayer};
})();
