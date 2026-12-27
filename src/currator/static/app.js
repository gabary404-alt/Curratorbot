const $ = id => document.getElementById(id);
const conversation = $('conversation');
const prompt = $('prompt');
const hint = $('hint');
const record = $('record');
const language = $('lang');
const devices = window.NshutiDevices;
const playback = window.NshutiPlayback;
const sessionId = Array.from(crypto.getRandomValues(new Uint8Array(12)),
  byte => byte.toString(16).padStart(2, '0')).join('');
const modes = {
  mock: ['Offline demonstration', 'Prepared text replies. Audio is disabled.'],
  rehearsal: ['Voice rehearsal', 'Prepared replies with live speech features.'],
  live: ['Live AI', ''],
};
let config = null;
let phase = 'idle';
let recording = null;
let speech = null;
const history = [];
let lastSpeechLanguage = null;
let venueDemo = false;
const END_OF_TURN_MS = 700;
const AUDIO_CHECK_MS = 50;
const MAX_QUESTION_LENGTH = 1500;
const backup = $('allow-pindo');
const allowPindo = () => Boolean(config?.pindo_voice_available && backup.checked);
const preparedVoice = (lang, text) => config.prepared_speech?.[lang]?.includes(text);
const canSpeak = (lang, text) => config.mode !== 'mock' && (preparedVoice(lang, text) ||
  config.speech_output.includes(lang) ||
  (lang === 'rw' && allowPindo()) || Boolean(playback?.localVoice(lang)));
const updateBackupNote = () => { $('backup-note').hidden = !allowPindo(); };
// Keep only a few successfully played clips in this chat. The text answer is
// always generated normally, so repeated questions still get current answers.
const recentAudio = new Map();
backup.addEventListener('change', () => {
  recentAudio.clear();
  if (!allowPindo() && speech?.pindoAllowed) {
    stopSpeech();
    hint.textContent = 'Speech stopped.';
  }
  updateBackupNote();
});

async function withDeadline(run, duration, message, parentSignal) {
  if (parentSignal?.aborted) throw new Error('Stopped.');
  const controller = new AbortController();
  let timer;
  let abort;
  const deadline = new Promise((_, reject) => {
    const cancel = () => {
      const error = new Error(message);
      error.name = 'TimeoutError';
      reject(error);
      controller.abort();
    };
    timer = setTimeout(cancel, duration);
    abort = cancel;
    parentSignal?.addEventListener('abort', abort, {once: true});
  });
  try {
    return await Promise.race([deadline, run(controller.signal)]);
  } finally {
    clearTimeout(timer);
    parentSignal?.removeEventListener('abort', abort);
  }
}

function bubble(text, kind = 'bot', lang) {
  const entry = document.createElement('div');
  entry.className = 'bubble ' + kind;
  entry.textContent = text;
  if (lang) entry.lang = lang;
  conversation.appendChild(entry);
  conversation.scrollTop = conversation.scrollHeight;
  return entry;
}

const activityLabels = {
  opening: 'Opening microphone…',
  recording: 'Listening…',
  transcribing: 'Understanding your speech…',
  thinking: 'Thinking…',
  researching: 'Checking sources…',
  preparing: 'Preparing my voice…',
  speaking: 'Speaking…',
};

function setFace(state) {
  $('face').setAttribute('data-state', state);
  $('activity').textContent = activityLabels[state] || '';
}

function setPhase(next, message) {
  setFace(next);
  phase = next;
  const idle = phase === 'idle';
  const active = phase === 'recording';
  $('talk-label').textContent = active ? 'Tap to finish' : 'Tap to talk';
  $('new-chat').disabled = !config || !idle;
  backup.disabled = !config?.pindo_voice_available || !idle;
  $('try-venue').disabled = $('try-name').disabled = $('try-can').disabled = !config || !idle;
  devices?.setBusy(!idle);
  $('send').disabled = !config || !idle;
  language.disabled = !idle;
  $('retrieval').disabled = venueDemo || !idle || !config || config.mode === 'mock';
  record.disabled = !active && (
    !idle || !config?.speech_input.includes(language.value) ||
    !navigator.mediaDevices?.getUserMedia || !window.MediaRecorder
  );
  record.setAttribute('aria-pressed', String(active));
  record.setAttribute('aria-label', active ? 'Stop recording and send' : 'Record spoken question');
  record.classList.toggle('recording', active);
  if (message) hint.textContent = message;
}

function readyMessage() {
  if (!config) return 'Waiting for the server…';
  if (config.mode === 'mock') return 'Type a question to try the offline demonstration.';
  if (!config.speech_input.includes(language.value)) return language.value === 'auto' ?
    'Choose a microphone language or type your question.' : 'Type an English question during rehearsal.';
  if (record.disabled) return 'Microphone unavailable. Use localhost or HTTPS, or type a question.';
  return 'Tap the microphone, speak, then pause for a reply.';
}

