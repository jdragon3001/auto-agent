"""Speakers: who said each line of a spoken conversation, worked out on this Mac once it is over.

Each microphone's audio is kept for a short while as one-minute files: the Mac writes its own to
~/.autoagent/audio/mac, and the iPhone uploads its own to ~/.autoagent/audio/phone (so a conversation the
phone heard in another room can be told apart too). A call on the Mac keeps its two sides apart: what the
Mac's microphone heard (call_me) and what the others said (call_others). When a conversation ends, `aa-diarize` splits that stretch of audio into voices ("clusters"), each
with a voiceprint (a unit-length embedding). Every transcript line takes the voice it overlaps
most. A voice is named when its voiceprint matches a known person's closely enough and clearly
better than anyone else's; otherwise it stays "Speaker N". Jack names people from the dashboard,
which teaches their voice. His own voice is learned from the words he dictates to AI tools: only
he talks while that key is held down.

While a conversation is still going, `follow` does the same over its last few minutes every minute or
so, to show who is talking. That view lives in memory only and is replaced by the full result at the end.

Then the audio is deleted, except a five-second clip of each voice nobody has named yet, so Jack
can hear who it is; the clip goes as soon as that voice is named. Audio not needed by any open conversation is deleted too, so nothing
older than the quiet window plus a couple of minutes stays on disk (six hours at most, enforced
by the recorder as well).
"""

from __future__ import annotations

import json
import logging
import shutil
import math
import os
import subprocess
import threading
import time
from dataclasses import dataclass, field, replace
from pathlib import Path

from autoagent import settings
from autoagent.classifier import OWNER_NAME
from autoagent.store import Store

log = logging.getLogger("autoagent.speakers")

AUDIO_ROOT = Path.home() / ".autoagent" / "audio"
AUDIO_DIRS = {"mac_mic": "mac", "phone_mic": "phone",   # whose microphone -> where its audio is kept
              "call_me": "call_me", "call_others": "call_others"}
ROOM_MICS = ("mac_mic", "phone_mic")                    # these can hear the same talk; only one is used
DIARIZE_BIN = os.environ.get("AUTOAGENT_DIARIZE", str(Path.home() / "Applications/AutoAgent.app/Contents/MacOS/aa-diarize"))
NEAREST_S = 0.5            # a line with no overlapping voice takes one this close
MIN_NAMED_S = 8.0          # a voice needs this much speech before it is named automatically
MARGIN = 0.08              # ...and must beat the next-best person by this much
SAME_CLUSTER = 0.75        # a later stretch of the same conversation: a voice this close is the same one
ME_FROM_DICTATION_S = 6.0  # dictated speech needed to learn Jack's voice from a conversation
CHUNK_S = 60.0
LIVE_EVERY_S = 60.0       # how often a conversation still going is looked at again
LIVE_WINDOW_S = 600.0     # how much of its latest audio each look covers (about 5 s of work)
LIVE_SAME = 0.6           # two looks at one conversation: voices this close are the same one
CLIP_S = 5.0              # how much of an unnamed voice is kept, so Jack can hear who it is


# --- pure parts --------------------------------------------------------------------------------

def cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))  # both are unit length


def line_voices(lines: list[tuple[int, float, float]], segments: list[dict]) -> dict[int, str]:
    """Each line (id, start, end) takes the voice it overlaps most, or one within NEAREST_S."""
    out = {}
    for lid, s, e in lines:
        overlap: dict[str, float] = {}
        for g in segments:
            o = min(e, g["end"]) - max(s, g["start"])
            if o > 0:
                overlap[g["speaker"]] = overlap.get(g["speaker"], 0) + o
        if overlap:
            out[lid] = max(overlap, key=overlap.get)
            continue
        near = min(segments, key=lambda g: min(abs(g["start"] - e), abs(g["end"] - s)), default=None)
        if near and min(abs(near["start"] - e), abs(near["end"] - s)) <= NEAREST_S:
            out[lid] = near["speaker"]
    return out


