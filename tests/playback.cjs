const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {test} = require('node:test');
const vm = require('node:vm');

const source = readFileSync('src/currator/static/playback.js', 'utf8');
const url = 'data:audio/wav;base64,UklGRg==';

function setup({canRoute = true, decode, voices} = {}) {
  const speaker = {value: ''};
  const calls = [];
  const contexts = [];
  const sources = [];
  const buffer = {duration: 1};
  class AudioContext {
    constructor() {
      this.state = 'suspended';
      this.currentTime = 5;
      this.destination = {};
      contexts.push(this);
    }

    async resume() {
      calls.push('resume');
      this.state = 'running';
    }

    async close() {
      calls.push('close');
      this.state = 'closed';
    }

    async decodeAudioData(data) {
      calls.push(['decode', Buffer.from(data).toString('ascii')]);
      return decode ? decode() : buffer;
    }

    createBufferSource() {
      const node = {
        connect: destination => calls.push(['connect', destination]),
        start: () => calls.push('start'),
        stop: () => calls.push('stop'),
        disconnect: () => calls.push('disconnect'),
      };
      sources.push(node);
      return node;
    }
  }
  if (canRoute) AudioContext.prototype.setSinkId = async id => calls.push(['sink', id]);

  class Audio {
    constructor(src) { this.src = src; }
    async setSinkId(id) { calls.push(['media sink', id]); }
    async play() { calls.push('media play'); }
  }
  const window = {AudioContext};
  if (voices) {
    window.SpeechSynthesisUtterance = class {
      constructor(text) { this.text = text; }
    };
    window.speechSynthesis = {
      getVoices: () => voices,
      speak: utterance => {
        calls.push(['speak', utterance]);
        utterance.onstart();
      },
      cancel: () => calls.push('cancel speech'),
    };
  }
  const document = {getElementById: id => {
    assert.equal(id, 'speaker-output');
    return speaker;
  }};
  vm.runInNewContext(source, {window, document, Audio, atob});
  return {playback: window.NshutiPlayback, Audio, speaker, calls, contexts, sources, buffer};
}

test('primed Web Audio decodes and plays a reply on the system output', async () => {
  const {playback, Audio, calls, contexts, sources, buffer} = setup();
  assert.ok(playback.player(url) instanceof Audio);
  playback.prime();
  playback.prime();
  assert.deepEqual(calls, ['resume']);
  const player = playback.player(url);
  player.onplaying = () => calls.push('playing');
  player.onended = () => calls.push('ended');
  await player.play();
  assert.deepEqual(calls, ['resume', ['decode', 'RIFF'], ['connect', contexts[0].destination],
    'start', 'playing']);
  assert.equal(sources[0].buffer, buffer);
  contexts[0].currentTime += 0.5;
  assert.equal(player.currentTime, 0.5);
  sources[0].onended();
  assert.equal(calls.at(-1), 'ended');
  player.pause();
  assert.equal(sources[0].onended, null);
  assert.deepEqual(calls.slice(-2), ['stop', 'disconnect']);
});

test('explicit speakers are routed before playback and each output gets its own context', async () => {
  const {playback, speaker, calls, contexts} = setup();
  for (const id of ['robot-speaker', 'other-speaker']) {
    speaker.value = id;
    playback.prime();
    const player = playback.player(url);
    await player.setSinkId(id);
    await player.play();
    assert.deepEqual(calls.slice(-5), ['resume', ['sink', id], ['decode', 'RIFF'],
      ['connect', contexts.at(-1).destination], 'start']);
  }
  assert.equal(contexts.length, 2);
  assert.equal(contexts[0].state, 'closed');
});

test('pausing during decode prevents sources and events from starting', async () => {
  let finishDecode;
  const decoded = new Promise(resolve => { finishDecode = resolve; });
  const {playback, calls, sources, buffer} = setup({decode: () => decoded});
  playback.prime();
  const player = playback.player(url);
  player.onplaying = () => assert.fail('Cancelled reply started');
  const playing = player.play();
  player.pause();
  finishDecode(buffer);
  await playing;
  assert.deepEqual(calls, ['resume', ['decode', 'RIFF']]);
  assert.equal(sources.length, 0);
});

test('installed voices match the requested language on system output only', async () => {
  const localEnglish = {lang: 'EN_us', localService: true};
  const voices = [{lang: 'rw-RW', localService: false}, {lang: 'en-GB', localService: false},
    localEnglish];
  const {playback, speaker, calls} = setup({voices});
  assert.equal(playback.localVoice('en'), localEnglish);
  assert.equal(playback.localPlayer('Dore igitekerezo.', 'rw'), null);
  const player = playback.localPlayer('Here is an idea.', 'en');
  assert.equal(player.local, true);
  player.onplaying = () => calls.push('playing');
  await player.play();
  const [[action, utterance], playing] = calls;
  assert.equal(action, 'speak');
  assert.equal(utterance.text, 'Here is an idea.');
  assert.equal(utterance.voice, localEnglish);
  assert.equal(utterance.lang, localEnglish.lang);
  assert.equal(playing, 'playing');
  player.pause();
  assert.equal(calls.at(-1), 'cancel speech');

  speaker.value = 'robot-speaker';
  assert.equal(playback.localPlayer('Here is an idea.', 'en'), null);
  await assert.rejects(player.play(), /check the selected speaker/i);
  assert.equal(setup().playback.localPlayer('Here is an idea.', 'en'), null);
});

test('local English prefers a Natural voice on system output', () => {
  const ordinaryEnglish = {name: 'English', lang: 'en-US', localService: true};
  const naturalEnglish = {name: 'English (Natural)', lang: 'en-GB', localService: true};
  const voices = [
    {name: 'Remote English (Natural)', lang: 'en-US', localService: false},
    {name: 'French (Natural)', lang: 'fr-FR', localService: true},
    ordinaryEnglish,
    naturalEnglish,
  ];
  const {playback, speaker} = setup({voices});
  assert.equal(playback.localVoice('en'), naturalEnglish);
  speaker.value = 'robot-speaker';
  assert.equal(playback.localVoice('en'), null);
});

test('selected speakers without Web Audio routing use HTML media routing', async () => {
  const {playback, Audio, speaker, calls, contexts} = setup({canRoute: false});
  speaker.value = 'robot-speaker';
  playback.prime();
  assert.equal(contexts.length, 0);
  const player = playback.player(url);
  assert.ok(player instanceof Audio);
  assert.equal(player.src, url);
  await player.setSinkId(speaker.value);
  await player.play();
  assert.deepEqual(calls, [['media sink', 'robot-speaker'], 'media play']);
});
