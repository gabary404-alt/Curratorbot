const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const vm = require('node:vm');
const {webcrypto} = require('node:crypto');

class Element {
  constructor() {
    this.children = [];
    this.listeners = {};
    this.value = '';
    this.classList = {toggle() {}, add() {}, remove() {}};
  }
  addEventListener(name, callback) { this.listeners[name] = callback; }
  setAttribute(name, value) { this[name] = value; }
  focus() {}
  appendChild(child) { child.parent = this; this.children.push(child); return child; }
  append(child) { this.appendChild(child); }
  replaceChildren(...children) { this.children = children; }
  remove() {
    if (this.parent) this.parent.children = this.parent.children.filter(child => child !== this);
  }
  querySelector() { return null; }
}

const elements = new Map();
const element = id => {
  if (!elements.has(id)) elements.set(id, new Element());
  return elements.get(id);
};
const config = {
  mode: 'rehearsal', speech_input: ['rw', 'en'], speech_output: ['rw', 'en'],
};
const requests = [];
const timers = new Map();
let timerId = 0;
let audioPlays = 0;
let audioPauses = 0;
let stoppedTracks = 0;
let pendingTts;
let speechRequests = 0;
let useDeferredTts = false;
let microphoneError = null;
let capture;
let utterances = [];
let audioLevel = 0;
let clock = 0;
let sampleAudio;
let audioContextCloses = 0;
let transcription = {text: 'What is your name?'};

class Recorder {
  static isTypeSupported() { return true; }
  constructor() { this.mimeType = 'audio/webm'; capture = this; this.state = 'inactive'; }
  start() { this.state = 'recording'; }
  stop() {
    this.state = 'inactive';
    this.ondataavailable({data: new Blob(['clip'], {type: this.mimeType})});
    this.onstop();
  }
}

class Audio {
  constructor(url) { this.url = url; }
  play() { audioPlays++; this.onplaying?.(); return Promise.resolve(); }
  pause() { audioPauses++; }
}

element('lang').value = 'rw';
element('retrieval').value = 'auto';
const environment = {
  document: {getElementById: element, createElement: () => new Element()},
  crypto: webcrypto, AbortController, Blob, FormData, TextDecoderStream,
  Audio, MediaRecorder: Recorder,
  SpeechSynthesisUtterance: class { constructor(text) { this.text = text; } },
  navigator: {mediaDevices: {async getUserMedia() {
    if (microphoneError) throw microphoneError;
    return {getTracks: () => [{stop() { stoppedTracks++; }}]};
  }}},
  setTimeout(callback, delay) { timers.set(++timerId, {callback, delay}); return timerId; },
  clearTimeout(id) { timers.delete(id); },
  setInterval(callback) { sampleAudio = callback; return 1; },
  clearInterval() { sampleAudio = null; },
  performance: {now: () => clock},
  window: {NshutiPlayback: {prime() {}, player() {}, localVoice() {}},
    MediaRecorder: Recorder, speechSynthesis: {
    cancel() {}, getVoices: () => [{lang: 'en-US'}],
    speak(utterance) { utterances.push(utterance); utterance.onstart?.(); },
  }},
  async fetch(path, options = {}) {
    requests.push({path, options});
    let data;
    if (path === '/api/status') data = config;
    else if (path === '/api/speech/synthesize') {
      speechRequests++;
      if (useDeferredTts) data = await new Promise(resolve => { pendingTts = resolve; });
      else data = {audio_url: 'https://api.pindo.io/test.wav'};
    } else if (path.startsWith('/api/speech/transcribe')) data = transcription;
    else data = {reply: 'Currator', simulated: true, sources: []};
    return {ok: true, json: async () => data};
  },
};
const context = vm.createContext(environment);
vm.runInContext(readFileSync('src/currator/static/app.js', 'utf8'), context);
const flush = async () => {
  for (let i = 0; i < 60; i++) await Promise.resolve();
};
const value = source => vm.runInContext(source, context);
const expire = delay => {
  const timer = Array.from(timers).find(([, entry]) => entry.delay === delay);
  assert.ok(timer, `Expected a pending ${delay}ms timer`);
  timers.delete(timer[0]);
  timer[1].callback();
};
const latestMessage = () => element('conversation').children.at(-1).textContent;