async function jsonResponse(response) {
  let data;
  try {
    data = await response.json();
  } catch {
    throw Object.assign(new Error('The server sent an unreadable response. Please try again.'),
      {status: response.status});
  }
  if (!response.ok) {
    const message = typeof data?.detail === 'string' ? data.detail : 'The request failed. Please try again.';
    throw Object.assign(new Error(message), {status: response.status});
  }
  if (!data || typeof data !== 'object' || Array.isArray(data)) {
    throw new Error('The server sent an unreadable response. Please try again.');
  }
  return data;
}

// The text turn and its spoken continuation have independent deadlines. The
// reader follows the active phase so Stop can still cancel after text arrives.
function eventReader(response, initialSignal) {
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let signal;
  let pending = '';
  let closed = false;
  function close() {
    if (closed) return;
    closed = true;
    signal?.removeEventListener('abort', close);
    void reader.cancel().catch(() => {}).finally(() => reader.releaseLock());
  }
  function follow(nextSignal) {
    signal?.removeEventListener('abort', close);
    signal = nextSignal;
    if (signal?.aborted) close();
    else if (!closed) signal?.addEventListener('abort', close, {once: true});
  }
  async function next() {
    while (!closed) {
      const end = pending.indexOf('\n');
      if (end < 0) {
        const {done, value} = await reader.read();
        if (done || closed) break;
        pending += value;
        if (pending.length > 3600000) throw new Error('The response was too large.');
        continue;
      }
      const line = pending.slice(0, end);
      pending = pending.slice(end + 1);
      if (!line.trim()) continue;
      try {
        const event = JSON.parse(line);
        if (event && typeof event === 'object') return event;
      } catch {
        throw new Error('The server sent an unreadable reply. Please try again.');
      }
    }
    throw new Error('The reply was interrupted. Please try again.');
  }
  follow(initialSignal);
  return {next, close, follow};
}

async function readVoice(feed, signal) {
  feed.follow(signal);
  try {
    const first = await feed.next();
    if (typeof first.pcm === 'string' && first.pcm) {
      return {frames: [first.pcm], feed, provider: 'currator'};
    }
    if (!first.audio_url) {
      throw Object.assign(new Error('The voice connection was interrupted.'), {status: 503});
    }
    feed.close();
    return first;
  } catch (error) {
    feed.close();
    throw error;
  }
}

async function api(path, options = {}) {
  const response = await fetch(path, options);
  if (response.ok && path === '/api/speech/synthesize' &&
      response.headers?.get('content-type')?.includes('application/x-ndjson')) {
    return readVoice(eventReader(response, options.signal), options.signal);
  }
  if (response.ok && response.headers?.get('content-type')?.startsWith('audio/wav')) {
    // Keep HTML audio compatibility without sending base64 over the network.
    const blob = await response.blob();
    const audio_url = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result);
      reader.onerror = () => reject(new Error('Could not read the voice clip.'));
      reader.readAsDataURL(blob);
    });
    return {audio_url, provider: response.headers.get('x-voice-provider')};
  }
  return jsonResponse(response);
}

function streamingReady() {
  return Boolean(config?.stream_voice && playback?.canStream?.() && window.TextDecoderStream);
}

function post(path, body, signal, stream = false) {
  return api(path, {
    method: 'POST',
    headers: {'Content-Type': 'application/json', Accept: path === '/api/speech/synthesize' ?
      (stream ? 'application/x-ndjson, audio/wav, application/json' : 'audio/wav, application/json') : 'application/json'},
    body: JSON.stringify(body),
    signal,
  });
}

// Warm only fixed, public presentation lines. Never prefetch a visitor's answer.
const preparedLoads = new Map();
function loadClip(url) {
  if (!/^\/api\/speech\/prepared\/[a-f0-9]{24}$/.test(url)) return null;
  if (!preparedLoads.has(url)) {
    const job = withDeadline(signal => api(url, {signal}), 6000, 'Slow clip.')
      .then(result => result.audio_url || null)
      .catch(() => { preparedLoads.delete(url); return null; });
    preparedLoads.set(url, job);
  }
  return preparedLoads.get(url);
}

function instantAnswer(text, lang) {
  if (config.mode !== 'live' || venueDemo || $('retrieval').value === 'on') return null;
  const key = text.normalize('NFKC').toLowerCase().match(/[\p{L}\p{N}_]+/gu)?.join(' ');
  const answers = config.short_answers;
  if (!key || !answers || !Object.hasOwn(answers, key)) return null;
  const answer = answers[key];
  return lang === 'auto' || lang === answer.language ? answer : null;
}

