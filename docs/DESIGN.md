# Auto-agent: design notes (early planning document, lightly edited for publication)

An always-on watcher that notices when you (or someone you're talking with) say or type
something that implies an action — "I'll do X", "I want to look into Y", "I wonder…", a
claim worth checking — and has a small model decide what you meant and what an agent
*would* do about it. **Phase 1 takes no actions. It only writes an activity log**, so we
learn which tools are worth building before building them.

Written 2026-12-03. Treat the phase plan as history; the code is the source of truth.

---

## 1. Why

The idea came from group conversations where a statement, not only a keyword, implied
work: "I'll look into X", "I wonder whether Y", a claim worth checking.

What this means for the design:

1. **Research and fact-checking come first; to-dos second.**
2. **Other people's statements count too.**
3. **Keyword triggers are not enough.** Only about half of keyword matches ("I'll",
   "look into", "wonder", "gonna", "need to") are real, and many real requests
   match no keyword at all. The model reads every message window. That is affordable (§5).

---

## 2. What's possible on each platform (hard limits, verified)

| Capture | Mac | Windows | Android | iPhone |
|---|---|---|---|---|
| **Your iMessages** | ✅ read `~/Library/Messages/chat.db` (Full Disk Access). Already proven: that's how this plan read the chat | ❌ | ❌ | ❌ no API |
| **SMS / RCS / WhatsApp / Slack notifications** | via the Slack API | via the Slack API | ✅ NotificationListenerService | ❌ |
| **Slack** | ✅ internal Slack app, user token, Socket Mode. Real time; the 2025 rate limits don't apply to this route | ✅ same | ✅ same (server-side) | ✅ same |
| **Gmail (incl. your sent mail)** | ✅ `users.watch` + Pub/Sub, renewed weekly | ✅ | ✅ | ✅ (all server-side) |
| **What you type, anywhere** | ✅ Accessibility API: read the focused text field when typing pauses (catches paste and autocorrect, unlike a raw keylogger). Must ship as a direct download, not the App Store | ✅ UI Automation, same idea. A raw keyboard hook would get flagged by antivirus | ✅ AccessibilityService, **sideload only** (Play bans this use; Android 17 Advanced Protection blocks it) | ⚠️ only through your own custom keyboard. App Review will almost certainly reject a keyboard that sends text to an LLM. **Treat as not possible** |
| **Always-on mic** | ✅ menu-bar app + on-device Apple SpeechAnalyzer (free) | ✅ whisper.cpp / Parakeet locally | ✅ foreground service with a persistent notification; **must be started by a tap**, can't auto-start at boot | ⚠️ must be started from inside the app; dies after phone calls or Siri and needs a tap to resume |
| **Truly always-on, phone-independent** | — | — | — | **Omi pendant** (open source, MIT). Real-time transcript webhook with an `is_user` flag. Works with iPhone and Android |

What we can't rely on:

- **Limitless is gone** (Meta bought it Dec 2025 and stopped sales).
- **Bee is Amazon's**, with no API.
- **screenpipe is no longer open source** (free for personal use only), and you have to
  poll it rather than receive pushed events.
- **Nothing from Anthropic watches all channels ambiently.**
  - Claude Tag in Slack has an ambient mode, but it's Slack-only.
  - Claude Code scheduled tasks can be **triggered by an HTTP POST**, which is useful
    for Phase 2 hand-off.
  - The Claude iMessage connector runs only when called, and it *can send* messages.

**Bottom line:**

- **iMessage is the main channel, and the always-on Mac is the hub.**
  - iCloud syncs every iMessage sent or received on the iPhone into the Mac's `chat.db`,
    so one awake Mac sees all of it.
  - If the Mac sleeps, messages backfill when it wakes; nothing is lost, only delayed.
  - Requirement: the Mac must stay awake (`pmset`/Amphetamine "never sleep on power",
    or an always-on Mac mini later).
- Slack and Gmail run server-side.
- **iPhone listening is possible.** "Omi can do it" works because the **pendant** has its
  own mic and streams over Bluetooth. iOS allows Bluetooth in the background more readily
  than the phone's own mic. Two routes:
  - **Our own iOS app on the phone mic:** continuous background recording like a
    voice-memo app. Tap Start once a day, a Live Activity shows while listening, and it
    may need one tap to resume after a phone call.
  - **Omi pendant:** its hardware and firmware are open source, so our app can take its
    audio directly or use Omi's transcript webhook. Truly hands-free.
- Android can do almost everything natively if we sideload.

---

## 3. Architecture

```
 CAPTURE (adapters, one per source)          BRAIN (one service)                 OUTPUT
 ─────────────────────────────────           ─────────────────────────           ──────────────
 Mac daemon: iMessage chat.db watcher ─┐
 Mac daemon: focused-field text (AX)  ─┤     1. normalize → Event
 Mac daemon: mic → SpeechAnalyzer     ─┤     2. window per thread (last ~10 msgs
 Slack Socket Mode (user token)       ─┼──►     or ~60 s of transcript)              activity_log
 Gmail push (incl. SENT)              ─┤     3. Haiku 5.5 classifier ──────────►    (Postgres/SQLite)
 Omi webhook (phone / pendant)        ─┤        structured output                      │
 Android app (notifs, AX, mic) later  ─┤     4. dedupe (same intent said twice)        ▼
 Telegram GC bot (cross-platform) opt ─┘     5. write "would have done X"            review UI:
                                                                                     👍/👎 + correct label
                                                                                     → becomes the eval set
```

**Normalized event:**
`{source, thread_id, speaker (me | name | unknown), text, ts, app, is_typed_draft}`

**Classifier output** (structured JSON):

```json
{
  "is_actionable": true,
  "intent_type": "research_question | fact_check | commitment_todo | reminder | request_to_other | curiosity | decision | none",
  "owner": "me | other:<name> | group",
  "quote": "no given some regulation stuff",
  "interpreted_intent": "Find which regulations stop a closing factory from sharing operational data with a data broker",
  "ai_can_help": "fully | partially | no",
  "would_do": {
    "action": "web_research | add_todo | draft_message | calendar_hold | code_task | summarize | none",
    "tools_needed": ["web_search"],
    "agent_prompt": "…the exact prompt we'd hand a research agent…",
    "urgency": "now | today | someday"
  },
  "confidence": 0.0
}
```

The `tools_needed` and `action` fields answer the question "which tools should we build?"
After two weeks, a histogram over them is the roadmap.

**Model:** `claude-haiku-5-5`

- Effort `low`.
- Structured outputs (`output_config.format`). Prefill isn't supported.
- Cache the system prompt and few-shot examples as the prefix.
- Swap in Sonnet only if measured precision says we need it.

**Where it runs:**

- Phase 1a can be fully local: Python + SQLite on the Mac.
- Once the phone, Omi or a second person is involved, use one small cloud ingest:
  - an HTTPS endpoint (Vercel Function or Supabase edge function)
  - a Postgres table
  - every capture client POSTs events to it
- Raw audio never leaves the device. Only transcript text goes up.

---

## 4. Build phases

### Phase 0: replay harness on real history (1–2 days) ← start here

No live capture yet. Run the classifier over data we already have:

1. **Export the sources:**
   - a long iMessage export
   - a month of sent Gmail
   - a Slack export
2. **Hand-label ~150 windows:** the 266 keyword hits, plus a random sample of non-hits
   so we measure what keywords miss. The known misses go in as test cases: today's
   "Ill try to look up" (Amazon discretionary spend) and "regulation stuff".
3. **Measure the classifier:**
   - precision and recall per `intent_type`
   - false-positive rate per day (how annoying it would be)
   - the `tools_needed` histogram
4. **Tune the prompt** against that labelled set before building any capture code.

Deliverable: `replay.py`, `labels.jsonl`, and a one-page report saying "if this had been
live for 60 days, here's what it would have done."

### Phase 1a: Mac daemon, live log (≈1 week)

- **iMessage:** watch `chat.db-wal` with FSEvents, then read rows with `ROWID > last_seen`.
  Decode `attributedBody` (newer macOS often stores the text only there). Skip tapback
  rows.
- **Slack:** internal app with a user token over Socket Mode. Your own outgoing messages
  are included, which catches your commitments.
- **Gmail:** `users.watch` + Pub/Sub, then `history.list`. Include `SENT`.
- **Typed text:**
  - Accessibility API: when typing pauses ~2 s, or focus leaves a field, read the field's
    value.
  - Excluded apps: password managers, banking, Terminal secrets.
  - Secure fields are blocked by the OS anyway.
- **Mic:**
  - Menu-bar toggle (**always / push-to-talk / off**), on-device SpeechAnalyzer.
  - Label mic audio as "me" and system audio (calls) as "others".
- **Shell:** Tauri 2 menu-bar app with a Swift helper for Accessibility and speech. Or,
  fastest to prototype, a Python daemon plus a small Swift CLI for Accessibility and
  speech.
- **Review UI:** a local web page listing log entries with 👍/👎 and a corrected
  `would_do`.

### Phase 1b: phone (≈1 week, in parallel)

**Scope now: iPhone only.** Android capture is deferred: it's separate native code
(foreground service, notification listener, accessibility), and building it alongside the
iPhone app saves nothing beyond the shared UI.

**App stack:**

- **Expo (React Native, TypeScript)** for every screen: listening toggle, activity log,
  👍/👎 review. Shared later with Android, and with web (`react-native-web`) for viewing
  the log on Mac and Windows.
- **One custom Expo native module in Swift** for capture: AVAudioSession background
  recording, SpeechAnalyzer, voice-activity detection, the Live Activity, and uploading
  transcript text.
- **Key constraint:** iOS suspends the JavaScript side in the background, so the native
  module must transcribe and upload **on its own**. JS is only the UI, and it reads
  state when the app is open.
- An Android version later is a Kotlin module behind the same JS interface.

**Calls:**

- iOS has **no auto-record-all-calls setting**, and it gives third-party apps no call
  audio.
- Our app's recording is interrupted by calls; it auto-resumes after the call where iOS
  allows, otherwise it sends a "tap to resume" notification.
- When Jack taps the Phone app's built-in **Record** (everyone hears an announcement,
  which also covers consent), the recording and transcript are saved to Notes →
  "Call Recordings". That syncs over iCloud to the Mac, and the Mac hub ingests it.
