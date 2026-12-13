# auto-agent

An always-on "intent watcher". It listens to what you say (iPhone and Mac microphones, Mac calls), reads what you type on your Mac and your iMessage history, transcribes speech on your devices, and has a small Claude model decide when something you or someone else said implies an action ("I'll look into X", "I wonder whether Y", a claim worth checking). It then logs what an agent *would* do about it. It takes no actions on its own: the point of the log is to learn which tools are worth building.

> Status: a working v1 of a personal, single-user project (macOS 26 and iOS 26, Apple silicon). Built in early December 2026. It is a research prototype, not a polished product, and it runs only on your own machines.

## Read this first: privacy and consent

This software records and transcribes speech and reads private messages. Use it only on your own devices, with the knowledge and consent of everyone it can hear.

- Many places (several US states among them) require every party's consent to record a conversation. You are responsible for following the law where you are.
- Speech is transcribed on-device (Apple's speech APIs). The iPhone sends transcript text, and short audio clips only to your own Mac, to tell voices apart; those clips are deleted afterwards. The Mac keeps its own microphone, and both sides of calls taken on it, for the same purpose and only until each conversation is over (plus a five-second clip of each voice nobody has named).
- Windows of transcript and message text are sent to Anthropic's API (through the Claude CLI login or an `ANTHROPIC_API_KEY`) to be classified. Anything you do not want sent to a cloud model should not be near this tool.
- Everything else stays on your machine under `~/.autoagent/` (a SQLite database, logs, keys). Nothing in this repository contains captured data, and the `.gitignore` excludes databases, audio and logs.
- The iMessage reader needs Full Disk Access on the Mac. The typed-text watcher needs Accessibility access.
- Enrolling other people's voices for speaker identification may count as biometric data under laws such as Illinois's BIPA. See [docs/DESIGN.md](docs/DESIGN.md), section 6.

## What is in the repo

| Folder | What it is |
|---|---|
| `hub/` | The Python hub (FastAPI, SQLite): ingest API, iMessage watcher, classifier, context agent, conversation segmenting, speaker handling, redaction, MCP tools, review UI. Run with `uv`. |
| `mac-capture/` | Swift Mac helpers: `aa-listen` (microphone), `aa-calls` (detects calls and captures both sides), `aa-typed` (typed text via Accessibility), `aa-diarize` (who spoke), plus the AutoAgent menu-bar app |
| `app/` | The iPhone app (Expo / React Native, TypeScript) with a custom Swift capture module in `app/modules/capture`, shared with the web dashboard |
| `scripts/` | Build and launchd install scripts, and `check.sh` (runs every fast check) |
| `docs/DESIGN.md` | The original design notes: what each platform allows, architecture, costs, privacy |

## Run it

Requirements: a Mac on macOS 26 with Xcode 26 (Swift 6.1 or newer), [uv](https://docs.astral.sh/uv/), Python 3.13, Node.js, and for the phone app an iPhone and an Apple developer account. Replace the placeholder `YOUR_TEAM_ID` in `app/app.json` and `app/e2e/device-driver/` with your own Apple team id, and change the `com.jdragon3001.autoagent` bundle id to one you own.

```bash
# 1. The hub
cd hub
uv sync
uv run autoagent serve          # iMessage watcher, ingest API, review UI
uv run autoagent links          # prints the review UI and phone pairing links (they contain a token)

# 2. The Mac app and helpers
scripts/build-mac-app.sh        # builds AutoAgent.app into ~/Applications

# 3. The iPhone app
cd app
npm install                     # also applies patches in app/patches via patch-package
npx expo run:ios --device       # or: npm run web for the dashboard
```

To keep the hub running at login: `scripts/install-hub-launchd.sh` (then grant Full Disk Access to the Python binary it prints). Classification uses your Claude CLI login until `ANTHROPIC_API_KEY` is set.

## Connect Claude, ChatGPT or another assistant (MCP)

The hub serves a read-only MCP server at `/mcp` (Streamable HTTP), behind the same token as the API. It can search everything said and texted, read conversations with their notes and transcripts, and list actions (ideas included, with their product, horizon and effort) and topics.

```bash
# Claude Code, on the Mac running the hub
claude mcp add --scope user --transport http autoagent-hub http://127.0.0.1:8765/mcp \
  --header "Authorization: Bearer $(cat ~/.autoagent/token)"

# Any client that only speaks stdio (e.g. Claude Desktop's local config): no hub needed
cd hub && uv run python -m autoagent.mcp_tools --db ~/.autoagent/autoagent.db
```

Other devices on your tailnet can use the hub's Tailscale URL with `/mcp`. claude.ai and ChatGPT connectors run in the cloud, so they would need the hub on the public internet; it is not exposed that way.

## Tests

```bash
scripts/check.sh      # hub pytest, Swift tests, app typecheck, shared-code sync check
```

Real-device checks (background listening, phone calls, battery) are manual; see the notes in [docs/DESIGN.md](docs/DESIGN.md).

## Known limits

- Runs only while the Mac is awake. There is no Android or Windows support yet.
- The iPhone app cannot see what you type in other apps, or call audio (iOS does not allow it); the Mac helpers cover calls taken on the Mac.
- Slack and Gmail adapters are described in the design but are not built.
- `app/patches/` holds a small patch for `expo-modules-jsi` that lets it build with Swift 6.2 (Xcode 26.3).

## Licence

[MIT](LICENSE). The Expo module template files under `app/` keep their own MIT licence (650 Industries).