async function loadStatus() {
  $('status').textContent = 'Connecting…';
  hint.textContent = 'Connecting…';
  try {
    const status = await withDeadline(signal => api('/api/status', {signal}),
      10000, 'Connecting took too long.');
    if (!Object.hasOwn(modes, status.mode) || !Array.isArray(status.speech_input) ||
        !Array.isArray(status.speech_output)) throw new Error('Unexpected status response.');
    config = status;
    if (!navigator.connection?.saveData) {
      // Prioritize the greeting and introduction. Leave connections free for chat.
      const clips = ['rw', 'en'].flatMap(lang => Object.values(config.prepared_urls?.[lang] || {}));
      const warm = async () => {
        while (clips.length) await loadClip(clips.shift());
      };
      void warm();
      void warm();
    }
    backup.disabled = !config.pindo_voice_available;
    updateBackupNote();
    devices?.connect(stopSpeech, config.speech_output.includes('rw') || config.pindo_voice_available ? () => {
      playback?.prime();
      const phrase = 'Muraho neza! Nitwa Nshuti.';
      const entry = bubble(phrase, 'bot test-phrase', 'rw');
      void speak(phrase, 'rw', entry);
    } : null, () => canSpeak('rw', 'Muraho neza! Nitwa Nshuti.'));
    if (!config.speech_input.includes('auto') && language.value === 'auto') language.value = 'rw';
    const [title, notice] = modes[config.mode];
    $('status').textContent = title;
    $('mode-warning').textContent = [notice, config.hosted ? 'Stationary demo. Choose the robot speaker in Sound settings.' : ''].filter(Boolean).join(' ');
    setPhase('idle');
    hint.textContent = readyMessage();
  } catch {
    $('status').textContent = 'Disconnected';
    hint.textContent = 'Check the server connection and try again.';
    const retry = document.createElement('button');
    retry.type = 'button';
    retry.textContent = 'Retry connection';
    retry.addEventListener('click', () => {
      retry.remove();
      void loadStatus();
    });
    $('status').append(retry);
  }
}

function stopSpeech() {
  const previous = speech;
  speech = null;
  previous?.controller.abort();
  if (previous) {
    clearTimeout(previous.watchdog);
    clearTimeout(previous.slowTimer);
  }
  previous?.player?.pause();
  setFace(phase);
  $('stop-audio').disabled = true;
}

$('stop-audio').addEventListener('click', () => {
  stopSpeech();
  if (phase === 'idle') hint.textContent = 'Speech stopped.';
});

function appendPlayButton(entry, label, play) {
  entry.querySelector('.voice-retry')?.remove();
  const button = document.createElement('button');
  button.type = 'button';
  button.textContent = label;
  button.className = 'replay voice-retry';
  button.addEventListener('click', () => {
    if (phase !== 'idle') return;
    playback?.prime();
    button.remove();
    play();
  });
  entry.append(button);
}