- **To verify in Phase 1:** whether the call transcript text can be read on the Mac
  (AppleScript Notes access or `NoteStore.sqlite`). If not, call transcripts get added
  by hand.

- **iPhone, listening:** the Expo app's Swift capture module.
  - Background audio session, started with one tap a day.
  - Live Activity indicator.
  - On-device SpeechAnalyzer; sends transcript text (never audio) to the ingest.
  - Auto-resume after interruptions where iOS allows it; otherwise a notification asking
    for a tap.
  - Optional upgrade: an Omi pendant feeding the same app over Bluetooth for hands-free
    capture.
- **Android, listening:** a foreground-service mic in the Android app below, or the
  Omi pendant.
- **Android, typing + notifications:** small Kotlin app with
  - NotificationListenerService (SMS/RCS/WhatsApp)
  - AccessibilityService (typed text)
  - a foreground-service mic (optional if using Omi)

  Install over ADB or with a free limited-distribution account (up to 50 devices).
  Not on Play.
- **iPhone typing:** skip. Messages typed on the phone still reach the log through
  chat.db on the Mac (iMessage) and the Slack and Gmail feeds.

### Phase 2: act (after ~2 weeks of logs)

Turn on only the top 2–3 `would_do` actions from the histogram, likely:

1. **Research / fact-check:** Messages API with web search. Post a 3-line answer with
   sources back to the thread (Telegram / Slack) or as a notification.