let completed = false;
process.on('beforeExit', () => {
  if (!completed && !process.exitCode) {
    console.error('Console scenario did not finish.');
    process.exitCode = 1;
  }
});

(async () => {
  await flush();
  assert.equal(element('status').textContent, 'Voice rehearsal');
  assert.equal(element('record').disabled, false);

  useDeferredTts = true;
  await value("ask('Muraho', 'rw')");
  await flush();
  assert.equal(speechRequests, 1);
  element('stop-audio').listeners.click();
  pendingTts({audio_url: 'https://api.pindo.io/old.wav'});
  await flush();
  assert.equal(audioPlays, 0);
  assert.equal(element('stop-audio').disabled, true);
  console.log('PASS Stop speech cancels a pending TTS response');

  useDeferredTts = false;
  await value("ask('Muraho', 'rw')");
  await flush();
  assert.equal(audioPlays, 1);
  element('lang').value = 'en';
  element('lang').listeners.change();
  assert.ok(audioPauses > 0);
  console.log('PASS Language change interrupts playback');

  await element('record').listeners.click();
  assert.equal(element('lang').disabled, true);
  assert.equal(element('send').disabled, true);
  assert.equal(value('phase'), 'recording');
  assert.equal(timers.size, 1);
  // Even an external language change cannot change the captured recording's language.
  element('lang').value = 'rw';
  await element('record').listeners.click();
  await flush();
  assert.ok(requests.some(request => request.path === '/api/speech/transcribe?language=en'));
  assert.ok(requests.some(request => request.path === '/api/chat' &&
    JSON.parse(request.options.body).language === 'en'));
  assert.equal(stoppedTracks, 1);
  assert.equal(timers.size, 0);
  assert.equal(value('phase'), 'idle');
  assert.equal(utterances.length, 0);
  assert.equal(element('face')['data-state'], 'speaking');
  console.log('PASS Recording keeps its language and releases microphone tracks');

  await element('record').listeners.click();
  capture.onerror();
  await flush();
  assert.equal(stoppedTracks, 2);
  assert.equal(value('phase'), 'idle');
  assert.equal(timers.size, 0);
  console.log('PASS Recorder error releases tracks and resets controls');

  microphoneError = Object.assign(new Error(), {name: 'NotAllowedError'});
  await element('record').listeners.click();
  assert.equal(value('phase'), 'idle');
  assert.match(element('hint').textContent, /permission was denied/);
  console.log('PASS Microphone permission failure returns to text input');

  microphoneError = null;
  environment.window.AudioContext = class {
    state = 'running';
    createMediaStreamSource() { return {connect() {}, disconnect() {}}; }
    createAnalyser() {
      return {getFloatTimeDomainData(samples) { samples.fill(audioLevel); }};
    }
    async resume() {}
    async close() { audioContextCloses++; }
  };
  const sample = (level, count) => {
    audioLevel = level;
    for (let i = 0; i < count; i++) {
      clock += 50;
      sampleAudio();
    }
  };
  const beforeTurn = requests.filter(request => request.path === '/api/chat').length;
  await element('record').listeners.click();
  sample(0, 22);
  assert.equal(value('phase'), 'recording');
  sample(0.08, 6);
  sample(0, 8);
  assert.equal(value('phase'), 'recording');
  sample(0.06, 6);
  sample(0, 14);
  await flush();
  assert.equal(value('phase'), 'idle');
  assert.equal(requests.filter(request => request.path === '/api/chat').length, beforeTurn + 1);
  assert.equal(audioContextCloses, 1);
  assert.equal(sampleAudio, null);
  console.log('PASS A pause after speech sends one turn and releases the microphone');

  transcription = {text: 'Nagiye i Kigali', detected_language: 'rw', needs_confirmation: true};
  await element('record').listeners.click();
  await element('record').listeners.click();
  await flush();
  assert.equal(element('prompt').value, '');
  assert.equal(requests.filter(request => request.path === '/api/chat').length, beforeTurn + 1);
  assert.ok(element('conversation').children.some(entry => /Wabivuga nanone/.test(entry.textContent)));
  assert.equal(JSON.parse(requests.at(-1).options.body).language, 'rw');
  const unclear = element('conversation').children.find(el => /Wabivuga nanone/.test(el.textContent));
  const review = unclear.children.find(el => el.textContent === 'Reba ibyo numvise');
  element('prompt').value = 'my draft';
  review.listeners.click();
  assert.equal(element('prompt').value, 'my draft');
  element('prompt').value = '';
  review.listeners.click();
  assert.equal(element('prompt').value, 'Nagiye i Kigali');
  assert.equal(requests.filter(request => request.path === '/api/chat').length, beforeTurn + 1);
  element('prompt').value = '';
  console.log('PASS Unclear Kinyarwanda asks for a spoken retry without filling the composer');

  const tail = 'extra words '.repeat(100).trim();
  const begin = requests.length;
  const plays = audioPlays;
  context.tail = tail;
  const longReply = value("speak('Intro. ' + tail, 'en', document.createElement('div'), 'intro.wav', tail)");
  await flush();
  assert.equal(audioPlays, plays + 1);
  assert.equal(requests.length, begin + 1);
  value('speech.player.onended()');
  await flush();
  assert.equal(audioPlays, plays + 2);
  value('speech.player.onended()');
  await longReply;
  assert.equal(audioPlays, plays + 3);
  assert.equal(requests.slice(begin).map(r => JSON.parse(r.options.body).text).join(' '), tail);
  value('speech.player.onended()');
  console.log('PASS Long replies prefetch the next clip and speak the complete text in order');

  const normalFetch = environment.fetch;
  environment.fetch = async () => ({
    ok: false, status: 502, json: () => JSON.parse('<html>Bad Gateway</html>'),
  });
  element('prompt').value = 'Keep my question';
  element('chat-form').listeners.submit({preventDefault() {}});
  await flush();
  assert.match(latestMessage(), /unreadable response/);
  assert.equal(element('prompt').value, 'Keep my question');
  assert.equal(element('send').disabled, false);
  console.log('PASS HTML gateway failure preserves the typed draft and permits retry');

  let readLate;
  let chatSignal;
  let streamCanceled = false;
  environment.fetch = async (_path, options) => {
    chatSignal = options.signal;
    return {
      ok: true, headers: {get: () => 'application/x-ndjson'},
      body: {pipeThrough: () => ({getReader: () => ({
        read: () => new Promise(resolve => { readLate = resolve; }),
        cancel: async () => { streamCanceled = true; }, releaseLock() {},
      })})},
    };
  };
  element('chat-form').listeners.submit({preventDefault() {}});
  await flush();
  expire(10000);
  assert.equal(element('send').disabled, true);
  expire(60000);
  await flush();
  assert.equal(chatSignal.aborted, true);
  assert.equal(streamCanceled, true);
  assert.match(latestMessage(), /took too long/);
  assert.equal(element('prompt').value, 'Keep my question');
  assert.equal(element('send').disabled, false);
  readLate({done: false, value: '{"phase":"researching","reply":{"reply":"Late"}}\n'});
  await flush();
  assert.equal(value('phase'), 'idle');
  assert.doesNotMatch(latestMessage(), /Late/);
  console.log('PASS Stalled reply stream times out and late progress cannot change the console');

  let sttLate;
  environment.fetch = () => new Promise(resolve => { sttLate = resolve; });
  await element('record').listeners.click();
  await element('record').listeners.click();
  await flush();
  expire(60000);
  await flush();
  assert.equal(value('phase'), 'idle');
  assert.match(latestMessage(), /Speech recognition took too long/);
  sttLate({ok: true, json: async () => ({text: 'Late transcript'})});
  await flush();
  assert.doesNotMatch(latestMessage(), /Late transcript/);
  console.log('PASS Stalled transcription releases the console and ignores late text');

  const normalMic = environment.navigator.mediaDevices.getUserMedia;
  let openLate;
  environment.navigator.mediaDevices.getUserMedia = () => new Promise(resolve => { openLate = resolve; });
  const tracksBefore = stoppedTracks;
  const opening = element('record').listeners.click();
  expire(15000);
  await opening;
  assert.equal(element('send').disabled, false);
  assert.match(element('hint').textContent, /Opening the microphone took too long/);
  openLate({getTracks: () => [{stop() { stoppedTracks++; }}]});
  await flush();
  assert.equal(stoppedTracks, tracksBefore + 1);
  assert.equal(value('phase'), 'idle');
  environment.navigator.mediaDevices.getUserMedia = normalMic;
  console.log('PASS Unanswered microphone permission returns to typing and releases late tracks');

  environment.fetch = normalFetch;
  element('prompt').value = '';
  transcription = {text: 'q'.repeat(1501)};
  const recentChats = () => requests.filter(request => request.path === '/api/chat').length;
  const chatsBefore = recentChats();
  await element('record').listeners.click();
  await element('record').listeners.click();
  await flush();
  assert.equal(element('prompt').value.length, 1501);
  assert.match(element('hint').textContent, /Shorten it/);
  assert.equal(recentChats(), chatsBefore);
  element('chat-form').listeners.submit({preventDefault() {}});
  await flush();
  assert.equal(recentChats(), chatsBefore);
  element('prompt').value = element('prompt').value.slice(1);
  element('chat-form').listeners.submit({preventDefault() {}});
  await flush();
  assert.equal(recentChats(), chatsBefore + 1);
  console.log('PASS Overlong transcripts remain editable and only submit after shortening');

  const requestCount = requests.length;
  await element('record').listeners.click();
  sample(0, 22);
  await element('record').listeners.click();
  await flush();
  assert.match(element('hint').textContent, /No speech detected/);
  await element('record').listeners.click();
  sample(0, 22);
  expire(30000);
  await flush();
  assert.match(element('hint').textContent, /No speech detected/);
  assert.equal(requests.length, requestCount);
  console.log('PASS Monitored silence stays local on manual stop and the recording cap');

  environment.window.AudioContext.prototype.resume = async () => { throw new Error('Audio monitor blocked'); };
  transcription = {text: 'Can I still send?'};
  await element('record').listeners.click();
  await flush();
  assert.match(element('hint').textContent, /Tap again to send/);
  await element('record').listeners.click();
  await flush();
  assert.equal(recentChats(), chatsBefore + 2);
  console.log('PASS Manual send still works without audio monitoring');

  useDeferredTts = true;
  const pendingSpeech = value("speak('Intro. Tail', 'en', document.createElement('div'), 'intro.wav', 'Tail')");
  await flush();
  value('speech.player.onended()');
  await flush();
  assert.equal(element('face')['data-state'], 'preparing');
  expire(50000);
  await pendingSpeech;
  assert.equal(element('face')['data-state'], 'idle');
  assert.equal(element('stop-audio').disabled, true);
  console.log('PASS A stalled follow-up clip shows preparation then recovers');

  value("config = null; setPhase('idle')");
  environment.fetch = () => new Promise(() => {});
  const connecting = value('loadStatus()');
  expire(10000);
  await connecting;
  assert.equal(element('status').textContent, 'Disconnected');
  environment.fetch = normalFetch;
  element('status').children.at(-1).listeners.click();
  await flush();
  assert.equal(element('status').textContent, 'Voice rehearsal');
  assert.equal(element('send').disabled, false);
  console.log('PASS Unresponsive startup offers a successful reconnection');

  await element('record').listeners.click();
  capture.stop = () => { capture.state = 'inactive'; };
  await element('record').listeners.click();
  expire(5000);
  assert.equal(element('send').disabled, false);
  assert.equal(element('record').disabled, false);
  assert.match(element('hint').textContent, /Recording failed/);
  console.log('PASS Missing recorder stop event releases the microphone and controls');

  useDeferredTts = false;
  element('lang').value = 'en';
  element('try-venue').listeners.click();
  assert.equal(element('venue-note').hidden, false);
  assert.equal(element('status').textContent, 'Venue demo');
  assert.equal(element('retrieval').disabled, true);
  assert.equal(element('try-name').textContent, 'Where is the exhibition?');
  environment.fetch = async (path, options) => {
    if (path === '/api/speech/synthesize') return normalFetch(path, options);
    assert.equal(path, '/api/chat');
    assert.equal(JSON.parse(options.body).venue_demo, true);
    return {ok: true, json: async () => ({
      reply: 'Turn left.', language: 'en', audio_url: null, simulated: true,
      source_mode: 'venue_demo', directions: ['Reception', 'Turn left', 'First room'],
    })};
  };
  await value("ask('Where is the exhibition?', 'en')");
  const route = element('conversation').children.at(-1).children.at(-1);
  assert.deepEqual(route.children.map(el => el.textContent), ['Reception', 'Turn left', 'First room']);
  element('new-chat').listeners.click();
  assert.equal(value('venueDemo'), false);
  assert.equal(element('venue-note').hidden, true);
  assert.equal(element('status').textContent, 'Voice rehearsal');
  assert.equal(element('retrieval').disabled, false);
  assert.equal(element('conversation').children.length, 1);
  console.log('PASS Venue demo displays the route and New chat clears it');

  environment.fetch = normalFetch;
  config.speech_input.push('auto');
  element('lang').value = 'auto';
  element('lang').listeners.change();
  transcription = {text: '3 + 5 = 8', detected_language: 'en'};
  await element('record').listeners.click();
  await element('record').listeners.click();
  await flush();
  const numericChat = requests.filter(r => r.path === '/api/chat').at(-1);
  assert.equal(JSON.parse(numericChat.options.body).text, '3 + 5 = 8');
  assert.equal(JSON.parse(numericChat.options.body).language, 'en');
  console.log('PASS Auto keeps the spoken language when only digits and symbols are transcribed');

  value('stopSpeech()');
  config.mode = 'live';
  config.pindo_voice_available = true;
  element('allow-pindo').checked = true;
  const synth = [];
  const payloads = [];
  let questionReply;
  let failures = [];
  environment.fetch = async (path, options) => {
    const body = JSON.parse(options.body);
    if (path === '/api/chat') {
      payloads.push(body);
      return {ok: true, json: async () => questionReply};
    }
    assert.equal(path, '/api/speech/synthesize');
    synth.push(body);
    if (failures.length) {
      const status = failures.shift();
      return {ok: false, status, json: async () => ({detail: 'Temporary failure'})};
    }
    return {ok: true, json: async () => ({
      provider: body.prefer_pindo_voice ? 'pindo' : 'currator', audio_url: 'fresh.wav',
    })};
  };
  for (const language of ['rw','en']) {
    element('lang').value = language;
    questionReply = {language, reply: language === 'rw' ? 'Yego.' : 'Yes.', audio_url: null};
    const start = audioPlays;
    element('prompt').value = 'A typed question';
    element('chat-form').listeners.submit({preventDefault() {}});
    await flush();
    assert.equal(payloads.at(-1).include_audio, false);
    assert.equal(synth.at(-1).text, questionReply.reply);
    assert.equal(synth.at(-1).allow_pindo_voice, language === 'rw');
    assert.equal(audioPlays, start + 1);
    value('speech.player.onended()');
  }
  console.log('PASS Both typed languages show text and automatically speak a null-audio response');

  questionReply = {language:'rw',reply:'Muraho!',audio_error:'Timed out',audio_url:null};
  const beforeRecovery = audioPlays;
  await value("ask('Witwa nde?', 'rw')");
  await flush();
  assert.equal(audioPlays, beforeRecovery + 1);
  const stale = value('speech.player');
  stale.onerror();
  await flush();
  assert.equal(audioPlays, beforeRecovery + 2);
  assert.equal(synth.at(-1).prefer_pindo_voice, true);
  stale.onerror();
  await flush();
  assert.equal(audioPlays, beforeRecovery + 2);
  value('speech.player.onerror()');
  await flush();
  assert.equal(value('speech'), null);
  assert.equal(audioPlays, beforeRecovery + 2);
  assert.equal(element('conversation').children.at(-1).children.at(-1).textContent, 'Try speech again');
  console.log('PASS Audio timeout and device decode failures recover once, ignoring stale players');

  const beforeGateway = synth.length;
  failures = [502];
  await value("ask('Retry', 'rw')");
  await flush();
  assert.equal(synth.length, beforeGateway + 2);
  value('speech.player.onended()');
  failures = [429];
  await value("ask('Quota', 'rw')");
  await flush();
  assert.equal(synth.length, beforeGateway + 3);
  assert.equal(value('speech'), null);
  console.log('PASS Gateway refusal retries once, quota errors never loop');

  environment.Audio = class extends Audio {
    constructor(url) { super(url); this.currentTime = 0; }
  };
  const startStall = audioPlays;
  await value("speak('First. Next.', 'rw', document.createElement('div'), 'intro.wav')");
  expire(8000);
  await flush();
  assert.equal(audioPlays, startStall + 2);
  value('stopSpeech()');
  assert.equal(timers.size, 0);
  console.log('PASS Stalled playback gets a single recovery and Stop cancels its watchdog');

  environment.Audio = Audio;
  const startSoak = audioPlays;
  for (let i=0;i<200;i++) {
    const lang = i % 2 ? 'en' : 'rw';
    questionReply = {language:lang,reply:'Answer ' + i,audio_url:null};
    await value("ask('Question " + i + "', '" + lang + "')");
    await flush();
    assert.equal(synth.at(-1).text, 'Answer ' + i);
    assert.ok(payloads.at(-1).history.length <= 6);
    value('speech.player.onended()');
    assert.equal(timers.size, 0);
  }
  assert.equal(audioPlays, startSoak + 200);
  assert.equal(value('history.length'), 6);
  element('new-chat').listeners.click();
  assert.equal(value('history.length'), 0);
  console.log('PASS 200 alternating spoken browser replies keep three exchanges and release timers');

  questionReply = {language:'rw',reply:'a'.repeat(1499) + '😀',audio_url:'ready.wav'};
  await value("ask('History', 'rw')");
  await flush();
  assert.equal(value('history.at(-1).text.endsWith("😀")'), true);
  value('stopSpeech()');
  console.log('PASS Unicode history cutoff keeps complete characters');

  const online = environment.fetch;
  environment.fetch = (path, options) => path === '/api/chat' ?
    {ok:false,status:503,json:async()=>({detail:'Unavailable'})} : online(path, options);
  const beforeOutage = synth.length;
  const answered = await value("ask('Private synthetic question', 'rw')");
  await flush();
  assert.equal(answered,false);
  assert.equal(synth.length, beforeOutage + 1);
  assert.equal(synth.at(-1).prefer_pindo_voice, true);
  assert.equal(synth.at(-1).text.includes('Private'), false);
  assert.match(synth.at(-1).text,/sinshoboye/);
  value('speech.player.onended()');
  console.log('PASS Outage speech sends only a fixed status to Pindo and preserves the question');

  environment.fetch = online;
  environment.Audio = class extends Audio {
    play() { return Promise.reject(Object.assign(new Error('Blocked'),{name:'NotAllowedError'})); }
  };
  const blockedCalls = synth.length;
  questionReply = {language:'rw',reply:'Yego.',audio_url:'ready.wav'};
  await value("ask('Blocked', 'rw')");
  await flush();
  const playButton = element('conversation').children.at(-1).children.at(-1);
  assert.equal(playButton.textContent,'Play reply');
  environment.Audio = Audio;
  playButton.listeners.click();
  await flush();
  assert.equal(value('speech.player.url'),'ready.wav');
  assert.equal(synth.length,blockedCalls);
  value('speech.player.onended()');
  console.log('PASS Browser permission denial reuses the same audio after a gesture');

  element('new-chat').listeners.click();
  const short = 'Nitwa Nshuti.';
  const path = '/api/speech/prepared/' + 'a'.repeat(24);
  config.short_answers = {'witwa nde': {reply: short,language:'rw'}};
  config.prepared_speech = {rw:[short]};
  config.prepared_urls = {rw:{[short]:path}};
  let clipGets = 0;
  environment.fetch = async (url,options) => {
    if (url !== path) return online(url,options);
    clipGets++;
    return {ok:true,json:async()=>({audio_url:'cached.wav'})};
  };
  const chatCount = payloads.length;
  for (const lang of ['auto','rw']) {
    await value("ask('WITWA nde?!', '" + lang + "')");
    await flush();
    assert.equal(value('speech.player.url'), 'cached.wav');
    value('speech.player.onended()');
  }
  assert.equal(payloads.length,chatCount);
  assert.equal(clipGets,1);
  assert.equal(value('history.at(-1).text'),short);
  assert.equal(value("instantAnswer('Witwa nde? Tell me about this.', 'rw')"),null);
  assert.equal(value("instantAnswer('Witwa nde?', 'en')"),null);
  element('retrieval').value='on';
  assert.equal(value("instantAnswer('Witwa nde?', 'auto')"),null);
  element('retrieval').value='auto';
  assert.equal(value("instantAnswer('constructor', 'auto')"),null);
  assert.equal(value("venueDemo = true; instantAnswer('Witwa nde?', 'auto')"),null);
  value('venueDemo = false');
  console.log('PASS Prepared replies reuse one clip and respect language, history, sources and venue mode');

  let release;
  environment.fetch = async () => new Promise(resolve => {
    release = () => resolve({ok:true,json:async()=>({audio_url:'slower.wav'})});
  });
  const loading = value("speak('A later answer.', 'en', document.createElement('div'))");
  await flush();
  expire(3000);
  assert.match(element('hint').textContent,/automatically/);
  clock += 20000;
  release();
  await loading;
  assert.equal(value('speech.player.url'),'slower.wav');
  value('speech.player.onended()');
  assert.equal(timers.size,0);
  console.log('PASS A delayed answer can still start automatically after 20 simulated seconds');

  environment.fetch = online;
  const startLong = synth.length;
  const prefix = 'This is a complete thought for Nshuti.';
  const longer = prefix + ' ' + 'Ibiti bitanga umwuka mwiza. '.repeat(38).trimEnd();
  environment.longer = longer;
  const delivery = value("speak(longer, 'rw', document.createElement('div'))");
  await flush();
  for (let i=0;i<6 && value('speech');i++) {
    value('speech.player.onended()');
    await flush();
  }
  assert.equal(value('speech'),null);
  await delivery;
  const parts = synth.slice(startLong).map(s=>s.text);
  assert.ok(parts[0].endsWith('.'));
  assert.ok(parts[0].length <= 160 && parts.every(p=>p.length <=800));
  assert.equal(parts.join(' '),longer);
  assert.equal(timers.size,0);
  console.log('PASS First speech segment is short and the full long reply is delivered in order');

  const device = environment.window.NshutiPlayback;
  device.localVoice = lang => lang === 'en';
  device.localPlayer = () => Object.assign(new Audio('installed'),{local:true});
  const initialCloud = synth.length;
  await value("speak('An unscripted English answer.', 'en', document.createElement('div'))");
  assert.equal(value('speech.player.url'),'fresh.wav');
  assert.equal(synth.length,initialCloud + 1);
  value('speech.player.onended()');
  console.log('PASS Conversational English takes priority over an installed system voice');
  failures = [503];
  await value("speak('Another English answer.', 'en', document.createElement('div'))");
  assert.equal(value('speech.player.url'),'installed');
  assert.equal(synth.length,initialCloud + 2);
  value('speech.player.onended()');
  assert.equal(timers.size,0);
  console.log('PASS English uses a device backup only after an online failure');

  let renders = 0;
  environment.fetch = async () => ({ok:true,json:async()=>({
    provider:'pindo',audio_url:'data:audio/wav;base64,' + (++renders),
  })});
  for (const part of ['A','A','B','C','D','E','A']) {
    await value("speak('" + part + "', 'rw', document.createElement('div'))");
    value('speech.player.onended()');
  }
  assert.equal(renders,6);
  assert.equal(value('recentAudio.size'),4);
  element('allow-pindo').listeners.change();
  assert.equal(value('recentAudio.size'),0);
  await value("speak('B', 'rw', document.createElement('div'))");
  value('speech.player.onended()');
  assert.equal(value('recentAudio.size'),1);
  element('new-chat').listeners.click();
  assert.equal(value('recentAudio.size'),0);
  console.log('PASS A small audio cache reuses exact replies and clears on backup changes or New chat');
  // The first NDJSON line commits text. Control the rest independently.
  config.stream_voice = true;
  environment.window.TextDecoderStream = TextDecoderStream;
  device.canStream = () => true;
  device.localVoice = () => null;
  const blankFeed = () => {
    let release;
    let cancelled = false;
    const reader = {
      read() { return new Promise(resolve => { release = resolve; }); },
      cancel: async () => { cancelled = true; release?.({done:true}); },
      releaseLock() {},
    };
    return {
      response: {ok:true, headers:{get:()=> 'application/x-ndjson'},
        body:{pipeThrough:()=>({getReader:()=>reader})}},
      send(value) { release({done:false, value}); },
      cancelled: () => cancelled,
    };
  };
  let feed;
  const livePosts = [];
  environment.fetch = async (path, options) => {
    livePosts.push([path,JSON.parse(options.body)]);
    return feed.response;
  };
  const answer = 'Dore igisubizo.';
  const beginStreamedTurn = async () => {
    element('new-chat').listeners.click();
    element('allow-pindo').checked = true;
    feed = blankFeed();
    const question = value("ask('Sobanura', 'auto')");
    await flush();
    const line = JSON.stringify({reply:{reply:answer,language:'rw'},voice_part:answer});
    feed.send(line.slice(0,10));
    await flush();
    feed.send(line.slice(10)+'\n');
    assert.equal(await question,true);
    await flush();
    assert.equal(latestMessage(),answer);
    assert.equal(value('history.length'),2);
    assert.equal(value('phase'),'idle');
    assert.equal(element('stop-audio').disabled,false);
    assert.equal(livePosts.at(-1)[1].stream_voice,true);
    assert.equal(livePosts.at(-1)[1].allow_pindo_voice,true);
  };
  await beginStreamedTurn();
  feed.send(JSON.stringify({provider:'pindo',audio_url:'backup.wav'})+'\n');
  await flush();
  assert.equal(value('speech.player.url'),'backup.wav');
  value('speech.player.onended()');
  assert.equal(livePosts.length,1);
  assert.equal(feed.cancelled(), true);
  console.log('PASS Text is visible before audio arrives and a backup plays without a second request');

  for (const action of ['stop-audio','new-chat','allow-pindo']) {
    await beginStreamedTurn();
    const count = audioPlays;
    if (action === 'allow-pindo') {
      element(action).checked = false;
      element(action).listeners.change();
    } else element(action).listeners.click();
    assert.equal(feed.cancelled(),true);
    feed.send('{"audio_url":"stale.wav","provider":"pindo"}\n');
    await flush();
    assert.equal(value('speech'),null);
    assert.equal(audioPlays,count);
    assert.equal(value('history.length'),action === 'new-chat' ? 0 : 2);
    assert.equal(timers.size,0);
  }
  console.log('PASS Stop, New chat and revoking Pindo close a pending voice without stale playback');

  for (const failure of ['timeout','provider']) {
    await beginStreamedTurn();
    if (failure==='timeout') expire(50000);
    else feed.send('{"voice_error":true}\n');
    await flush();
    assert.equal(latestMessage(),answer);
    assert.equal(value('history.length'),2);
    assert.equal(feed.cancelled(),true);
    assert.equal(element('send').disabled,false);
    assert.equal(element('conversation').children.at(-1).children.at(-1).textContent,'Try speech again');
    assert.equal(timers.size,0);
  }
  assert.equal(livePosts.length,6);
  assert.ok(livePosts.every(([path])=>path === '/api/chat'));
  console.log('PASS Post-text timeout and voice rejection leave one answer and permit a fresh turn');
  completed = true;
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
