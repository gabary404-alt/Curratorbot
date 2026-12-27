# Currator Bot

Kinyarwanda-first voice assistant for the Currator wheeled robot demo. The software runs on a laptop before the robot arrives.

[Open the protected Nshuti site](https://currator-bot.vercel.app/) ·
[Print the team guide and hardware checklist](docs/Nshuti-team-guide.pdf)

## Stationary presentation on Windows

After the Python environment is installed, double-click **Start Nshuti.cmd**. Leave the
window open and visit <http://127.0.0.1:8000> in Chrome or Edge. Press Ctrl+C to stop.
The launcher disables motors, serial and paid search grounding. It uses live mode when a
Gemini key is configured and rehearsal otherwise. Hosted deployments use separate settings.

The development key can go in `%LOCALAPPDATA%\CurratorBot\.env` as
`GEMINI_API_KEY=your_key`. Keep this file outside OneDrive and Git. The key is plain
text. Never share the file. An environment or project key takes precedence. Restart after
changing it. A successful health check alone does not prove the upstream service works.

1. Connect a USB audio speaker to the computer and mount the speaker inside the robot.
   A paired Bluetooth speaker also works. The serial motor cable does not carry browser audio.
2. Open **Sound settings** and choose **Show device names**. Allow microphone access.
   The app releases this permission-check stream without recording it.
3. Choose the computer microphone as input and the robot speaker as output. Use **Test
   speaker in Kinyarwanda**. Check that only the robot speaks. On browsers that cannot
   choose an output, set the speaker in the operating system before opening the console.
4. Choose Kinyarwanda and ask “Muraho neza! Witwa nde?” Wait for the reply to finish.
   Use **New chat** between visitors. Device choices and the backup setting apply to this tab.

### A one-minute team demo

1. In Auto, say **Muraho neza! Witwa nde?** Listen for Nshuti’s name. To test live
   reasoning, ask **Abana bane bagabanye imyembe cumi n'ibiri ku buryo bungana.
   Buri wese abona ingahe?** Each child should get three mangoes.
2. Choose **New chat → Venue demo**. Ask **Imurikagurisha ribera he?** Look for the
   three directions. Then ask **Ni nde wamfasha?** Nshuti points to the reception desk.
   This is a fictional venue with prepared answers. No real staff are contacted.
3. Switch to English. Ask **Where is the exhibition?** and **Who can help me?**
   Choose **New chat** to exit. Ordinary conversations have no access to this venue.
4. In **Sound settings** turn on **Review each transcript before sending** if the room
   is noisy. Correct names and numbers, then press Send. Typed questions also get speech.
   Use **Play reply** when the browser requires another gesture to permit sound.

### What to install inside the robot

For a stationary demo, keep the processor and microphone in the laptop. Put one speaker
system in the robot. Neither a controller nor a second computer is required for speech.

| Setup | Parts and space | Connection |
| --- | --- | --- |
| Recommended wired | One [Creative Pebble V3 set](https://us.creative.com/p/speakers/creative-pebble-v3). Two speakers, each 123 × 120 × 118 mm (height × width × depth). | Connect the 1.2 m USB-C audio and power lead to the laptop. The two speakers have a 1.35 m link. Choose USB input. Use a data-capable adapter for USB-A. |
| Compact wireless | One [JBL Go 4](https://support.jbl.com/on/demandware.static/-/Sites-masterCatalog_Harman/default/dw16166dbc/pdfs/JBL%20Go%204_%20Specsheet_EN.pdf), 94.3 × 75.7 × 42.2 mm (width × height × depth). | Charge before use. Use its Bluetooth button, then [pair in Windows](https://support.microsoft.com/en-us/windows/hardware/bluetooth/pair-a-bluetooth-device-in-windows). Sound travels over Bluetooth. |

Fit the real unit before printing. Include a removable cradle, straps, an unobstructed
grille and room for plugs, buttons and cable bends. Keep the volume control reachable.
In Windows **Settings → System → Sound**, select the laptop microphone and speaker in
the robot. Repeat both selections in Chrome or Edge. Verify sound from the back row.
After unplugging or re-pairing, select the output again and repeat the speaker test.
If an explicit speaker is lost, playback stops. Using the system default instead follows
Windows routing, which can change when devices disconnect. Check the physical output.

For the separate USB controller test, install the serial extra and follow the
[bench check](docs/HARDWARE_CONTRACT.md#first-usb-bench-check) with motor power disconnected.

**Fast speech for the presentation.** Open the site before the first visitor. In Sound
settings, test the robot speaker. Select Kinyarwanda for a Kinyarwanda discussion to
skip automatic language detection. Use Auto when switching between languages.
Typed and spoken questions both play the answer automatically when the browser permits.
A pause of about 0.7 seconds ends a spoken turn after enough voiced audio.

The browser can answer exact standalone greetings and introductions locally after
connecting. It warms ten fixed synthetic WAVs when data saving is off. These include
greetings, introductions, directions and staff help in both languages, plus Kinyarwanda
thanks and capabilities. The clips were generated with Gemini using public sentences.
No visitor recordings are bundled. Update the WAVs and tests if those sentences change.
The browser reuses up to four small, already-played audio clips for identical answers
in the current conversation. New chat and changing the backup setting clear this cache.

**Automatic voice backup.** English uses Nshuti’s conversational voice first. With
System speaker selected, an installed English voice can take over if synthesis fails.
Natural, neural, premium and enhanced local voices have priority over basic voices.
To play a device voice through the robot, make the robot your default
Windows output first. With a specific speaker selected, Nshuti skips device voices
that cannot target that speaker. An explicit selection prevents silent rerouting.

For online Kinyarwanda speech the browser enables **Automatic Pindo voice backup**
by default. Turn it off before use if Pindo must not receive reply text. When Gemini
voice fails or takes over 0.8 seconds, Pindo can also receive the reply. The first
valid audio plays. Pindo can sound different. After a Gemini voice quota rejection,
eligible requests can skip Gemini for up to a minute on that server. Recognition uses
separate settings. The public service has rate limits. Pindo can read an answer or an
outage notice. It cannot replace Gemini for open-ended reasoning.

**Streaming replies.** On a browser with an active Web Audio output, the server sends
the text immediately and starts speech on the same connection. The player queues
24 kHz mono audio while the rest is arriving. New chat, Stop or changing the speaker
cancels playback. The same Gemini speaker uses a warmer, conversational Kinyarwanda
delivery, with instructions to preserve tones, vowel length, consonant clusters and
names. Prepared recordings and the Pindo voice keep their existing sound. Without
Web Audio routing, the browser still requests a complete WAV for the chosen speaker.

The 2–3 second target is time to the first words, measured from Send or the last
voiced microphone sample. It is not a deadline. Dynamic replies need time for the
model, voice provider and network. Wait for automatic playback or press Stop to cancel.
For long answers the browser plays the opening segment while preparing the next one.
If a browser blocks sound, use Play reply once to grant the necessary gesture.

API clients can request streamed speech from `/api/chat` with
`Accept: application/x-ndjson`, `stream_voice: true` and `include_audio: false`.
When the reply event contains `voice_part`, that exact prefix is followed by
base64 PCM events (`pcm`, signed little-endian 16-bit mono at 24 kHz) and a
`voice_end` marker, or one `audio_url` event for a complete WAV. A `voice_error`
leaves the text intact. If the prefix is absent, check prepared or cached audio,
then synthesize as needed. Queue the remaining text in order. The original
`include_audio: true` mode still works. Explicitly set `allow_pindo_voice: true` on
chat or synthesis to permit the Kinyarwanda backup. Prepared replies are labeled.
The synthesis endpoint supports an optional `Accept: audio/wav`. The provider name
appears in `X-Voice-Provider`. JSON remains the default, including error responses.
Only fixed public sentences have password-protected, privately cacheable clip URLs.
Do not enable movement based on the audio check. See [hardware acceptance](docs/HARDWARE_CONTRACT.md).

| Mode | Replies | Kinyarwanda speech | English speech |
| --- | --- | --- | --- |
| `mock` | Prepared, offline | Disabled | Disabled |
| `rehearsal` | Prepared, labeled | Pindo microphone transcription, shared voice with Gemini key | Optional local Vosk transcription, shared voice with Gemini key |
| `live` | Gemini | Gemini and Pindo transcription, shared Currator voice | Gemini or local Vosk transcription, shared Currator voice |

## Run the voice rehearsal

Install Python 3.11+ and run these commands from the repository directory.

```bash
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install -e .
cp .env.example .env
# Windows PowerShell: Copy-Item .env.example .env
```

Set `CURRATOR_MODE=rehearsal` in `.env`, then start the server.

```bash
python -m uvicorn currator.main:app --host 127.0.0.1 --port 8000
```

Open [the console](http://127.0.0.1:8000/) in a browser. Choose Kinyarwanda, tap the
microphone, say **“Witwa nde?”**, and pause. A pause of about a second ends the turn
on supported browsers. You can also tap again to send. The page shows the transcript
and plays the prepared reply using Currator’s voice when a Gemini key is configured. Try **“Muraho”**, **“Ukora iki?”**, or
**“Urakoze”** next. For English, select English and type **“What's your name?”**.
Check the speaker volume.

Pindo's public endpoints require internet access and are rate-limited by IP. Rehearsal conversations and Pindo transcription work without a key. The robot's movement controls are separate from this screen.

## Optional offline English recognition

1. Install [FFmpeg](https://ffmpeg.org/download.html) and make it available on `PATH`.
2. Run `python -m pip install -e '.[english]'`.
3. Download and extract the [small US English Vosk model](https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip). Keep it outside the repo.
4. Set `VOSK_MODEL_PATH` to the extracted model directory in `.env` and restart. This takes precedence over Gemini for English transcription.

## Live AI setup

Create a free-tier [Google AI Studio API key](https://aistudio.google.com/apikey), keep billing disabled, and put it in the local `.env` as `GEMINI_API_KEY`. Set `CURRATOR_MODE=live` and restart. Keep `.env` private.

The default `gemini-3.5-flash-lite` supports [audio input](https://aistudio.google.com/docs/models/gemini-3.5-flash-lite) and has [free text and audio usage within quota](https://aistudio.google.com/docs/pricing#gemini-3.5-flash-lite). Google Search grounding is disabled for the demo configuration. For current questions, Currator reports when it cannot verify live information. Wikipedia and Wikidata can provide sources for general questions. Free public providers may retain or process requests under their own terms. Use rehearsed questions and avoid personal information in public demos.

Recent news questions try GDELT and Google News RSS in parallel. Rwanda and Kigali
headlines can also use the KT Press feed. Nshuti uses the first provider that returns
matching results and supplies a Google link for a manual check if it cannot verify the
answer. Headline feeds cover reporting and do not provide general live data such as
exact weather or market prices.

### Vercel browser demo

Add `GEMINI_API_KEY` and `CURRATOR_DEMO_PASSWORD` (a separate password of at least 16 characters)
as sensitive Production variables in Vercel, then redeploy. Sign in with username `currator`
and the demo password. Hosted rehearsal with a Gemini key or Pindo token also requires this
password. If it is missing or too short, the server rejects requests before using a provider.
For public rehearsal, remove both credentials. Keep hardware on the local server.

## Conversation and recording limits

- Local API calls without a session ID are independent. A client that wants server memory
  should supply a unique random `session_id` for each conversation. Use one server process
  for this in-memory feature. The browser and hosted clients send their own recent history.
  The model uses up to six recent messages (three exchanges). Earlier messages stay visible
  until New chat. A long display log does not give the model unlimited memory.
- The console records up to 30 seconds. Local English allows 31 seconds for codec timing
  and rejects longer input. Edit transcripts over 1,500 characters before sending.
- The console can discard silence when audio monitoring is available. With monitoring
  unavailable, tap again to send. Audio leaves the computer in online recognition modes.
- A streamed chat ends with a reply or error event. Handle the final event even on HTTP 200.
  For segmented speech, play the first clip then synthesize the remaining text in order.
- Auto replies use Kinyarwanda or English. An unsupported detected language prompts a
  language choice. Set `venue_demo: true` per chat request for the fictional venue only.
  It returns a labeled simulated reply and optional `directions`, without saving chat
  history or looking up directions online. Voice generation still uses a speech provider.

## Verify before rehearsal

```bash
python -m pip install -e '.[dev]'
python -m pytest -q
node tests/console.cjs
node tests/devices.cjs
node tests/playback.cjs
python -m currator.simulate
python -m currator.smoke
```

The smoke check times speech generation, transcription, and replies using the configured providers. Use `--audio your-question.wav --expect "witwa nde"` for a human recording, or `--language en --audio english-question.wav` for English. Add `--output intro.wav` to save a Kinyarwanda spoken clip for the backup rehearsal. Label the clip prerecorded during the demo.

Set `CURRATOR_MODE=mock` for the offline text backup. See [demo acceptance](docs/ACCEPTANCE.md), [the proposed hardware contract](docs/HARDWARE_CONTRACT.md), and [the delivery plan](docs/PLAN_15_DAYS.md).

## Hardware integration

The simulator exercises the same command rules with mock sensors and transport. On the local
server, install `.[serial]`, configure the USB port, and set an operator token. With motion
disabled, run `python -m currator.operator status` to check live sensor readings and
`python -m currator.operator stop` to check an acknowledgement. See the
[hardware contract](docs/HARDWARE_CONTRACT.md) for the firmware handoff and acceptance checks.

## How the complete robot fits together

The operator opens the console in a browser on the laptop or Raspberry Pi running Currator.
A connected robot display can show that same console. The screen offers a language selector,
microphone, transcript, replies, and source links. The local Python server handles the provider
requests. A public website and web hosting are unnecessary for this setup.

For a voice turn, the microphone sends a recording to the local server. Pindo transcribes
Kinyarwanda. English uses the configured local Vosk model or Gemini. Gemini prepares the
open-ended reply and the app can retrieve Wikimedia evidence for general factual questions.
The console shows the reply first and automatically starts voice. Fixed demo audio can play without speech providers. The live providers need internet access.

On the proposed hardware setup, one USB data cable connects the computer to the ESP32.
The operator's movement controls use a separate channel from conversation. The ESP32 runs the
motor and sensor firmware. Currator's USB bench check verifies incoming sensor messages.
The local app reads streaming telemetry and checks firmware acknowledgements. The hardware
team must implement the agreed wire format and pass physical motion verification before the demo.

Check source access on the presentation network without a Gemini key or a running server.

```bash
python -m currator.smoke --source-query "Kigali" --language en --expect Rwanda
```