def best_match(embedding: list[float], prints: list[tuple[int, list[float]]], threshold: float) -> tuple[int | None, float]:
    """The person whose voiceprints come closest, if close enough and clearly ahead of the next."""
    per: dict[int, float] = {}
    for vid, emb in prints:
        per[vid] = max(per.get(vid, -1.0), cosine(embedding, emb))
    if not per:
        return None, 0.0
    ranked = sorted(per.items(), key=lambda kv: -kv[1])
    vid, score = ranked[0]
    second = ranked[1][1] if len(ranked) > 1 else -1.0
    return (vid if score >= threshold and score - second >= MARGIN else None), score


def mic_of(r) -> str | None:
    """Which kept microphone a line came from (an iPhone call the Mac overheard is the Mac's)."""
    if r["source"] in ROOM_MICS:
        return r["source"]
    if "-iphone-" in r["thread_id"]:
        return "mac_mic"
    try:  # a call recorded on the Mac says which side's audio was kept; other transcripts have none
        side = json.loads(r["meta"] or "{}").get("audio")
    except ValueError:
        side = None
    return side if side in AUDIO_DIRS else None


def line_end(r) -> float:
    try:
        end = float(json.loads(r["meta"] or "{}").get("end", 0))
    except (ValueError, TypeError):
        end = 0
    return end if end > r["ts"] else r["ts"] + max(1.0, 0.35 * len(r["text"].split()))


# --- the work ----------------------------------------------------------------------------------

def run_diarizer(start: float, end: float, audio_dir: Path) -> dict:
    out = subprocess.run([DIARIZE_BIN, "--dir", str(audio_dir), "--from", f"{start:.3f}", "--to", f"{end:.3f}"],
                         capture_output=True, text=True, timeout=900)
    if out.returncode != 0:
        raise RuntimeError(out.stderr.strip().splitlines()[-1] if out.stderr.strip() else f"exit {out.returncode}")
    return json.loads(out.stdout)


def clip_span(segments: list[dict], speaker: str, starts: list[float]) -> tuple[float, float, float] | None:
    """The longest stretch of one voice that lies inside a single kept minute: (file start, from, to),
    at most CLIP_S long."""
    best = None
    for g in segments:
        if g["speaker"] != speaker:
            continue
        for fs in starts:
            a, b = max(g["start"], fs), min(g["end"], fs + CHUNK_S)
            if b > a and (best is None or b - a > best[2] - best[1]):
                best = (fs, a, b)
    return best and (best[0], best[1], min(best[2], best[1] + CLIP_S))


def cut_clip(src: Path, offset: float, seconds: float, out: Path) -> None:
    ffmpeg = shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([ffmpeg, "-nostdin", "-loglevel", "error", "-y", "-ss", f"{offset:.3f}", "-t", f"{seconds:.3f}",
                    "-i", str(src), "-ac", "1", "-c:a", "aac", "-b:a", "48k", str(out)],
                   check=True, capture_output=True, timeout=60)


@dataclass
class Live:
    """Who has been talking in a conversation that isn't over yet."""
    voices: dict[str, dict] = field(default_factory=dict)   # cluster -> {embedding, heard}
    lines: dict[int, str] = field(default_factory=dict)     # event id -> cluster
    seconds: dict[int, float] = field(default_factory=dict)
    upto: dict[str, float] = field(default_factory=dict)    # microphone -> newest line looked at
    next_at: float = 0.0


