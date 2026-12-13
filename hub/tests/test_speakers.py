import math
import time

from fastapi.testclient import TestClient

from autoagent import room
from autoagent.conversations import Conversations
from autoagent.models import Event
from autoagent.server import create_app
from autoagent.speakers import Speakers, best_match, line_voices
from autoagent.store import Store
from autoagent.segmenting import Segmenter
from test_conversations import NoSplit, Writer

T0 = time.mktime((2026, 12, 5, 20, 0, 0, 0, 0, -1))
MIN = 60


def unit(*v):
    n = math.sqrt(sum(x * x for x in v))
    return [x / n for x in v]


JACK, SAM, NINA = unit(1, 0, 0, 0), unit(0, 1, 0, 0), unit(0, 0, 1, 0)
LINE = "okay so the plan for the launch is to ship the pricing page first"  # 14 words


class Diarizer:
    """Stands in for aa-diarize: voice A talks on even lines, voice B on odd ones."""

    def __init__(self, a, b):
        self.a, self.b, self.calls = a, b, []

    def __call__(self, start, end, audio_dir=None):
        self.calls.append((start, end))
        self.dirs = getattr(self, 'dirs', []) + [audio_dir]
        segs = [{"speaker": "S1" if k % 2 == 0 else "S2", "start": T0 + 20 * k - 0.2, "end": T0 + 20 * k + 6}
                for k in range(200) if start <= T0 + 20 * k <= end]
        return {"segments": segs, "speakers": {"S1": {"seconds": 60, "embedding": self.a},
                                               "S2": {"seconds": 60, "embedding": self.b}}}


def conversation(s, first=0, n=30, dictated=(), start=T0):
    for k in range(first, first + n):
        meta = {"end": str(start + 20 * k + 5)}
        if k in dictated:
            meta |= {"to_agent": "true", "agent": "Claude Code in Ghostty, via Vowen"}
        s.add_events([Event(source="mac_mic", external_id=f"m{k}-{start}", thread_id=room.room_thread(start), speaker="mic",
                            thread_name=room.ROOM_THREAD_NAME, text=LINE, ts=start + 20 * k, meta=meta)])
    s.execute("update events set received_at=ts+2")


def setup(tmp_path, diarizer):
    s = Store(tmp_path / "a.db")
    w = Writer()
    return s, Conversations(s, w.factory, Speakers(s, diarizer, tmp_path / "audio"), Segmenter(s, NoSplit)), w


def test_each_line_takes_the_voice_it_overlaps_most():
    segs = [{"speaker": "S1", "start": 0, "end": 4}, {"speaker": "S2", "start": 4, "end": 10}]
    assert line_voices([(1, 0.5, 3), (2, 3, 9), (3, 10.3, 12), (4, 30, 31)], segs) == {1: "S1", 2: "S2", 3: "S2"}


def test_a_voice_is_named_only_when_close_and_clearly_ahead():
    prints = [(1, JACK), (2, SAM)]
    assert best_match(unit(0.9, 0.1, 0, 0), prints, 0.65)[0] == 1
    assert best_match(unit(1, 1, 0, 0), prints, 0.65)[0] is None      # equally like both: not named
    assert best_match(NINA, prints, 0.65)[0] is None                    # like nobody known


def test_jacks_voice_is_learned_from_his_dictation_and_used_in_the_notes(tmp_path):
    s, c, w = setup(tmp_path, Diarizer(JACK, SAM))
    conversation(s, dictated={0, 2, 4})                     # even lines are voice S1, the one dictating
    c.tick(now=T0 + 30 * 20 + 11 * MIN)
    prompt = w.calls[-1]
    assert "] Jack: okay so" in prompt and "] Speaker 1: okay so" in prompt
    assert "told apart by voice" in prompt
    me = s.query("select v.name, count(p.id) n from voices v join voiceprints p on p.voice_id=v.id where v.is_me=1")[0]
    assert (me["name"], me["n"]) == ("Jack", 1)