async function speak(text, lang, entry, audioUrl = null, remainder = '', recovering = false,
                     opening = null) {
  stopSpeech();
  if (!canSpeak(lang, text)) {
    opening?.feed.close();
    if (config.mode !== 'mock') hint.textContent = 'Voice unavailable. Check Sound settings.';
    return;
  }
  const active = {controller: new AbortController(), player: null, slowTimer: null,
    pindoAllowed: lang === 'rw' && allowPindo()};
  speech = active;
  const signal = active.controller.signal;
  $('stop-audio').disabled = false;
  const finish = message => {
    if (speech !== active) return;
    stopSpeech();
    if (phase === 'idle') hint.textContent = message || readyMessage();
  };
  const preparing = () => {
    setFace('preparing');
    hint.textContent = recovering ? 'Recovering speech…' : 'Preparing my voice…';
    clearTimeout(active.slowTimer);
    active.slowTimer = setTimeout(() => {
      if (speech === active) hint.textContent = lang === 'rw' ?
        'Tegereza gato, ndacyategura igisubizo.' : 'Still preparing audio. It will play automatically.';
    }, 3000);
  };

  // Keep the pending text until its clip ends, even while prefetching the next one.
  let pending = text;
  let localOnly = false;
  const generate = async (part, incoming = null) => {
    if (localOnly) return {local: true, part};
    const usePindo = active.pindoAllowed && allowPindo();
    try {
      const key = JSON.stringify([lang, usePindo, part]);
      if (!recovering && recentAudio.has(key) && (!recentAudio.get(key).frames || streamingReady())) {
        incoming?.close();
        return recentAudio.get(key);
      }
      const prepared = !recovering && Boolean(preparedVoice(lang, part));
      if (prepared) {
        incoming?.close();
        const url = await loadClip(config.prepared_urls?.[lang]?.[part]);
        if (signal.aborted) throw new Error('Stopped.');
        if (url) return {url, provider: 'prepared', part};
      }
      // Device speech only works on system output. Never bypass a chosen robot speaker.
      // Keep Nshuti's conversational English voice. Basic system speech is a
      // last resort when the online voice cannot deliver this answer.
      if (!incoming && lang !== 'en' && !prepared && !recovering && playback?.localVoice(lang)) {
        return {local: true, fast: true, part};
      }
      if (!prepared && !config.speech_output.includes(lang) && !usePindo) throw new Error('No online voice.');
      const request = () => withDeadline(child => incoming ? readVoice(incoming, child) :
        post('/api/speech/synthesize', {
        text: part, language: lang, allow_pindo_voice: usePindo,
        prefer_pindo_voice: usePindo && recovering,
        use_prepared_voice: prepared,
      }, child, !recovering && !prepared && streamingReady()), 50000, 'Voice took too long. Please try again.', signal);
      let result;
      try {
        result = await request();
      } catch (error) {
        // One retry on a rejected gateway request. Never loop on quota, access or Stop.
        if (incoming || signal.aborted || ![502, 504].includes(error.status)) throw error;
        result = await request();
      }
      if (result.frames) {
        result.feed.follow(signal);
        return {...result, part, key};
      }
      if (!result.audio_url) throw new Error('No audio arrived. Check Sound settings.');
      return {url: result.audio_url, provider: result.provider, part, key};
    } catch (error) {
      incoming?.close();
      if (signal.aborted || (recovering && lang !== 'en') || !playback?.localVoice(lang)) throw error;
      localOnly = true;
      return {local: true, part};
    }
  };
  const nextPart = limit => {
    const chars = Array.from(remainder);
    let end = Math.min(limit, chars.length);
    if (end < chars.length) {
      for (let i = end - 1; i > 0; i--) {
        if (/\s/.test(chars[i])) { end = i; break; }
      }
      // On the first clip, start with a complete thought even if it is short.
      const earliest = limit === 160 ? 32 : limit === 320 ? 48 : Math.floor(end / 2);
      for (let i = end - 1; i >= earliest; i--) {
        if (/[.!?]/.test(chars[i]) && /\s/.test(chars[i + 1])) { end = i + 1; break; }
      }
    }
    const part = chars.slice(0, end).join('');
    remainder = chars.slice(end).join('').trimStart();
    return part;
  };
  const retryButton = message => {
    appendPlayButton(entry, 'Try speech again', () => void speak(pending, lang, entry));
    finish(message);
  };
  let clip;
  try {
    preparing();
    if (opening) {
      remainder = text.slice(opening.part.length).trimStart();
      clip = await generate(opening.part, opening.feed);
    } else if (audioUrl) {
      clip = {url: audioUrl, part: text.slice(0, text.length - remainder.length).trimEnd()};
    } else {
      remainder = text;
      // Keep short replies intact, then prepare the rest while the first clip speaks.
      clip = await generate(nextPart(streamingReady() && !recovering ? 320 : 160));
    }
    while (speech === active) {
      if (clip.error) throw clip.error;
      const player = clip.frames ? playback.streamPlayer(clip) : clip.local ? playback.localPlayer(clip.part, lang) :
        (playback?.player(clip.url) || new Audio(clip.url));
      if (!player) throw new Error('Voice unavailable. Check Sound settings.');
      active.player = player;
      if (devices) {
        await withDeadline(() => devices.route(player), 5000,
          'Speaker connection timed out. Check Sound settings.', signal);
        if (speech !== active) return;
      }
      if (clip.provider === 'pindo') showBackupLabel(entry);
      if ((clip.local || clip.provider === 'prepared') && !entry.querySelector('.local-label')) {
        const label = document.createElement('small');
        label.className = 'local-label';
        label.textContent = clip.local ? (lang === 'en' ? 'Device voice · backup' : 'Device voice') : 'Prepared voice';
        entry.append(label);
        conversation.scrollTop = conversation.scrollHeight;
      }
      let endClip;
      let clipEnded = false;
      const ended = new Promise(resolve => {
        endClip = () => {
          const cacheable = clip.frames ? !clip.feed &&
            clip.frames.reduce((n, frame) => n + frame.length, 0) < 1000000 :
            clip.url?.length < 1000000 && clip.url.startsWith('data:audio/wav;base64,');
          if (!clipEnded && !signal.aborted && clip.key && cacheable &&
              (clip.provider !== 'pindo' || allowPindo())) {
            recentAudio.set(clip.key, clip);
            if (recentAudio.size > 4) recentAudio.delete(recentAudio.keys().next().value);
          }
          clipEnded = true;
          clearTimeout(active.watchdog);
          resolve();
        };
      });
      const failed = () => {
        if (speech !== active || active.player !== player || clipEnded) return;
        if (!recovering && (!clip.local || clip.fast)) {
          // Never restart an explanation from the top when a later clip fails.
          void speak(pending, lang, entry, null, '', true);
        } else {
          retryButton('The reply audio could not play. Check Sound settings.');
        }
      };
      player.onended = endClip;
      player.onerror = failed;
      player.onplaying = () => {
        if (speech !== active || active.player !== player) return;
        clearTimeout(active.slowTimer);
        setFace('speaking');
        const output = $('speaker-output');
        hint.textContent = output.value ?
          'Playing through ' + output.selectedOptions[0].textContent.slice(0, 48) :
          'Playing through the system speaker.';
        // A browser can stall after play() resolves without emitting error or ended.
        const monitor = () => {
          const position = player.currentTime;
          clearTimeout(active.watchdog);
          active.watchdog = setTimeout(() => {
            if (speech !== active || active.player !== player || clipEnded) return;
            if (player.ended) player.onended();
            else if (player.currentTime > position) monitor();
            else failed();
          }, player.local ? 90000 : 8000);
        };
        if (player.local || Number.isFinite(player.currentTime)) monitor();
      };
      try {
        await withDeadline(() => player.play(), 10000, 'Audio took too long to start.', signal);
      } catch (error) {
        if (speech !== active) return;
        if (error.name === 'NotAllowedError') {
          const blockedUrl = clip.url;
          const rest = remainder;
          appendPlayButton(entry, 'Play reply', () => void speak(pending, lang, entry, blockedUrl, rest));
          finish('Your browser paused audio. Tap Play reply to allow sound.');
        } else failed();
        return;
      }
      if (speech !== active) return;
      if (!remainder) {
        if (clipEnded) finish();
        else player.onended = () => { endClip(); finish(); };
        return;
      }
      const tail = remainder;
      const next = generate(nextPart(clip.local ? 160 : clip.frames ? 320 : 800)).catch(error => ({error}));
      signal.addEventListener('abort', endClip, {once: true});
      await ended;
      signal.removeEventListener('abort', endClip);
      if (speech !== active) return;
      pending = tail;
      active.player = null;
      preparing();
      clip = await next;
    }
  } catch (error) {
    if (speech !== active) return;
    const deviceTip = lang === 'en' && $('speaker-output').value && error.status === 503;
    retryButton(deviceTip ?
      'Set the robot as your computer’s default speaker, then choose system output for an installed English voice.' :
      error.message);
  }
}