class Speakers:
    def __init__(self, store: Store, diarize=run_diarizer, audio_root: Path = AUDIO_ROOT):
        self.store, self.diarize, self.audio_root = store, diarize, audio_root
        self._one_at_a_time = threading.Lock()   # a long conversation takes most of a GB to separate
        self._live_lock = threading.Lock()
        self._live: dict[int, Live] = {}

    def _run(self, start: float, end: float, mic: str) -> dict:
        with self._one_at_a_time:
            return self.diarize(start, end, self.audio_root / AUDIO_DIRS[mic])

    def applies(self, rows: list) -> bool:
        """Only microphones whose audio is kept can be told apart."""
        return any(mic_of(r) for r in rows)

    @staticmethod
    def microphones(rows: list) -> list[str]:
        """The microphones whose audio is diarized: both sides of a call; in a room the one that heard
        most of it. (Where both heard it, the phone's copies of the Mac's words were already dropped as duplicates.)"""
        counts = {m: 0 for m in AUDIO_DIRS}
        for r in rows:
            if m := mic_of(r):
                counts[m] += 1
        room = max(ROOM_MICS, key=lambda m: counts[m])
        return [m for m in AUDIO_DIRS if counts[m] and (m == room or m not in ROOM_MICS)]

    def label(self, cid: int, rows: list, now: float | None = None) -> str | None:
        """Work out who said each line of conversation `cid`. Returns an error, or None."""
        s = self.store
        error, done = None, []
        for mic in self.microphones(rows):
            todo = [r for r in rows if mic_of(r) == mic and r["speaker_cluster"] is None]
            if not todo:
                continue
            start = min(r["ts"] for r in todo) - 1
            end = max(line_end(r) for r in todo) + 1
            try:
                res = self._run(start, end, mic)
            except Exception as e:  # no audio kept, models missing, tool not installed: notes go ahead without names
                error = e
                s.execute("update conversations set speakers_error=? where id=?", (f"{type(e).__name__}: {e}"[:500], cid))
                log.info("no speaker separation for conversation %s: %s", cid, e)
                continue
            done.append((mic, res, self._save(cid, todo, res, mic)))
        if done:
            if error is None:
                s.execute("update conversations set speakers_error=null where id=?", (cid,))
            s.execute("update conversations set diarized_at=? where id=?", (now or time.time(), cid))
            self.learn_me_from_dictation(cid)
            self.name_voices(cid)
            self.name_my_side(cid, rows)
            for mic, res, rename in done:
                self.keep_clips(cid, self.audio_root / AUDIO_DIRS[mic], res.get("segments", []), rename)
        return str(error) if error else None

    def _save(self, cid: int, todo: list, res: dict, mic: str) -> dict[str, str]:
        s = self.store
        voices = line_voices([(r["id"], r["ts"], line_end(r)) for r in todo], res.get("segments", []))
        found = res.get("speakers", {})
        if mic == "call_me":    # it also picks up the others from the loudspeaker; their words are on their own side
            found = {sid: sp for sid, sp in found.items() if sid in voices.values()}
        # one diarizer run numbers its voices S1, S2...; a conversation can be run more than once
        # (talk picked back up after the audio was deleted, or the other side of a call), so match new voices to earlier ones
        known = {r["cluster"]: json.loads(r["embedding"]) for r in s.query(
            "select cluster, embedding from conversation_speakers where conversation_id=?", (cid,))}
        rename: dict[str, str] = {}
        for sid, sp in found.items():
            close = max(known.items(), key=lambda kv: cosine(sp["embedding"], kv[1]), default=None)
            if close and cosine(sp["embedding"], close[1]) >= SAME_CLUSTER:
                rename[sid] = close[0]
            else:
                rename[sid] = f"v{len(known) + 1}"
                known[rename[sid]] = sp["embedding"]
        with s._lock, s.conn:
            for sid, sp in found.items():
                s.conn.execute(
                    """insert into conversation_speakers(conversation_id, cluster, seconds, embedding) values(?,?,?,?)
                       on conflict(conversation_id, cluster) do update set seconds=seconds+excluded.seconds""",
                    (cid, rename[sid], sp["seconds"], json.dumps(sp["embedding"])))
            for lid, sid in voices.items():
                s.conn.execute("update events set speaker_cluster=? where id=?", (rename[sid], lid))
        return rename

    def name_my_side(self, cid: int, rows: list) -> None:
        """On a call, one lone voice at the Mac's own microphone is Jack's. It teaches nothing: his voice is
        learned only where he is certain."""
        side: dict[str, set[str]] = {"call_me": set(), "call_others": set()}
        ids = {r["id"]: mic_of(r) for r in rows}
        for r in self.store.query("select id, speaker_cluster from events where conversation_id=? and speaker_cluster is not null", (cid,)):
            if ids.get(r["id"]) in side:
                side[ids[r["id"]]].add(r["speaker_cluster"])
        if len(side["call_me"]) == 1 and not side["call_me"] & side["call_others"]:
            self.store.execute("""update conversation_speakers set voice_id=?, named_by='call' where conversation_id=? and cluster=?
                                  and voice_id is null and coalesce(named_by, 'auto') = 'auto'""",
                               (self.me(), cid, *side["call_me"]))
            self.drop_named_clips(cid)

    # --- while it is still going -------------------------------------------------------------

    def follow(self, cid: int, rows: list, now: float) -> bool:
        """Look at the latest few minutes of an open conversation to show who is talking. True if it looked."""
        with self._live_lock:
            was = self._live.get(cid) or Live()
        live = replace(was, upto=dict(was.upto))     # readers keep the last finished look until this one is
        if now < live.next_at or not rows or now - rows[0]["ts"] < LIVE_EVERY_S:
            return False
        looked = False
        for mic in self.microphones(rows):
            todo = [r for r in rows if mic_of(r) == mic and r["speaker_cluster"] is None]
            last = live.upto.get(mic)
            if not todo or (last is not None and todo[-1]["ts"] <= last):
                continue
            looked = True
            end = max(line_end(r) for r in todo) + 1
            first = todo[0]["ts"] - 1
            # the first look covers everything so far; later ones the last few minutes, or back to the one before
            start = first if last is None else max(first, min(last - LIVE_EVERY_S, end - LIVE_WINDOW_S))
            try:
                res = self._run(start, end, mic)
            except Exception as e:
                log.info("no live speakers for conversation %s yet: %s", cid, e)
                continue
            self._merge(cid, live, [r for r in todo if r["ts"] >= start], res)
            live.upto[mic] = todo[-1]["ts"]
        live.next_at = now + LIVE_EVERY_S
        with self._live_lock:
            self._live[cid] = live
        return looked

    def _merge(self, cid: int, live: Live, rows: list, res: dict) -> None:
        known = {r["cluster"]: json.loads(r["embedding"]) for r in self.store.query(
            "select cluster, embedding from conversation_speakers where conversation_id=?", (cid,))}
        known |= {c: v["embedding"] for c, v in live.voices.items()}
        found = res.get("speakers", {})
        pairs = sorted(((cosine(sp["embedding"], e), sid, c) for sid, sp in found.items() for c, e in known.items()), reverse=True)
        rename: dict[str, str] = {}
        for score, sid, c in pairs:     # closest first, and two voices heard together are never one person
            if score >= LIVE_SAME and sid not in rename and c not in rename.values():
                rename[sid] = c
        n = len(known)
        for sid, sp in found.items():
            if sid not in rename:
                n += 1
                rename[sid] = f"v{n}"
        voices, lines, seconds = dict(live.voices), dict(live.lines), dict(live.seconds)
        for sid, sp in found.items():
            if sp["seconds"] > voices.get(rename[sid], {"heard": 0})["heard"]:   # the longest sample is the truest
                voices[rename[sid]] = {"embedding": sp["embedding"], "heard": sp["seconds"]}
        heard = line_voices([(r["id"], r["ts"], line_end(r)) for r in rows], res.get("segments", []))
        for r in rows:
            lines.pop(r["id"], None)
            if r["id"] in heard:
                lines[r["id"]] = rename[heard[r["id"]]]
                seconds[r["id"]] = line_end(r) - r["ts"]
        live.voices, live.lines, live.seconds = voices, lines, seconds

    def forget_live(self, still_going: set[int]) -> None:
        with self._live_lock:
            for cid in [c for c in self._live if c not in still_going]:
                del self._live[cid]

    def view(self, cid: int, state: str) -> tuple[dict[str, dict], dict[int, str]]:
        """Who to show for a conversation: its saved voices and, until its notes are written, the live ones.
        Returns (labels, event id -> cluster for lines whose voice isn't saved yet)."""
        with self._live_lock:
            live = self._live.get(cid) if state in ("open", "closing", "queued", "writing") else None
        saved = self.labels(cid)
        if live is None:
            return saved, {}
        voices, lines, seconds = live.voices, live.lines, live.seconds
        here = {r["id"] for r in self.store.query(
            "select id from events where conversation_id=? and speaker_cluster is null and dup_of is null", (cid,))}
        lines = {e: c for e, c in lines.items() if e in here}    # some may have moved on when the subject changed
        prints = [(r["voice_id"], json.loads(r["embedding"])) for r in self.store.query("select voice_id, embedding from voiceprints")]
        names = {r["id"]: r["name"] for r in self.store.query("select id, name from voices")}
        threshold = float(settings.get(self.store, "speaker_match_threshold"))
        out, n = dict(saved), sum(not v["name"] for v in saved.values())
        for c in dict.fromkeys(lines[e] for e in sorted(lines)):
            if c in out:
                continue
            spoke = sum(seconds[e] for e, cl in lines.items() if cl == c)
            vid, score = best_match(voices[c]["embedding"], prints, threshold)
            name = names.get(vid) if spoke >= MIN_NAMED_S else None
            n += not name
            out[c] = {"cluster": c, "name": name, "label": name or f"Speaker {n}", "seconds": round(spoke, 1),
                      "score": score, "named_by": "auto", "clip": False, "live": True}
        return out, lines

    def clip(self, cid: int, cluster: str) -> Path:
        return self.audio_root / "clips" / f"{int(cid)}-{cluster}.m4a"

    def keep_clips(self, cid: int, audio_dir: Path, segments: list[dict], rename: dict[str, str]) -> None:
        """Keep a few seconds of each voice nobody has named yet; deleted once it is named."""
        unnamed = {r["cluster"] for r in self.store.query(
            "select cluster from conversation_speakers where conversation_id=? and voice_id is null", (cid,))}
        starts = {}
        for f in audio_dir.glob("*.caf"):
            try:
                starts[float(f.stem) / 1000] = f
            except ValueError:
                pass
        for sid, cluster in rename.items():
            if cluster not in unnamed or self.clip(cid, cluster).exists():
                continue
            span = clip_span(segments, sid, list(starts))
            if not span:
                continue
            try:
                cut_clip(starts[span[0]], span[1] - span[0], span[2] - span[1], self.clip(cid, cluster))
            except Exception as e:
                log.info("no clip for conversation %s voice %s: %s", cid, cluster, e)

    def drop_named_clips(self, cid: int) -> None:
        for r in self.store.query("select cluster from conversation_speakers where conversation_id=? and voice_id is not null", (cid,)):
            self.clip(cid, r["cluster"]).unlink(missing_ok=True)

    def learn_me_from_dictation(self, cid: int) -> None:
        """The voice that did the dictating (only Jack holds the dictation key) is Jack's."""
        s = self.store
        rows = s.query("""select speaker_cluster, sum(length(text)) n from events where conversation_id=?
                          and skip='to_agent' and speaker_cluster is not null group by 1 order by n desc""", (cid,))
        if not rows:
            return
        cluster = rows[0]["speaker_cluster"]
        total = sum(r["n"] for r in rows)
        sp = s.query("select * from conversation_speakers where conversation_id=? and cluster=?", (cid, cluster))[0]
        # mostly one voice, enough of it, and nobody has said otherwise for this conversation
        if rows[0]["n"] / total < 0.7 or sp["seconds"] < ME_FROM_DICTATION_S or sp["named_by"] == "jack":
            return
        me = self.me()
        s.execute("insert into voiceprints(voice_id, embedding, seconds, conversation_id, source, created_at) values(?,?,?,?,?,?)",
                  (me, sp["embedding"], sp["seconds"], cid, "dictation", time.time()))
        s.execute("update conversation_speakers set voice_id=?, score=1, named_by='dictation' where conversation_id=? and cluster=?",
                  (me, cid, cluster))

    def me(self) -> int:
        r = self.store.query("select id from voices where is_me=1")
        if r:
            return r[0]["id"]
        with self.store._lock, self.store.conn:
            return self.store.conn.execute("insert into voices(name, is_me, created_at) values(?,1,?)",
                                           (OWNER_NAME, time.time())).lastrowid

    def name_voices(self, cid: int) -> None:
        """Name each voice that matches a known person; leave Jack's own labels alone."""
        s = self.store
        threshold = float(settings.get(s, "speaker_match_threshold"))
        prints = [(r["voice_id"], json.loads(r["embedding"])) for r in s.query(
            "select voice_id, embedding from voiceprints where coalesce(conversation_id, -1) != ?", (cid,))]
        for sp in s.query("""select * from conversation_speakers where conversation_id=?
                             and coalesce(named_by, 'auto') = 'auto'""", (cid,)):
            vid, score = best_match(json.loads(sp["embedding"]), prints, threshold)
            s.execute("update conversation_speakers set voice_id=?, score=?, named_by='auto' where conversation_id=? and cluster=?",
                      (vid if sp["seconds"] >= MIN_NAMED_S else None, score, cid, sp["cluster"]))
        self.drop_named_clips(cid)

    def set_name(self, cid: int, cluster: str, name: str | None, me: bool = False) -> bool:
        """Jack says who a voice is (or that it is nobody known): teaches that person's voice."""
        s = self.store
        sp = s.query("select * from conversation_speakers where conversation_id=? and cluster=?", (cid, cluster))
        if not sp:
            return False
        sp = sp[0]
        s.execute("delete from voiceprints where conversation_id=? and embedding=?", (cid, sp["embedding"]))
        vid = None
        if me:
            vid = self.me()
        elif name:
            name = name.strip()[:80]
            r = s.query("select id from voices where lower(name)=lower(?)", (name,))
            if r:
                vid = r[0]["id"]
            else:
                with s._lock, s.conn:
                    vid = s.conn.execute("insert into voices(name, is_me, created_at) values(?,0,?)", (name, time.time())).lastrowid
        if vid:
            s.execute("insert into voiceprints(voice_id, embedding, seconds, conversation_id, source, created_at) values(?,?,?,?,?,?)",
                      (vid, sp["embedding"], sp["seconds"], cid, "jack", time.time()))
        s.execute("update conversation_speakers set voice_id=?, score=null, named_by='jack' where conversation_id=? and cluster=?",
                  (vid, cid, cluster))
        if vid:
            self.clip(cid, cluster).unlink(missing_ok=True)
        return True

    def labels(self, cid: int) -> dict[str, dict]:
        """cluster -> {name, label, seconds, score, named_by}; unnamed voices are Speaker 1, 2... by first words."""
        s = self.store
        order = [r["speaker_cluster"] for r in s.query(
            """select speaker_cluster, min(ts) t from events where conversation_id=? and speaker_cluster is not null
               group by 1 order by t""", (cid,))]
        out, n = {}, 0
        for sp in s.query("""select cs.*, v.name from conversation_speakers cs left join voices v on v.id=cs.voice_id
                             where conversation_id=?""", (cid,)):
            out[sp["cluster"]] = {"cluster": sp["cluster"], "name": sp["name"], "seconds": round(sp["seconds"], 1),
                                  "score": sp["score"], "named_by": sp["named_by"],
                                  "clip": not sp["name"] and self.clip(cid, sp["cluster"]).exists()}
        for cl in order + [c for c in out if c not in order]:
            if cl in out and not out[cl]["name"]:
                n += 1
                out[cl]["label"] = f"Speaker {n}"
            elif cl in out:
                out[cl]["label"] = out[cl]["name"]
        return out

    # --- the kept audio ----------------------------------------------------------------------

    def sweep(self, now: float, quiet_s: float) -> int:
        """Delete kept audio no open conversation needs: everything except the last few minutes
        and the stretches of conversations still open, queued or being written."""
        busy = self.store.query("""select start_ts, max(end_ts, last_received) e from conversations
                                   where state in ('open','queued','writing')""")
        removed = 0
        for f in self.audio_root.glob("*/*.caf"):
            try:
                start = float(f.stem) / 1000
            except ValueError:
                continue
            end = start + CHUNK_S
            recent = end > now - quiet_s - 120   # may still join a conversation
            needed = any(end >= b["start_ts"] - 5 and start <= b["e"] + 5 for b in busy)
            if not recent and not needed:
                f.unlink(missing_ok=True)
                removed += 1
        return removed