def test_naming_a_voice_once_recognizes_it_next_time(tmp_path):
    s, c, w = setup(tmp_path, Diarizer(JACK, SAM))
    conversation(s, dictated={0, 2})
    c.tick(now=T0 + 30 * 20 + 11 * MIN)
    cid = s.query("select id from conversations")[0][0]
    other = next(v for v in c.speakers.labels(cid).values() if v["label"] == "Speaker 1")
    assert c.speakers.set_name(cid, other["cluster"], "Sam")
    # the next evening: Sam again (slightly different), and Nina, whom nobody has named
    c.speakers.diarize = Diarizer(unit(0.1, 0.95, 0, 0), NINA)
    later = T0 + 86400
    conversation(s, start=later)
    c.tick(now=later + 30 * 20 + 11 * MIN)
    cid2 = s.query("select id from conversations order by id desc")[0][0]
    assert sorted(v["label"] for v in c.speakers.labels(cid2).values()) == ["Sam", "Speaker 1"]


def test_without_kept_audio_the_notes_are_still_written(tmp_path):
    def broken(start, end, audio_dir):
        raise RuntimeError("no kept audio between those times")
    s, c, w = setup(tmp_path, broken)
    conversation(s)
    c.tick(now=T0 + 30 * 20 + 11 * MIN)
    row = s.query("select state, speakers_error from conversations")[0]
    assert row["state"] == "noted" and "no kept audio" in row["speakers_error"]
    assert "] mic: okay so" in w.calls[-1]


def test_a_conversation_picked_back_up_keeps_its_speaker_names(tmp_path):
    d = Diarizer(JACK, SAM)
    s, c, w = setup(tmp_path, d)
    conversation(s, n=30)
    c.tick(now=T0 + 30 * 20 + 11 * MIN)
    cid = s.query("select id from conversations")[0][0]
    c.speakers.set_name(cid, "v2", "Sam")
    conversation(s, first=30, n=30)                         # talk resumes within the quiet window
    c.assign()
    s.execute("update conversations set state='queued' where id=?", (cid,))
    d2 = c.speakers.diarize = Diarizer(SAM, JACK)          # the new run numbers the voices the other way round
    c.write(cid, now=T0 + 3 * 3600)
    assert len(d.calls) == 1 and d2.calls[0][0] >= T0 + 20 * 30 - 1   # only the new lines were sent the second time
    lab = c.speakers.labels(cid)
    assert len(lab) == 2 and {v["label"] for v in lab.values()} == {"Sam", "Speaker 1"}
    later = s.query("select speaker_cluster from events where ts=?", (T0 + 20 * 30,))[0][0]   # an even line: Sam now
    assert lab[later]["label"] == "Sam"


def test_kept_audio_is_deleted_once_no_open_conversation_needs_it(tmp_path):
    s, c, w = setup(tmp_path, Diarizer(JACK, SAM))
    audio = tmp_path / "audio" / "mac"
    audio.mkdir(parents=True)
    now = T0 + 5 * 3600
    for start in (T0, now - 3600, now - 60):                 # done long ago / during an open conversation / just now
        (audio / f"{int(start * 1000)}.caf").write_bytes(b"x")
    s.execute("""insert into conversations(stream, start_ts, end_ts, last_received, state, created_at)
                 values('room', ?, ?, ?, 'open', ?)""", (now - 3700, now - 3500, now - 3500, now))
    assert c.speakers.sweep(now, 600) == 1
    assert sorted(int(f.stem) for f in audio.glob("*.caf")) == [int((now - 3600) * 1000), int((now - 60) * 1000)]