function showBackupLabel(entry) {
  if (entry.querySelector('.pindo-label')) return;
  const notice = document.createElement('small');
  notice.className = 'pindo-label';
  notice.textContent = 'Pindo voice';
  entry.append(notice);
}

function appendSources(sources) {
  if (!sources?.length) return;
  const links = document.createElement('div');
  links.className = 'sources';
  for (const source of sources) {
    if (!source.url?.startsWith('https://')) continue;
    const link = document.createElement('a');
    link.href = source.url;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    link.textContent = source.label;
    links.appendChild(link);
  }
  conversation.appendChild(links);
  conversation.scrollTop = conversation.scrollHeight;
}

async function requestReply(body, onProgress, signal) {
  const response = await fetch('/api/chat', {
    method: 'POST',
    headers: {'Content-Type': 'application/json', Accept: 'application/x-ndjson'},
    body: JSON.stringify(body),
    signal,
  });
  if (!response.ok || !response.headers?.get('content-type')?.includes('application/x-ndjson')) {
    return jsonResponse(response);
  }
  const feed = eventReader(response, signal);
  let handedOff = false;
  try {
    while (!signal.aborted) {
      const event = await feed.next();
      if (signal.aborted) break;
      if (event.error) throw Object.assign(new Error(event.error), {answerUnavailable: true});
      if (event.reply) {
        const part = event.voice_part;
        if (body.stream_voice && typeof part === 'string' && part.trim() &&
            typeof event.reply.reply === 'string' && event.reply.reply.startsWith(part)) {
          handedOff = true;
          return {...event.reply, opening: {part, feed}};
        }
        return event.reply;
      }
      if (['thinking', 'researching', 'preparing'].includes(event.phase)) onProgress(event.phase);
    }
    throw new Error('The reply was interrupted. Please try again.');
  } finally {
    if (!handedOff) feed.close();
  }
}