2. **To-do capture:** to Linear, Notion or Apple Reminders.
3. **Draft follow-up:** draft only, never sent automatically.

Rules for Phase 2:

- Heavier jobs go to a Claude Code scheduled task triggered by POST.
- Every action is approve-by-default at first. Switch to auto per action type only once
  that type's precision in the log is above ~90%.

---

## 5. Cost

Assume 8 h of speech plus all messages each day:

- ~1,500 classifier calls/day × ~1.5k input / ~150 output tokens.
- That's about **$0.30/day ≈ $10/month** on Haiku 5.5 ($0.10 / $0.50 per M tokens),
  before prompt caching.

Other costs:

| Item | Cost |
|---|---|
| On-device speech-to-text (SpeechAnalyzer, whisper.cpp) | $0 |
| Cloud speech-to-text, if needed (Deepgram) | ~$0.29–0.46 per hour |
| Omi | free tier: 300 cloud minutes/month + unlimited on-phone transcription; Unlimited is ~$30/month |

No keyword pre-filter is needed for cost. Only add one if latency or battery demands it.

---

## 6. Privacy and legal: decide before turning the mic on

- **Many US states (Illinois, for example) require every party's consent to record a private conversation.**
  Always-on mic around other people needs their consent. The safest design:
  - transcribe on-device
  - never store audio
  - only send short windows to the classifier
  - show a visible "listening" indicator
