# Nshuti · Session 3 release handoff · 26 December 2026

**Stationary team demo. Physical audio routing, natural speech and motion still need bench tests.**
Use [the team site](https://currator-bot.vercel.app) with the existing private demo password
and username `currator`. On Windows use **Start Nshuti.cmd** for the local build. See
[one-minute demo](README.md#a-one-minute-team-demo). Never share credentials in the repository.

[Printable guide with QR code](docs/Nshuti-team-guide.pdf) · [Production source](https://github.com/gabary404-alt/Curratorbot/commit/750745bb7fb5a3fd43736d6d370ae9b1eb35260d) · [Passing GitHub checks](https://github.com/gabary404-alt/Curratorbot/actions/runs/51936682831)

## Verified release

- Vercel built preview and production from `750745b` and assigned the team domain.
  All four public interface files matched GitHub. Signed-out requests to the homepage and
  status API returned HTTP 401 with a password prompt. Verify signed-in voice with the
  existing password privately before the event. A later Gemini live arithmetic request
  returned 503 after 26 seconds. When Gemini is unavailable, use Venue demo with the
  optional Pindo voice. General reasoning still needs Gemini.
- A local full Chrome turn with a synthetic microphone used live Gemini and Pindo.
  Automatic stop, transcript, answer, complete voice playback and New chat passed in
  12.8 seconds from microphone tap to playback completion. Pindo alone spoke the
  venue directions in a separate rehearsal. Four more labeled read-speech clips
  had 7 edits in 113 words. Combined with Session 2 that is 36/466, or 7.7%.
- Local outputs in `dist/session-3` include voice samples and a wheel matching 23 source
  files. Its SHA-256 starts with `d67bec1df1e8746c`. Audio and secrets stay out of Git.

## Resume without repeating the audit

- Check `git status -sb`, `git rev-parse HEAD` and the five-hour meter. Stop at 18% remaining.
  Release branch [fixes/presentation](https://github.com/gabary404-alt/Curratorbot/tree/fixes/presentation)
  includes Sessions 1–3 on top of `00edf45`. Main stays separate. Compare the latest app commit (`git log -1 -- src`)
  to production. The guide and handoff follow in a documentation-only commit.
  The owner approved deploying this tested revision to existing protected production.
- Software is bilingual. Auto routes English and Kinyarwanda, asks for review on uncertain
  speech and keeps the detected language for numbers. **Venue demo** has prepared fictional
  directions and a referral to reception. **New chat** exits and clears visitor history.
- Choose the computer microphone and robot USB speaker in **Sound settings**. A paired
  Bluetooth speaker also works. Test the Kinyarwanda greeting and check only the robot speaks.
  The Pindo voice backup is optional and shares reply text. Free-tier only. Stop at rate limits.
- Local development key lives outside the project in `%LOCALAPPDATA%\CurratorBot\.env`.
  Keep it private. Vercel uses separate production secrets. Previews may lack live speech.
  The launcher and hosted app disable motion. The audio link is separate from USB control.

## Evidence and limits

- Session 1 covered the 25 reported defects. Hero's 211 separate checks were unavailable.
  Session 2 measured Pindo on 14 [sample clips](https://huggingface.co/datasets/badrex/kinyarwanda-speech-sample)
  from [Digital Umuganda, CC BY 4.0](https://huggingface.co/datasets/DigitalUmuganda/Afrivoice_Kinyarwanda).
  29 edits in 353 words (8.2% word error on read speech). Slow news feeds can time out.
- Session 3 local live Gemini and Pindo tests passed with synthetic speech. Greeting recognition
  took 3.59 s and the spoken answer 2.66 s. Live Gemini gave the correct sample directions
  and English arithmetic. Pindo normalized an ordinal to “1” on playback. English speech
  came back as “3 + 5 = 8”. These checks cannot certify natural pronunciation.
- Windows Python 3.12, Node 24. Passed 171 pytest cases, 20 console checks, 7 device checks,
  8 simulated movement scenarios and pip check. Headless Chrome used simulated audio devices
  at 320, 390, 768 and 1366 px. USB tests cover a truncated Drive followed by Stop.
  Ruff has 41 style findings (line length/imports) and Starlette warns about HTTPX.
  Run `python -m pytest -q`, `node tests/console.cjs`, `node tests/devices.cjs`,
  `python -m currator.simulate`. Windows asyncio needs loopback and a fresh pytest temp folder.

## Before connecting real hardware

1. Ask fluent speakers to try accents, names, numbers, mixed speech, interruptions, noise and
   event Wi-Fi. Record latency and corrections in the [acceptance checklist](docs/ACCEPTANCE.md).
2. Confirm board and firmware. With motor power disconnected, install the serial extra,
   run **Check Robot USB.cmd**, then choose the controller's COM port. It only reads telemetry.
3. Verify the [USB protocol](docs/HARDWARE_CONTRACT.md), strict frame rejection, Stop,
   independent E-stop, watchdog, bumper and reconnection with the hardware team.
   No physical movement or paid calls are authorized by these checks.