async function ask(text, lang) {
  stopSpeech();
  $('starters').hidden = true;
  bubble(text, 'user', lang === 'auto' ? undefined : lang);
  const progress = document.createElement('div');
  progress.className = 'message-progress';
  progress.setAttribute('aria-hidden', 'true');
  conversation.appendChild(progress);
  const updateProgress = state => {
    setPhase(state, activityLabels[state]);
    progress.textContent = {
      researching: 'Checking sources…',
      preparing: 'Getting your spoken reply ready…',
      thinking: 'Generating a reply…',
    }[state];
    conversation.scrollTop = conversation.scrollHeight;
  };
  updateProgress('thinking');
  const timer = setTimeout(() => {
    progress.textContent = 'Still working on your reply…';
  }, 10000);
  try {
    const result = instantAnswer(text, lang) || await withDeadline(signal => requestReply({
      text, language: lang, session_id: sessionId, retrieval: $('retrieval').value, history,
      venue_demo: venueDemo,
      // Voice travels after the committed text, never holding up the answer.
      include_audio: false, stream_voice: !venueDemo && streamingReady(),
      allow_pindo_voice: lang !== 'en' && allowPindo(),
    }, updateProgress, signal), 60000, 'The reply took too long. Please try again.');
    if (typeof result?.reply !== 'string' || !result.reply.trim()) {
      throw new Error('The server sent an unreadable reply. Please try again.');
    }
    progress.remove();
    if (config.mode === 'live' && !venueDemo &&
        !['live_unavailable', 'source_unavailable', 'language_choice'].includes(result.source_mode)) {
      history.push({role: 'user', text}, {
        role: 'model', text: Array.from(result.reply).slice(0, MAX_QUESTION_LENGTH).join(''),
      });
      if (history.length > 6) history.splice(0, 2);
    }
    const replyLang = result.language || lang;
    const response = bubble(result.reply, 'bot', replyLang);
    if (result.voice_provider === 'pindo') showBackupLabel(response);
    if (result.source_mode === 'venue_demo' && result.directions?.length) {
      const path = document.createElement('div');
      path.className = 'directions';
      for (const step of result.directions) {
        const label = document.createElement('span');
        label.textContent = step;
        path.append(label);
      }
      response.append(path);
      conversation.scrollTop = conversation.scrollHeight;
    } else if (result.simulated && !venueDemo) {
      const notice = document.createElement('small');
      notice.textContent = config.mode === 'rehearsal' ? 'Prepared rehearsal reply' : 'Simulated reply';
      response.append(notice);
    }
    appendSources(result.sources);
    $('mood').textContent = result.reply.slice(0, 90);
    $('mood').lang = replyLang;
    setPhase('idle');
    hint.textContent = result.source_mode === 'live_unavailable' ?
      'Current information could not be verified.' : readyMessage();
    void speak(result.reply, replyLang, response, result.audio_url, result.remaining_speech,
      false, result.opening);
    return true;
  } catch (error) {
    progress.remove();
    const failed = bubble('Could not answer. ' + error.message);
    setPhase('idle', 'Please try again.');
    if (config.mode === 'live' && (error.answerUnavailable || error.status === 503 ||
        error.status === 504 || error.name === 'TimeoutError')) {
      const spokenLang = lang === 'auto' ?
        (lastSpeechLanguage === 'en' || /^(who|what|how|where|when|can|please|why)\b/i.test(text) ? 'en' : 'rw') : lang;
      const message = spokenLang === 'rw' ?
        'Ubu sinshoboye kugusubiza. Ongera ugerageze mu kanya.' :
        "I can't answer right now. Please try again in a moment.";
      failed.textContent = message;
      failed.lang = spokenLang;
      const detail = document.createElement('small');
      detail.textContent = error.message;
      failed.append(detail);
      // Pindo voices a clear status, never a fabricated answer or the visitor's question.
      void speak(message, spokenLang, failed, null, '', spokenLang === 'rw' && allowPindo());
    }
    return false;
  } finally {
    clearTimeout(timer);
  }
}

$('chat-form').addEventListener('submit', event => {
  event.preventDefault();
  const text = prompt.value.trim();
  if (!config || phase !== 'idle' || !text) return;
  if (Array.from(text).length > MAX_QUESTION_LENGTH) {
    hint.textContent = 'Shorten your question to 1,500 characters before sending.';
    return;
  }
  prompt.value = '';
  playback?.prime();
  void ask(text, language.value).then(answered => {
    if (!answered && !prompt.value) prompt.value = text;
  });
});

function updateStarters() {
  const english = language.value === 'en';
  if (config) $('status').textContent = venueDemo ? 'Venue demo' : modes[config.mode][0];
  $('try-venue').hidden = venueDemo;
  $('venue-note').hidden = !venueDemo;
  $('try-name').textContent = venueDemo ?
    (english ? 'Where is the exhibition?' : 'Imurikagurisha ribera he?') :
    (english ? 'What’s your name?' : 'Witwa nde?');
  $('try-can').textContent = venueDemo ?
    (english ? 'Who can help me?' : 'Ni nde wamfasha?') :
    (english ? 'What can you do?' : 'Ukora iki?');
  $('try-name').lang = $('try-can').lang = english ? 'en' : 'rw';
}
$('try-venue').addEventListener('click', () => {
  if (!config || phase !== 'idle') return;
  stopSpeech();
  venueDemo = true;
  updateStarters();
  setPhase('idle', 'Ask for directions to the exhibition or ask for help.');
});
for (const id of ['try-name', 'try-can']) {
  $(id).addEventListener('click', () => {
    if (!prompt.value.trim()) prompt.value = $(id).textContent;
    prompt.focus();
  });
}
$('new-chat').addEventListener('click', () => {
  if (!config || phase !== 'idle') return;
  stopSpeech();
  history.length = 0;
  recentAudio.clear();
  venueDemo = false;
  updateStarters();
  setPhase('idle');
  lastSpeechLanguage = null;
  conversation.replaceChildren();
  prompt.value = '';
  const english = language.value === 'en';
  $('mood').textContent = english ? 'Hello!' : 'Muraho neza!';
  $('mood').lang = english ? 'en' : 'rw';
  bubble(english ? 'Hi! I’m Nshuti. What’s on your mind?' :
    'Muraho! Nitwa Nshuti. Twaganira ku ki?', 'bot', $('mood').lang);
  $('starters').hidden = false;
  hint.textContent = readyMessage();
});
language.addEventListener('change', () => {
  updateStarters();
  stopSpeech();
  setPhase('idle');
  hint.textContent = readyMessage();
});

