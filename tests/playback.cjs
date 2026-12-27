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

    createBuffer(channels, length, sampleRate) {
      assert.equal(channels, 1);
      const samples = new Float32Array(length);
      return {duration: length / sampleRate, sampleRate, getChannelData: channel => {
        assert.equal(channel, 0);
        return samples;
      }};
    }

    createBufferSource() {
      const node = {
        connect: destination => calls.push(['connect', destination]),
        start: when => calls.push(when === undefined ? 'start' : ['start', when]),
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

const pcm = Buffer.from([0, 128, 0, 0, 255, 127]).toString('base64');

function stream(setupOptions = {}) {
  const state = setup(setupOptions);
  let deliver;
  const feed = {
    next: () => new Promise(resolve => { deliver = resolve; }),
    close: () => state.calls.push('close feed'),
  };
  const clip = {frames: [pcm], feed};
  const send = async event => {
    deliver(event);
    await new Promise(setImmediate);
  };
  return {...state, clip, send};
}

test('PCM starts before the stream ends and schedules adjacent 24 kHz buffers', async () => {
  const {playback, clip, send, calls, sources} = stream();
  playback.prime();
  const player = playback.streamPlayer(clip);
  let ended = 0;
  player.onplaying = () => calls.push('playing');
  player.onended = () => ended++;
  await player.play();
  assert.equal(sources.length, 1);
  assert.equal(calls.at(-1), 'playing');
  const first = sources[0].buffer;
  assert.equal(first.sampleRate, 24000);
  assert.deepEqual(Array.from(first.getChannelData(0)), [-1, 0, 32767 / 32768]);
  await send({pcm});
  const starts = calls.filter(call => call[0] === 'start').map(call => call[1]);
  assert.equal(starts.length, 2);
  assert.equal(starts[1], starts[0] + first.duration);
  sources[0].onended();
  assert.equal(ended, 0);
  await send({voice_end: true});
  assert.equal(ended, 0);
  sources[1].onended();
  sources[1].onended?.();
  assert.equal(ended, 1);
  assert.equal(clip.feed, null);
});

test('PCM cancellation stops queued sources and ignores late frames', async () => {
  const {playback, clip, send, sources, calls} = stream();
  playback.prime();
  const player = playback.streamPlayer(clip);
  player.onended = player.onerror = () => assert.fail('Cancelled stream emitted an event');
  await player.play();
  await send({pcm});
  player.pause();
  assert.deepEqual(calls.slice(-5), ['close feed', 'stop', 'disconnect', 'stop', 'disconnect']);
  assert.ok(sources.every(source => source.onended === null));
  await send({pcm});
  assert.equal(sources.length, 2);
  assert.equal(clip.frames.length, 2);
});

test('PCM streaming requires a primed context for the selected output', async () => {
  const {playback, clip, speaker, calls} = stream();
  assert.ok(!playback.canStream());
  speaker.value = 'robot-speaker';
  playback.prime();
  assert.ok(playback.canStream());
  const player = playback.streamPlayer(clip);
  await player.setSinkId(speaker.value);
  speaker.value = 'other-speaker';
  assert.ok(!playback.canStream());
  await assert.rejects(player.play(), /selected speaker/i);
  assert.deepEqual(calls, ['resume', ['sink', 'robot-speaker']]);
  const unroutable = setup({canRoute: false});
  unroutable.speaker.value = speaker.value;
  unroutable.playback.prime();
  assert.ok(!unroutable.playback.canStream());
});

test('malformed PCM after playback starts reports an error and does not complete', async () => {
  const {playback, clip, send, sources} = stream();
  playback.prime();
  const player = playback.streamPlayer(clip);
  let errors = 0;
  player.onerror = () => errors++;
  player.onended = () => assert.fail('Invalid stream completed');
  await player.play();
  sources[0].onended();
  await send({pcm: 'AA=='});
  assert.equal(errors, 1);
  assert.equal(sources.length, 1);
  assert.equal(clip.frames.length, 1);
});