def test_dashboard_names_a_speaker(tmp_path):
    s, c, w = setup(tmp_path, Diarizer(JACK, SAM))
    conversation(s)
    c.tick(now=T0 + 30 * 20 + 11 * MIN)
    app = TestClient(create_app(s, "tok"))
    h = {"Authorization": "Bearer tok"}
    cid = s.query("select id from conversations")[0][0]
    d = app.get(f"/api/conversations/{cid}", headers=h).json()
    assert {sp["label"] for sp in d["speakers"]} == {"Speaker 1", "Speaker 2"}
    cl = d["speakers"][0]["cluster"]
    assert app.post(f"/api/conversations/{cid}/speakers/{cl}", headers=h, json={"me": True}).status_code == 200
    d = app.get(f"/api/conversations/{cid}", headers=h).json()
    assert "Jack" in {sp["label"] for sp in d["speakers"]}
    assert any(t["speaker"] == "Jack" for t in d["transcript"])
    assert app.get("/api/voices", headers=h).json()[0]["name"] == "Jack"


def test_a_conversation_the_phone_heard_alone_is_told_apart_from_the_phones_uploaded_audio(tmp_path):
    d = Diarizer(JACK, SAM)
    s, c, w = setup(tmp_path, d)
    away = room.away_thread(T0)
    for k in range(30):
        s.add_events([Event(source="phone_mic", external_id=f"p{k}", thread_id=away, speaker="mic",
                            thread_name=room.AWAY_THREAD_NAME, text=LINE, ts=T0 + 20 * k, meta={"end": str(T0 + 20 * k + 5)})])
    s.execute("update events set received_at=ts+2")
    c.tick(now=T0 + 30 * 20 + 11 * MIN)
    assert d.dirs == [tmp_path / "audio" / "phone"]
    assert "] Speaker 1: okay so" in w.calls[-1] and "told apart by voice" in w.calls[-1]


def test_the_phone_uploads_its_audio_to_the_hub(tmp_path):
    s = Store(tmp_path / "a.db")
    app, h = TestClient(create_app(s, "tok", tmp_path / "audio")), {"Authorization": "Bearer tok"}
    assert app.post("/api/audio/phone/1796600000123.caf", content=b"caf-bytes", headers=h).status_code == 200
    f = tmp_path / "audio" / "phone" / "1796600000123.caf"
    assert f.read_bytes() == b"caf-bytes" and oct(f.stat().st_mode & 0o777) == "0o600"
    assert app.post("/api/audio/phone/..%2Fescape.caf", content=b"x", headers=h).status_code in (400, 404)
    assert app.post("/api/audio/phone/1796600000123.caf", content=b"x").status_code == 401
    assert app.post("/api/audio/phone/1796600000124.caf", content=b"", headers=h).status_code == 413


def test_an_unnamed_voice_keeps_a_short_clip_to_hear_until_it_is_named(tmp_path):
    import subprocess
    mac = tmp_path / "audio" / "mac"
    mac.mkdir(parents=True)
    wav = tmp_path / "tone.wav"   # a minute of audio, stored the way the recorder stores it (AAC in CAF)
    subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=300:duration=60",
                    "-ac", "1", "-ar", "16000", str(wav)], check=True)
    subprocess.run(["afconvert", "-f", "caff", "-d", "aac", str(wav), str(mac / f"{int(T0 * 1000)}.caf")], check=True)
    s, c, w = setup(tmp_path, Diarizer(JACK, SAM))
    conversation(s)
    c.tick(now=T0 + 30 * 20 + 11 * MIN)
    app = TestClient(create_app(s, "tok", audio_root=tmp_path / "audio"))
    h = {"Authorization": "Bearer tok"}
    cid = s.query("select id from conversations")[0][0]
    speakers = app.get(f"/api/conversations/{cid}", headers=h).json()["speakers"]
    assert all(sp["clip"] for sp in speakers)
    first, other = speakers[0]["cluster"], speakers[1]["cluster"]
    clip = app.get(f"/api/conversations/{cid}/speakers/{first}/clip", headers=h)
    assert clip.status_code == 200 and clip.headers["content-type"] == "audio/mp4" and len(clip.content) > 1000
    assert app.get(f"/api/conversations/{cid}/speakers/{first}/clip").status_code == 401
    assert app.get(f"/api/conversations/{cid}/speakers/..%2F..%2Fx/clip", headers=h).status_code == 404
    app.post(f"/api/conversations/{cid}/speakers/{first}", headers=h, json={"name": "Sam"})
    assert app.get(f"/api/conversations/{cid}/speakers/{first}/clip", headers=h).status_code == 404   # named: deleted
    assert app.get(f"/api/conversations/{cid}/speakers/{other}/clip", headers=h).status_code == 200


