# Nshuti · Voice reliability and hardware handoff · 26 December 2026

**Stationary demo. Hardware and native-speaker acceptance are outstanding.**
[Team site](https://currator-bot.vercel.app/) · [Two-page guide](docs/Nshuti-team-guide.pdf) ·
[Hardware test](docs/ACCEPTANCE.md#audio-rehearsal-at-the-event)

## Start here

- Check the five-hour meter, stop at 18% remaining and run `git status -sb` and
  `git rev-parse HEAD`. Work is on [fixes/presentation](https://github.com/gabary404-alt/Curratorbot/tree/fixes/presentation).
  Check GitHub Actions and compare the Ready production SHA against the release commit.
  Main is separate. The owner authorized this tested revision on the existing protected site.
- Baseline `c56b5b4` included the Session 3 guide. Earlier production `750745b` passed
  signed-in Gemini speech and reasoning checks. Do not use that result to certify a new build.
  Use username `currator` with the private demo password. Never log or commit credentials.
  Development settings live in `%LOCALAPPDATA%\CurratorBot\.env`. Free-tier only.
- Local Windows launcher **Start Nshuti.cmd** disables motion and paid search.
  Keep motors disconnected. Choose the computer mic and robot USB or Bluetooth speaker.
  Test sound after opening the site. The optional USB serial bridge is separate from audio.

## Changes and evidence

- Reproduced missing audio, failed loads and no recovery after a playback stall. Text now
  appears before separate synthesis. A user gesture primes playback. A failed clip gets
  one recovery, Stop cancels stale audio and explicit speaker selection stays in force.
- The browser enables Pindo voice backup for Kinyarwanda by default, with a visible opt-out.
  It receives answer text, never generates the reasoning. Five exact synthetic lines
  (RW introduction and RW/EN venue directions and staff help) use the packaged WAVs.
  The site or local server must still be reachable. No visitor recordings belong in Git.
- Enable transcript review in Sound settings to edit speech before sending. Public Pindo
  read-speech checks across 22 Afrivoice clips had 45 edits / 586 words, about 7.7%.
  On the last four, Pindo had 9/120 and Gemini 45/120. Small sample, not conversational
  accuracy. [Sample](https://huggingface.co/datasets/badrex/kinyarwanda-speech-sample) ·
  [Digital Umuganda, CC BY 4.0](https://huggingface.co/datasets/DigitalUmuganda/Afrivoice_Kinyarwanda).
- Gemini TTS returned HTTP 429 during this session. Free calls stopped for that provider.
  With Gemini disabled, Chrome completed a synthetic microphone turn in 8.9 s, typed
  Kinyarwanda through live Pindo and English venue speech via a prepared clip.
  Four simulated viewport widths (320, 390, 768 and 1366 px) and a transcript edit passed.
- 180 pytest cases, 28 console, 7 device, 5 playback and 8 simulated motion checks passed.
  Includes 200 consecutive mocked browser replies and 104 turns per API session style.
  The model gets six recent messages. The UI log lasts until New chat.
  Windows Python 3.12, Node 24, pip check passed. Wheel in `dist/session-4` matched 30 files,
  SHA-256 prefix `5a4652b6dfe54b82`. Starlette warns about HTTPX. Older style findings remain.
- For a fresh build run the [verification commands](README.md#verify-before-rehearsal).
  On Windows use a fresh pytest temp directory with loopback available for asyncio.

## Remaining

Check free quota before testing an unscripted Gemini reply. At the venue test ten turns
with a fluent speaker, crowd noise, actual hardware and event Wi-Fi. Verify speaker-only
routing, disconnect and reconnect. Do not enable motion. Controller firmware, serial Stop,
watchdog and E-stop require separate physical acceptance under the [contract](docs/HARDWARE_CONTRACT.md).
