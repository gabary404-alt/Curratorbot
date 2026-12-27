# Nshuti · Voice speed and hardware handoff · 27 December 2026

**Stationary demo. Hardware and native-speaker acceptance are outstanding.**
[Team site](https://currator-bot.vercel.app/) · [Two-page guide](docs/Nshuti-team-guide.pdf) ·
[Hardware test](docs/ACCEPTANCE.md#audio-rehearsal-at-the-event)

## English voice update

English now uses the prepared or conversational Gemini voice before basic device
speech, including in Auto. If online synthesis fails, System speaker can use an
installed English voice, preferring Natural, Neural, Premium or Enhanced variants.
A specific robot output still prevents device speech from bypassing that speaker.
Allow extra time for fresh English audio. The timing below predates this change.
Verify the release titled **Prefer conversational English for Nshuti** in GitHub
and Vercel. No new key, paid service or motor changes.

## Start here

- Check the five-hour meter, stop at 18% remaining and run `git status -sb` and
  `git rev-parse HEAD`. Work is on [fixes/presentation](https://github.com/gabary404-alt/Curratorbot/tree/fixes/presentation).
  Main is separate. The previous application revision
  [7fc9fe5](https://github.com/gabary404-alt/Curratorbot/commit/7fc9fe5782204d6b170900f9dac52a303b6089c5)
  passed [CI](https://github.com/gabary404-alt/Curratorbot/actions/runs/52128627618).
  Vercel reported Ready on the team domain. The following commit recorded the timing checks.
  Previous build was `db1e93e`.
  Use username `currator` with the private demo password. Never log or commit credentials.
  Development settings live in `%LOCALAPPDATA%\CurratorBot\.env`. Free-tier only.
- Local Windows launcher **Start Nshuti.cmd** disables motion and paid search.
  Keep motors disconnected. Choose the computer mic and robot USB or Bluetooth speaker.
  Test sound after opening the site. The optional USB serial bridge is separate from audio.

## Production timing on 27 December

Measured in muted Chrome against the protected site. Time starts on Send or the last
detected speech and ends at the first non-silent sample scheduled for playback. These
are individual checks, with a synthetic microphone and no physical speaker latency.

| Check | First words |
| --- | --- |
| Typed Witwa nde? as soon as the controls became ready | 0.55 s |
| Six warmed typed questions in Kinyarwanda and English | 0.03–0.12 s |
| Spoken Witwa nde? with Kinyarwanda selected | 2.61 s |
| Same recording with Auto | 3.64 s |
| Open-ended question about trees, free Gemini text and explicitly selected Pindo voice | 7.42 s |

Text for the last question arrived in 1.07 s. All ten clips were ready after 8.24 s in
one fresh tab. Open the site ten seconds early. The browser had no installed English
voice. Its device fallback was tested with a simulated voice. The password challenge
covered the page, status and audio. All ten WAVs and the static files matched Git.
Motion was disabled with mock transport. Bilingual streamed chat and the calendar
check passed. The original question about 2026 is unknown, so exact reproduction
remains unverified.

## Implementation and local checks

- Warm ten exact public WAVs on startup. Exact standalone introductions, greetings
  and short questions can skip chat generation. Reuse at most four small clips in the
  current chat. New chat clears visitor history and recent generated audio.
- Both typed and spoken turns play automatically. After 0.7 s of quiet the microphone
  ends a voiced turn. For a Kinyarwanda audience select Kinyarwanda. Auto still checks
  language. Use **System speaker** with the robot as Windows default for installed
  voices. Select the robot explicitly to prevent rerouting if disconnected.
- Long speech starts with a short segment. Kinyarwanda voice backup can send reply
  text to Pindo after 0.8 s or a Gemini failure. First valid audio wins. Stop cancels
  playback. A quota rejection lets the server skip Gemini voice for up to a minute.
  Pindo speaks text. It does not generate answers. The setting is optional.
- Automatic research retries cutoff answers through recent sources when enabled.
  Exact calendar questions use the Rwanda date. Missing evidence must stay explicit.
- In local Chrome, typed prepared lines began in 0.03 to 0.31 s. A synthetic
  Kinyarwanda question took 1.47 s from the last voiced frame to the first audible
  sample using free Pindo recognition. Open-ended Gemini text plus public Pindo
  voice took 8.76 and 8.01 s in two trials with Gemini speech disabled. The 2–3 s
  target is not universal. A simulated 20 s wait still played. Free Gemini speech
  returned HTTP 429 after five new clips. Avoid paid calls and quota retry loops.
- Enable transcript review in Sound settings to edit speech before sending. Public Pindo
  read-speech checks across 22 Afrivoice clips had 45 edits / 586 words, about 7.7%.
  On the last four, Pindo had 9/120 and Gemini 45/120. Small sample, not conversational
  accuracy. [Sample](https://huggingface.co/datasets/badrex/kinyarwanda-speech-sample) ·
  [Digital Umuganda, CC BY 4.0](https://huggingface.co/datasets/DigitalUmuganda/Afrivoice_Kinyarwanda).
- 190 pytest cases, 33 console, 7 device, 5 playback and 8 simulated motion checks passed.
  Includes 200 mocked browser replies and 104 turns per API session style. The model
  gets six recent messages. Screens at 320, 390, 768 and 1366 px passed in Chrome.
  Windows Python 3.12, Node 24. Dependency checks and Ruff on changed files passed.
  Wheel in `dist/session-5` matched 35 source files, including all ten WAVs.
  Starlette warns about its HTTPX test client.
- For a fresh build run the [verification commands](README.md#verify-before-rehearsal).
  On Windows use a fresh pytest temp directory with loopback available for asyncio.

## Remaining

Check free Gemini speech quota before testing a fresh Gemini voice. At the venue test ten turns
with a fluent speaker, crowd noise, actual hardware and event Wi-Fi. Verify speaker-only
routing, disconnect and reconnect. Do not enable motion. Controller firmware, serial Stop,
watchdog and E-stop require separate physical acceptance under the [contract](docs/HARDWARE_CONTRACT.md).