- **Biometric data:** enrolling *other people's* voiceprints for speaker ID is
  biometric data under Illinois's BIPA. Enroll only your own voice. Label everyone else
  "other" unless the source already names them (chat sender, Omi's `is_user`).
- **Work machines and work Slack:** don't run the capture there without your employer's
  OK.
- **Treat the activity log as sensitive:** encrypted at rest, a "forget last 10 min"
  button, and an excluded-apps list.

*(Not legal advice. Worth a quick check before Phase 1 mic capture is on around others.)*

---

## 7. Build status (2026-12-03, branch `build/v1`)

### What exists
| Part | Where | State |
|---|---|---|
| Hub: iMessage/RCS watcher, ingest API, Haiku 5.5 classifier, store, review UI | `hub/` (`uv run autoagent serve`) | Running live on this Mac, verified end to end |
| iPhone app: background mic, on-device transcription, outbox, pairing, activity log, call-transcript import | `app/` (Expo SDK 58 + Swift module `app/modules/capture`) | Simulator end-to-end tests pass; installed on Jack's iPhone (needs the latest build, see below) |
| Mac mic capture | `mac-capture` → `aa-listen --mic` | Transcription verified on audio files |
| Mac typed-text capture | `mac-capture` → `aa-typed` | Builds, permission OK; not yet exercised against real apps |
| Evaluation tooling | `autoagent replay / gold / score / rescore` | Used for the numbers below |
| Checks | `scripts/check.sh` | 40 hub tests, 5 Swift tests, typecheck, shared-code sync |

### Measured on real data (last 7 days of all iMessage chats)
- 4,141 messages → 1,491 classifier windows, 0 errors. About 51 detections a day (33 a day at confidence ≥ 0.5).
- Cost: about $0.90 a week on the Haiku 5.5 API.
- Compared with Opus 5.5 labels on 395 sampled windows: precision 0.78, recall 0.77 (same-set comparison; recall is optimistic because of how the windows were sampled).
- Tools the log says an agent would need: web_search 134, reminders 92, imessage_send 80, calendar 64, web_fetch 43, gmail 34. That is the order to build Phase 2 tools in.

### Testing on the iPhone
1. Unlock the iPhone, keep it on the same Wi-Fi, and install the latest build:
   `xcrun devicectl device install app --device <device-id> app/ios/build/device/Build/Products/Release-iphoneos/autoagent.app`
2. Turn on Tailscale on the iPhone (it was offline).
3. On the Mac: `cd hub && uv run autoagent links`. AirDrop or Universal-Clipboard-copy the `autoagent://pair…` link to the phone, then in the app go to Setup → Paste pairing link → Pair.
4. Listen → Start listening, then lock the phone and talk ("I'll look into X…"). Check that the Activity tab fills in within a minute.
5. Things to verify by hand, because a simulator can't (no Neural Engine):
   - transcription quality;
   - that listening survives a locked screen for hours;
   - that it resumes after a phone call, or sends the "tap to resume" notification;
   - battery drain per hour.
6. Call transcripts: in Notes, open the call recording, copy the transcript, then Listen → Paste call transcript. Or share the recording's audio to autoagent.

### Known limits / next
- The hub runs only while this Mac is awake. `scripts/install-hub-launchd.sh` makes it a login service; Full Disk Access then has to be granted to the Python binary it prints.
- Classification uses the Claude CLI login until an `ANTHROPIC_API_KEY` is set (`ant auth login`). After that it switches to the API automatically.
- Mac helpers drop events if the hub is down (no outbox yet).
- Slack and Gmail adapters are not built yet; they need app or OAuth credentials. Other people's devices are not covered.
- The iPhone app can't see what you type in other apps, or call audio (iOS limits).

### Verified on an iPhone 17 Pro (iOS 26.6.1), 2026-12-03
Speech was played from the Mac speakers next to the phone; everything below happened with no taps after the one-time microphone permission.

| Scenario | Result |
|---|---|
| Foreground listening | ✅ Transcribed on-device, uploaded, classified (reminder, follow-up, fact-check and research detections) |
| App in background (another app in front) | ✅ Kept listening; uploads continued |
| Phone locked, screen off | ✅ Kept listening; 146/146 phrases uploaded, 0 audio dropped |
| Remote stop / start (`autoagent phone stop|start`) | ✅ Works with the phone unlocked; a wrong-token link is ignored |
| Status heartbeat to the hub | ✅ state, foreground/background, phrase and queue counts |
| Real background conversation (not test speech) | ✅ Transcribed; produced no false detections |
| Recognition quality | Good at normal volume; some garbling (e.g. "Harold" → "Parold") |
| After a phone call, hours-long runs, battery | ⏳ Not yet tested |
| XCUITest automation on the device | ❌ Xcode 26.3 can't install the test runner on iOS 26.6 (needs a newer Xcode) |

### Interruptions and context round (branch `context-gathering`)
| Scenario | Result |
|---|---|
| Real phone call while listening | ✅ Paused during the call, resumed on its own after hang-up (iOS sent "interruption ended") |
| Listening started while a call was already active | ⚠️ Stays interrupted until the call ends; a "tap to resume" notification is scheduled at 90 s; the hub flags phones silent > 5 min |
| Context brief (Haiku 5.5) | ✅ ~$0.016 and ~30 s; used iMessage history + Gmail + Drive read-only; correct project; says plainly when nothing was found |
| Self-closing tasks (real Haiku) | ✅ 8/8 scenarios, incl. "Can u look for ps5 or Xbox" → "Found ps5", completion stated in a different chat or by speech, and 3 traps that must stay open |
| Classifier after task changes | ✅ F1 0.780 vs 0.776 before (no regression) |

### Mac call capture (`aa-calls`)
| Scenario | Result |
|---|---|
| Call starts (another app takes the mic) | ✅ Detected after ~3-7 s; Siri/"Hey Siri", dictation and our own ScreenCaptureKit capture are ignored |
| Both sides captured separately | ✅ System audio → "others", microphone → "me", transcribed on-device |
| Speakerphone echo | ✅ "me" phrases that repeat the other side within 8 s are dropped (held 4 s to beat the transcriber race) |
| Call ends | ✅ Recording stops 15 s after the call app releases the mic |
| Hub down during a call | ✅ Durable outbox (`~/.autoagent/aa-calls-outbox.json`) retries |
| Request from the other side on a call | ✅ Logged as Jack's task with the right date (prompt now has weekday/NOW) |
| Same moment heard by phone and Mac | ✅ Logged once (cross-microphone dedupe), different requests still both logged |
| Classifier after these prompt changes | ✅ F1 0.795 (was 0.780) |
| Calls taken on the iPhone itself | ❌ Not reachable from the Mac; answer on the Mac (Continuity) or use the phone's Record button |