# --- calls on the Mac ------------------------------------------------------------------------------

CALL = "call_transcript:mac-1"


class CallDiarizer:
    """One voice per entry of `sides[dir]`, taking turns of 20 s; keeps which audio it was given."""

    def __init__(self, **sides):
        self.sides, self.dirs = sides, []

    def __call__(self, start, end, audio_dir):
        self.dirs.append(audio_dir.name)
        voices = self.sides[audio_dir.name]
        if isinstance(voices, Exception):
            raise voices
        return {"segments": [{"speaker": f"S{k // 2 % len(voices) + 1}", "start": T0 + 20 * k - 0.2, "end": T0 + 20 * k + 6}
                             for k in range(200) if start <= T0 + 20 * k <= end],
                "speakers": {f"S{i}": {"seconds": 60, "embedding": v} for i, v in enumerate(voices, 1)}}


def call(s, n=30, audio=True):
    """Jack's side on even lines, the others' on odd ones."""
    for k in range(n):
        who = "others" if k % 2 else "me"
        meta = {"end": str(T0 + 20 * k + 5), "audio": f"call_{who}"} if audio else None
        s.add_events([Event(source="call_transcript", external_id=f"c{k}", thread_id=CALL, thread_name="Call (Zoom)",
                            speaker=who, text=LINE, ts=T0 + 20 * k, meta=meta or {})])
    s.execute("update events set received_at=ts+2")


OVER = T0 + 30 * 20 + 11 * MIN


def test_both_sides_of_a_call_are_told_apart_and_the_lone_voice_on_my_side_is_mine(tmp_path):
    d = CallDiarizer(call_me=[JACK], call_others=[SAM, NINA])
    s, c, w = setup(tmp_path, d)
    call(s)
    c.tick(now=OVER)
    assert d.dirs == ["call_me", "call_others"]
    prompt = w.calls[-1]
    assert "] Jack [me]: okay so" in prompt and "] me: " not in prompt
    assert "] Speaker 1 [others]: okay so" in prompt and "] Speaker 2 [others]: okay so" in prompt
    assert s.query("select count(*) from voiceprints")[0][0] == 0        # guessed from the side, so nothing is learned
    d = c.detail(1)
    assert [x["label"] for x in d["speakers"]] == ["Jack", "Speaker 1", "Speaker 2"] and d["speakers_error"] is None


def test_two_people_on_my_side_of_a_call_are_not_both_called_jack(tmp_path):
    s, c, w = setup(tmp_path, CallDiarizer(call_me=[JACK, SAM], call_others=[NINA]))
    call(s)
    c.tick(now=OVER)
    assert sorted(v["label"] for v in c.speakers.labels(1).values()) == ["Speaker 1", "Speaker 2", "Speaker 3"]
    assert "] Speaker 1 [me]: " in w.calls[-1]


def test_one_side_of_a_call_without_audio_leaves_the_other_told_apart(tmp_path):
    s, c, w = setup(tmp_path, CallDiarizer(call_me=[JACK], call_others=RuntimeError("no kept audio")))
    call(s)
    c.tick(now=OVER)
    assert "] Jack [me]: " in w.calls[-1] and "] others: " in w.calls[-1]
    assert "no kept audio" in s.query("select speakers_error from conversations")[0][0]


def test_calls_recorded_before_audio_was_kept_and_pasted_ones_are_left_as_they_were(tmp_path):
    d = CallDiarizer()
    s, c, w = setup(tmp_path, d)
    call(s, audio=False)
    c.tick(now=OVER)
    assert d.dirs == [] and "] me: okay so" in w.calls[-1] and "] others: okay so" in w.calls[-1]
    assert s.query("select speakers_error from conversations")[0][0] is None


# --- while people are still talking ----------------------------------------------------------------

