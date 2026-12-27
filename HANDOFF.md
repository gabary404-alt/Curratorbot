# Nshuti · Voice speed and hardware handoff · 27 December 2026

**Stationary demo. Hardware and native-speaker acceptance are outstanding.**
[Team site](https://currator-bot.vercel.app/) · [Two-page guide](docs/Nshuti-team-guide.pdf) ·
[Hardware test](docs/ACCEPTANCE.md#audio-rehearsal-at-the-event)

## Start here

- Latest usage stop is 20% remaining. Recheck the meter and `git status -sb`.
  Branch [fixes/presentation](https://github.com/gabary404-alt/Curratorbot/tree/fixes/presentation).
  Main is separate. Verify the GitHub Actions result and Ready production SHA for
  **Stream Nshuti’s replies and soften Kinyarwanda delivery**. Baseline was `c909e90`.
  The owner approved this tested revision on the existing protected site.
- Use username `currator` with the private demo password. Never log or commit credentials.
  Development settings live in `%LOCALAPPDATA%\CurratorBot\.env`. Free tier only.
- Local Windows launcher **Start Nshuti.cmd** disables motion and paid search.
  Keep motors disconnected. Choose the computer mic and robot USB or Bluetooth speaker.
  Test sound after opening the site. The optional USB serial bridge is separate from audio.

## Latest voice and latency work

- The browser requests `stream_voice` with NDJSON when Web Audio is ready. Text is
  committed immediately. The first spoken segment follows on the same connection.
  Web Audio schedules 24 kHz signed PCM in order. WAV, prepared clips, Pindo consent,
  speaker routing and automatic playback remain supported. Stop cancels scheduled sound.
- Same Gemini speaker and text normalization. Kinyarwanda delivery now asks for a
  warm conversational tone, clear consonant clusters, native tones and vowel lengths.
  English still prioritizes Gemini over basic device speech. No playback rate changes.
- **Local Chrome** with free Gemini and Pindo disabled, one open question about trees
  in Kinyarwanda. Text at 2.23 s, first sound at 2.89 s, 0.67 s apart, 40 buffers played.
  Timing is from Send to the first non-silent scheduled sample, before physical latency.
  With a simulated quota rejection, public Pindo played a fixed line in 4.32 s.
  Repeating the same line took 0.11 s without another synthesis request.
- A recognition cross-check heard “Gukunda” for “Nkunda” on one early synthetic
  sample. The pronunciation directions were made more explicit. Free Gemini TTS
  returned 429 on recheck, so further live Gemini speech calls stopped. Confirm
  first syllables and both languages with a fluent listener once quota is available.
- 205 Python tests, 37 console scenarios, 10 playback tests, 7 device checks and
  8 movement simulations passed. Recorded audio played progressively at 390, 768
  and 1366 px in Chrome. Ruff and dependency checks passed. HTTPX deprecation warning.
  Rebuild with the [verification commands](README.md#verify-before-rehearsal).

## Earlier observations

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
- Before streaming, deployed `7fc9fe5` started six warm typed clips in 0.03–0.12 s.
  A synthetic spoken introduction took 2.61 s with Kinyarwanda selected, 3.64 s
  in Auto. A new answer with explicit Pindo took 7.42 s. Provider timings vary.
- Enable transcript review in Sound settings to edit speech before sending. Public Pindo
  read-speech checks across 22 Afrivoice clips had 45 edits / 586 words, about 7.7%.
  On the last four, Pindo had 9/120 and Gemini 45/120. Small sample, not conversational
  accuracy. [Sample](https://huggingface.co/datasets/badrex/kinyarwanda-speech-sample) ·
  [Digital Umuganda, CC BY 4.0](https://huggingface.co/datasets/DigitalUmuganda/Afrivoice_Kinyarwanda).

## Remaining

Check free Gemini speech quota before testing a fresh Gemini voice. At the venue test ten turns
with a fluent speaker, crowd noise, actual hardware and event Wi-Fi. Verify speaker-only
routing, disconnect and reconnect. Do not enable motion. Controller firmware, serial Stop,
watchdog and E-stop require separate physical acceptance under the [contract](docs/HARDWARE_CONTRACT.md).