function closeRecording(capture) {
  clearTimeout(capture.timer);
  capture.stopMonitoring?.();
  capture.stream.getTracks().forEach(track => track.stop());
  if (recording === capture) recording = null;
}

function finishTurn(capture) {
  if (recording !== capture || capture.recorder.state !== 'recording') return;
  capture.discardSilence = Boolean(capture.stopMonitoring && capture.sampled && !capture.audioSignal);
  setPhase('transcribing', 'Finishing recording…');
  capture.stopMonitoring?.();
  clearTimeout(capture.timer);
  capture.timer = setTimeout(() => capture.recorder.onerror(), 5000);
  try {
    capture.recorder.stop();
  } catch {
    capture.recorder.onerror();
  }
}

function watchForPause(capture) {
  const AudioContext = window.AudioContext || window.webkitAudioContext;
  if (!AudioContext) return false;

  let context;
  try {
    context = new AudioContext();
    const source = context.createMediaStreamSource(capture.stream);
    const analyser = context.createAnalyser();
    analyser.fftSize = 1024;
    source.connect(analyser);
    const samples = new Float32Array(analyser.fftSize);
    const started = performance.now();
    let floor = 0.004;
    let voicedMs = 0;
    let lastVoice = started;
    let heardVoice = false;
    const timer = setInterval(() => {
      if (context.state !== 'running') return;
      analyser.getFloatTimeDomainData(samples);
      const rms = Math.sqrt(samples.reduce((energy, value) => energy + value * value, 0) / samples.length);
      capture.sampled = true;
      capture.audioSignal ||= rms >= 0.002;
      const now = performance.now();
      const threshold = Math.max(0.012, floor * 2.5);
      if (rms >= threshold) {
        voicedMs += AUDIO_CHECK_MS;
        lastVoice = now;
        heardVoice ||= voicedMs >= 200;
      } else if (!heardVoice) {
        floor = Math.max(0.002, floor * 0.9 + rms * 0.1);
        voicedMs = 0;
      } else if (now - lastVoice >= END_OF_TURN_MS) {
        finishTurn(capture);
      }
    }, AUDIO_CHECK_MS);
    capture.stopMonitoring = () => {
      capture.stopMonitoring = null;
      clearInterval(timer);
      source.disconnect();
      void context.close().catch(() => {});
    };
    void context.resume().catch(() => {
      capture.stopMonitoring?.();
      if (recording === capture && phase === 'recording') {
        hint.textContent = 'Recording… Tap again to send.';
      }
    });
    return true;
  } catch {
    if (context) void context.close().catch(() => {});
    return false;
  }
}