def saved(s):
    return [tuple(r) for r in s.query("select speaker_cluster from events union all select cluster from conversation_speakers")
            if r[0] is not None]


def test_an_open_conversation_shows_who_is_talking_and_saves_nothing_until_it_is_over(tmp_path):
    d = Diarizer(JACK, SAM)
    s, c, w = setup(tmp_path, d)
    me = c.speakers.me()
    s.execute("insert into voiceprints(voice_id, embedding, seconds, source, created_at) values(?,?,60,'jack',0)", (me, str(JACK)))
    conversation(s, n=30)
    c.assign()
    c.follow_speakers(T0 + 30 * 20)
    got = c.detail(1)
    assert [(x["label"], x["live"]) for x in got["speakers"]] == [("Jack", True), ("Speaker 1", True)]
    assert [x["speaker"] for x in got["transcript"][:3]] == ["Jack", "Speaker 1", "Jack"]
    assert c.lines(1)["lines"][1]["speaker"] == "Speaker 1"
    assert saved(s) == []
    c.follow_speakers(T0 + 30 * 20 + 5)                       # too soon, and nobody has said more
    c.follow_speakers(T0 + 30 * 20 + 200)
    assert len(d.calls) == 1
    c.tick(now=OVER)                                          # over: the full pass over everything, as always
    assert d.calls[1][0] == T0 - 1 and len(saved(s)) == 32
    got = c.detail(1)
    assert not any(x.get("live") for x in got["speakers"]) and {x["label"] for x in got["speakers"]} == {"Jack", "Speaker 1"}


def test_later_looks_cover_only_recent_talk_and_keep_the_same_voices(tmp_path):
    d = Diarizer(JACK, SAM)
    s, c, w = setup(tmp_path, d)
    conversation(s, n=60)
    c.assign()
    c.follow_speakers(T0 + 60 * 20)
    conversation(s, first=60, n=6)
    c.assign()
    d2 = c.speakers.diarize = Diarizer(unit(0.1, 0.9, 0, 0), unit(0.95, 0.1, 0, 0))   # numbered the other way round
    c.follow_speakers(T0 + 66 * 20)
    assert d2.calls[0][0] > T0 + 10 * MIN
    lines = c.detail(1)["transcript"]
    assert lines[0]["speaker"] == "Speaker 1" and lines[60]["speaker"] == "Speaker 2"  # even lines are Sam's now
    assert len(c.detail(1)["speakers"]) == 2


def test_trouble_while_following_never_reaches_the_finished_conversation(tmp_path):
    def broken(start, end, audio_dir):
        raise RuntimeError("no kept audio")
    s, c, w = setup(tmp_path, broken)
    conversation(s)
    c.assign()
    c.follow_speakers(T0 + 30 * 20)
    got = c.detail(1)
    assert got["speakers"] == [] and got["speakers_error"] is None and got["transcript"][0]["speaker"] == "mic"
    c.speakers.diarize = Diarizer(JACK, SAM)
    c.tick(now=OVER)
    assert len(c.detail(1)["speakers"]) == 2


def test_live_voices_follow_their_lines_when_the_subject_changes(tmp_path):
    s, c, w = setup(tmp_path, Diarizer(JACK, SAM))
    conversation(s)
    c.assign()
    c.follow_speakers(T0 + 30 * 20)
    s.execute("""insert into conversations(stream, start_ts, end_ts, last_received, state, created_at)
                 select stream, start_ts+200, end_ts, last_received, 'open', 0 from conversations where id=1""")
    s.execute("update events set conversation_id=2 where ts >= ?", (T0 + 200,))
    assert c.detail(2)["speakers"] == []                      # not looked at yet
    c.follow_speakers(T0 + 30 * 20 + 1)
    assert len(c.detail(2)["speakers"]) == 2 and c.detail(2)["transcript"][0]["speaker"] == "Speaker 1"
    assert len(c.detail(1)["transcript"]) == 10 and c.detail(1)["transcript"][1]["speaker"] == "Speaker 2"
