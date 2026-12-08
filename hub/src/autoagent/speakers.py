"""Speakers: who said each line of a room conversation, worked out on this Mac once it is over.

Each microphone's audio is kept for a short while as one-minute files: the Mac writes its own to
~/.autoagent/audio/mac, and the iPhone uploads its own to ~/.autoagent/audio/phone (so a conversation the
phone heard in another room can be told apart too). When a conversation ends, `aa-diarize` splits that stretch of audio into voices ("clusters"), each
with a voiceprint (a unit-length embedding). Every transcript line takes the voice it overlaps
most. A voice is named when its voiceprint matches a known person's closely enough and clearly
better than anyone else's; otherwise it stays "Speaker N". Jack names people from the dashboard,
which teaches their voice. His own voice is learned from the words he dictates to AI tools: only
he talks while that key is held down.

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
import time
from pathlib import Path

from autoagent import settings
from autoagent.classifier import OWNER_NAME
from autoagent.store import Store

log = logging.getLogger("autoagent.speakers")

AUDIO_ROOT = Path.home() / ".autoagent" / "audio"
AUDIO_DIRS = {"mac_mic": "mac", "phone_mic": "phone"}   # whose microphone -> where its audio is kept
DIARIZE_BIN = os.environ.get("AUTOAGENT_DIARIZE", str(Path.home() / "Applications/AutoAgent.app/Contents/MacOS/aa-diarize"))
NEAREST_S = 0.5            # a line with no overlapping voice takes one this close
MIN_NAMED_S = 8.0          # a voice needs this much speech before it is named automatically
MARGIN = 0.08              # ...and must beat the next-best person by this much
SAME_CLUSTER = 0.75        # a later stretch of the same conversation: a voice this close is the same one
ME_FROM_DICTATION_S = 6.0  # dictated speech needed to learn Jack's voice from a conversation
CHUNK_S = 60.0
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
    if r["source"] in AUDIO_DIRS:
        return r["source"]
    return "mac_mic" if "-iphone-" in r["thread_id"] else None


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


class Speakers:
    def __init__(self, store: Store, diarize=run_diarizer, audio_root: Path = AUDIO_ROOT):
        self.store, self.diarize, self.audio_root = store, diarize, audio_root

    def applies(self, rows: list) -> bool:
        """Only microphones whose audio is kept can be told apart."""
        return any(mic_of(r) for r in rows)

    @staticmethod
    def microphone(rows: list) -> str:
        """The microphone that heard most of the conversation; its audio is the one diarized. (In a room
        where both heard it, the phone's copies of the Mac's words were already dropped as duplicates.)"""
        counts = {m: sum(mic_of(r) == m for r in rows) for m in AUDIO_DIRS}
        return max(counts, key=counts.get)

    def label(self, cid: int, rows: list, now: float | None = None) -> str | None:
        """Work out who said each line of conversation `cid`. Returns an error, or None."""
        s = self.store
        mic = self.microphone(rows)
        mine = [r for r in rows if mic_of(r) == mic]
        todo = [r for r in mine if r["speaker_cluster"] is None]
        if not todo:
            return None
        start = min(r["ts"] for r in todo) - 1
        end = max(line_end(r) for r in todo) + 1
        try:
            res = self.diarize(start, end, self.audio_root / AUDIO_DIRS[mic])
        except Exception as e:  # no audio kept, models missing, tool not installed: notes go ahead without names
            s.execute("update conversations set speakers_error=? where id=?", (f"{type(e).__name__}: {e}"[:500], cid))
            log.info("no speaker separation for conversation %s: %s", cid, e)
            return str(e)
        # one diarizer run numbers its voices S1, S2...; a conversation can be run more than once
        # (talk picked back up after the audio was deleted), so match new voices to earlier ones
        known = {r["cluster"]: json.loads(r["embedding"]) for r in s.query(
            "select cluster, embedding from conversation_speakers where conversation_id=?", (cid,))}
        rename: dict[str, str] = {}
        for sid, sp in res.get("speakers", {}).items():
            close = max(known.items(), key=lambda kv: cosine(sp["embedding"], kv[1]), default=None)
            if close and cosine(sp["embedding"], close[1]) >= SAME_CLUSTER:
                rename[sid] = close[0]
            else:
                rename[sid] = f"v{len(known) + 1}"
                known[rename[sid]] = sp["embedding"]
        voices = line_voices([(r["id"], r["ts"], line_end(r)) for r in todo], res.get("segments", []))
        with s._lock, s.conn:
            for sid, sp in res.get("speakers", {}).items():
                s.conn.execute(
                    """insert into conversation_speakers(conversation_id, cluster, seconds, embedding) values(?,?,?,?)
                       on conflict(conversation_id, cluster) do update set seconds=seconds+excluded.seconds""",
                    (cid, rename[sid], sp["seconds"], json.dumps(sp["embedding"])))
            for lid, sid in voices.items():
                s.conn.execute("update events set speaker_cluster=? where id=?", (rename[sid], lid))
            s.conn.execute("update conversations set speakers_error=null, diarized_at=? where id=?", (now or time.time(), cid))
        self.learn_me_from_dictation(cid)
        self.name_voices(cid)
        self.keep_clips(cid, self.audio_root / AUDIO_DIRS[mic], res.get("segments", []), rename)
        return None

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