async function transcribe(capture) {
  const silent = capture.discardSilence ||
    (capture.stopMonitoring && capture.sampled && !capture.audioSignal);
  closeRecording(capture);
  if (silent) {
    setPhase('idle', 'No speech detected. Try recording again.');
    return;
  }
  const blob = new Blob(capture.chunks, {type: capture.recorder.mimeType});
  if (!blob.size) {
    setPhase('idle', 'No audio captured. Try recording again.');
    return;
  }
  const form = new FormData();
  const suffix = blob.type.includes('mp4') ? 'mp4' : blob.type.includes('ogg') ? 'ogg' : 'webm';
  form.append('audio', blob, 'question.' + suffix);
  setPhase('transcribing', 'Transcribing…');
  const timer = setTimeout(() => {
    if (phase === 'transcribing') hint.textContent = 'Still checking what you said…';
  }, 6500);
  try {
    const speechQuery = '/api/speech/transcribe?language=' + capture.lang +
      (capture.lang === 'auto' && lastSpeechLanguage === 'rw' ? '&language_hint=rw' : '');
    const result = await withDeadline(signal => api(speechQuery, {
      method: 'POST', body: form, signal,
    }), 60000, 'Speech recognition took too long. Please try again.');
    lastSpeechLanguage = result.detected_language || null;
    if (result.needs_confirmation &&
        (!$('review-voice').checked || !result.text?.trim() || result.detected_language === 'other')) {
      const lang = result.detected_language === 'rw' || capture.lang === 'rw' ? 'rw' : 'en';
      const message = result.detected_language === 'other' ?
        (lang === 'rw' ? "Wavuga mu Kinyarwanda cyangwa mu Cyongereza?" :
          'Could you speak in Kinyarwanda or English?') :
        lang === 'rw' ? 'Sinumvise neza. Wabivuga nanone?' :
        'I didn’t catch that clearly. Could you say it again?';
      const reply = bubble(message, 'bot', lang);
      const draft = typeof result.text === 'string' ? result.text.trim() : '';
      if (draft) {
        const review = document.createElement('button');
        review.type = 'button';
        review.className = 'replay';
        review.textContent = lang === 'rw' ? 'Reba ibyo numvise' : 'Review what I heard';
        review.addEventListener('click', () => {
          if (phase !== 'idle') return;
          if (prompt.value.trim()) {
            hint.textContent = 'Your draft is still here. Send or clear it before reviewing.';
            return;
          }
          stopSpeech();
          prompt.value = draft;
          prompt.focus();
          hint.textContent = 'Check names and numbers, then send when ready.';
        });
        reply.append(review);
      }
      setPhase('idle', message);
      void speak(message, lang, reply);
      return;
    }
    const text = typeof result.text === 'string' ? result.text.trim() : '';
    if (!text) {
      setPhase('idle', 'No speech recognized. Try recording again.');
      return;
    }
    if ($('review-voice').checked && Array.from(text).length <= MAX_QUESTION_LENGTH) {
      const review = () => {
        if (phase !== 'idle') return;
        if (prompt.value.trim()) {
          hint.textContent = 'Send or clear your draft before loading the transcript.';
          return;
        }
        prompt.value = text;
        prompt.focus();
        hint.textContent = 'Edit what I heard, then press Send for a spoken reply.';
      };
      setPhase('idle');
      if (prompt.value.trim()) {
        const entry = bubble(text, 'user', capture.lang === 'auto' ? undefined : capture.lang);
        const button = document.createElement('button');
        button.className = 'replay';
        button.type = 'button';
        button.textContent = 'Use transcript';
        button.addEventListener('click', review);
        entry.append(button);
        hint.textContent = 'Your draft is still here. Use the transcript when ready.';
      } else review();
      return;
    }
    if (Array.from(text).length > MAX_QUESTION_LENGTH) {
      if (!prompt.value) {
        prompt.value = text;
        prompt.focus();
      } else {
        bubble(text, 'user', capture.lang === 'auto' ? undefined : capture.lang);
      }
      setPhase('idle', 'The transcript exceeds 1,500 characters. Shorten it or record again.');
      return;
    }
    clearTimeout(timer);
    // Symbols and digits alone lose the language that the recognizer heard.
    const numericSpeech = capture.lang === 'auto' && !/\p{L}/u.test(text) &&
      ['rw', 'en'].includes(result.detected_language);
    await ask(text, numericSpeech ? result.detected_language : capture.lang);
  } catch (error) {
    bubble('Speech recognition: ' + error.message);
    setPhase('idle', 'Try the microphone again or type a question.');
  } finally {
    clearTimeout(timer);
  }
}

record.addEventListener('click', async () => {
  if (phase === 'recording' && recording?.recorder.state === 'recording') {
    finishTurn(recording);
    return;
  }
  if (!config || phase !== 'idle' || record.disabled) return;
  playback?.prime();
  const lang = language.value;
  setPhase('opening', 'Opening microphone…');
  stopSpeech();
  let stream;
  try {
    stream = await withDeadline(async signal => {
      const opened = await navigator.mediaDevices.getUserMedia(devices?.captureOptions() || {
        audio: {echoCancellation: true, noiseSuppression: true, channelCount: 1},
      });
      if (signal.aborted) opened.getTracks().forEach(track => track.stop());
      return opened;
    }, 15000, 'Opening the microphone took too long. Type a question or try again.');
    const formats = ['audio/webm;codecs=opus', 'audio/mp4', 'audio/ogg;codecs=opus'];
    const mimeType = formats.find(type => MediaRecorder.isTypeSupported(type));
    const recorder = new MediaRecorder(stream, mimeType ? {mimeType} : undefined);
    const capture = {recorder, stream, lang, chunks: [], timer: null};
    recording = capture;
    recorder.ondataavailable = event => {
      if (event.data.size) capture.chunks.push(event.data);
    };
    recorder.onstop = () => {
      if (recording === capture) void transcribe(capture);
    };
    recorder.onerror = () => {
      if (recording !== capture) return;
      closeRecording(capture);
      setPhase('idle', 'Recording failed. Try the microphone again.');
    };
    recorder.start();
    const autoEnd = watchForPause(capture);
    setPhase('recording', autoEnd ?
      'Listening… Pause to send, or tap again.' : 'Recording… Tap again to send.');
    capture.timer = setTimeout(() => {
      finishTurn(capture);
    }, 30000);
  } catch (error) {
    if (recording && recording.stream === stream) closeRecording(recording);
    else stream?.getTracks().forEach(track => track.stop());
    const message = error.name === 'NotAllowedError' ?
      'Microphone permission was denied. Enable it for this page or type a question.' :
      'Microphone unavailable. Check the device or type a question.';
    setPhase('idle', error.name === 'TimeoutError' ? error.message : message);
  }
});

updateStarters();
setPhase('idle');
void loadStatus();
