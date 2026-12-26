const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {test} = require('node:test');
const vm = require('node:vm');

const source = readFileSync('src/currator/static/devices.js', 'utf8');

function setup({canRoute = true} = {}) {
  const elements = new Map();
  const el = id => {
    if (!elements.has(id)) {
      elements.set(id, {
        value: '',
        replaceChildren(...options) { this.options = options; },
        get selectedOptions() { return this.options?.filter(option => option.value === this.value); },
        showModal() { this.open = true; },
        close() { this.open = false; },
      });
    }
    return elements.get(id);
  };
  const deviceList = [
    {kind: 'audioinput', deviceId: 'computer-mic', label: 'Computer microphone'},
    {kind: 'audioinput', deviceId: 'other-mic', label: 'Other microphone'},
    {kind: 'audiooutput', deviceId: 'robot-speaker', label: 'Robot speaker'},
    {kind: 'audiooutput', deviceId: 'other-speaker', label: 'Other speaker'},
  ];
  const sinkCalls = [];
  const accessRequests = [];
  let stoppedTracks = 0;
  let stoppedPlayback = 0;
  let refresh;
  const media = {
    async enumerateDevices() { return deviceList; },
    async selectAudioOutput() { return {deviceId: 'robot-speaker'}; },
    async getUserMedia(options) {
      accessRequests.push(options);
      const track = () => ({stop() { stoppedTracks++; }});
      return {getTracks: () => [track(), track()]};
    },
    addEventListener(name, callback) {
      assert.equal(name, 'devicechange');
      refresh = callback;
    },
  };
  class Player {}
  if (canRoute) Player.prototype.setSinkId = async function (id) { sinkCalls.push([this, id]); };
  class Option {
    constructor(textContent, value) {
      this.textContent = textContent;
      this.value = value;
    }
  }
  const window = {HTMLMediaElement: Player};
  vm.runInNewContext(source, {window, document: {getElementById: el}, navigator: {mediaDevices: media}, Option});
  const routing = window.NshutiDevices;
  routing.connect(() => { stoppedPlayback++; }, () => {});
  const select = (name, value) => {
    el(name).value = value;
    el(name).onchange();
  };
  return {
    routing, el, media, refresh, select, deviceList, Player, sinkCalls, accessRequests,
    get stoppedTracks() { return stoppedTracks; },
    get stoppedPlayback() { return stoppedPlayback; },
  };
}

test('system microphone and speaker are used by default', async () => {
  const {routing, el, Player, sinkCalls, refresh} = setup();
  await refresh();
  assert.equal('deviceId' in routing.captureOptions().audio, false);
  assert.equal(el('mic-input').value, '');
  assert.equal(el('speaker-output').value, '');
  await routing.route(new Player());
  assert.deepEqual(sinkCalls, []);
});

test('explicit microphone uses an exact constraint and each player gets its own sink', async () => {
  const {routing, select, Player, sinkCalls, refresh} = setup();
  await refresh();
  select('mic-input', 'computer-mic');
  select('speaker-output', 'robot-speaker');
  assert.equal(routing.captureOptions().audio.deviceId.exact, 'computer-mic');
  const players = [new Player(), new Player()];
  for (const player of players) await routing.route(player);
  assert.deepEqual(sinkCalls, players.map(player => [player, 'robot-speaker']));
});

test('disconnect retains explicit selections and blocks speaker fallback', async () => {
  const state = setup();
  const {routing, el, select, deviceList, Player, sinkCalls, refresh} = state;
  await refresh();
  select('mic-input', 'computer-mic');
  select('speaker-output', 'robot-speaker');
  const stopCount = state.stoppedPlayback;
  deviceList.splice(0, deviceList.length);
  await refresh();
  await assert.rejects(routing.route(new Player()), /disconnected/i);
  assert.deepEqual(sinkCalls, []);
  assert.equal(routing.captureOptions().audio.deviceId.exact, 'computer-mic');
  assert.equal(el('sound-test').disabled, true);
  assert.equal(el('speaker-output').selectedOptions[0].disabled, true);
  assert.equal(state.stoppedPlayback, stopCount + 1);
  assert.match(el('hint').textContent, /disconnected/i);
});

test('setSinkId refusal is surfaced and does not retry on the system speaker', async () => {
  const {routing, el, select, refresh} = setup();
  await refresh();
  select('speaker-output', 'robot-speaker');
  const attempts = [];
  await assert.rejects(routing.route({
    async setSinkId(id) {
      attempts.push(id);
      throw new Error('Synthetic refusal');
    },
  }), /cannot use the selected speaker/i);
  assert.deepEqual(attempts, ['robot-speaker']);
  assert.equal(el('speaker-output').value, 'robot-speaker');
});

test('permission probe stops every granted track and handles denial', async () => {
  const state = setup();
  const {el, media, accessRequests} = state;
  await el('sound-access').onclick();
  assert.equal(accessRequests.length, 1);
  assert.equal(accessRequests[0].audio, true);
  assert.equal(state.stoppedTracks, 2);
  assert.equal(el('mic-input').options[1].textContent, 'Computer microphone');
  media.getUserMedia = async () => { throw new Error('Synthetic denial'); };
  await el('sound-access').onclick();
  assert.equal(state.stoppedTracks, 2);
  assert.match(el('device-status').textContent, /permission was denied/i);
});

test('switching microphone and speaker leaves the other selection intact', async () => {
  const {routing, el, select, Player, sinkCalls, refresh} = setup();
  await refresh();
  select('mic-input', 'computer-mic');
  await el('sound-choose').onclick();
  assert.equal(routing.captureOptions().audio.deviceId.exact, 'computer-mic');
  select('mic-input', 'other-mic');
  assert.equal(el('speaker-output').value, 'robot-speaker');
  select('speaker-output', 'other-speaker');
  assert.equal(routing.captureOptions().audio.deviceId.exact, 'other-mic');
  const player = new Player();
  await routing.route(player);
  assert.deepEqual(sinkCalls, [[player, 'other-speaker']]);
});

test('browser without setSinkId keeps microphone selection and explains OS routing', async () => {
  const {routing, el, select, Player, refresh} = setup({canRoute: false});
  await refresh();
  el('sound-open').onclick();
  assert.equal(el('sound-panel').open, true);
  assert.equal(el('speaker-output').disabled, true);
  assert.equal(el('sound-choose').hidden, true);
  assert.equal(el('mic-input').disabled, false);
  assert.match(el('device-status').textContent, /computer’s sound settings/);
  select('mic-input', 'computer-mic');
  assert.equal(routing.captureOptions().audio.deviceId.exact, 'computer-mic');
  await routing.route(new Player());
});
