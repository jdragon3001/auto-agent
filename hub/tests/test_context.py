import json
import time

import pytest

from autoagent import projects as P
from autoagent.context import BRIEFS_SCHEMA, ContextWorker, brief_for, build_task, window_for
from autoagent.index import Index, fts_query
from autoagent.models import Detection, Event
from autoagent.store import Store


def ev(i, text, thread="imessage:g", speaker="Alex", ts=None):
    return Event(source="imessage", external_id=f"x{i}", thread_id=thread, thread_name="Alex, Sam",
                 speaker=speaker, text=text, ts=ts or 1_700_000_000 + i * 60)


@pytest.fixture
def world(tmp_path):
    s = Store(tmp_path / "s.db")
    ix = Index(tmp_path / "i.db")
    s.add_events([
        ev(1, "Hoping harold can get me a better data index for their dads lab"),
        ev(2, "the sawmill said no given some regulation stuff"),
        ev(3, "Getting on call friday with harold", speaker="me"),
        ev(4, "lets grab dinner", thread="imessage:other"),
    ])
    ix.sync_from_store(s)
    return s, ix


def test_fts_query_is_injection_safe(world):
    _, ix = world
    assert fts_query("   ") is None
    for nasty in ['steel" OR 1=1 --', 'NEAR(a b)', '*', 'col:harold', '"unterminated', "); drop table docs; --"]:
        ix.search(nasty)  # must not raise
    assert ix.stats()["docs"] == 4


def test_search_and_or_fallback(world):
    _, ix = world
    assert ix.search("harold lab")[0]["text"].lower().count("harold") == 1
    assert ix.search("harold zebra")  # AND fails -> OR finds harold
    assert ix.search("dinner", thread_id="imessage:g") == []


def test_sync_is_incremental_and_idempotent(world):
    s, ix = world
    assert ix.sync_from_store(s) == 0
    s.add_events([ev(5, "new message about orbit demo")])
    assert ix.sync_from_store(s) == 1
    assert ix.stats()["docs"] == 5


def test_read_thread_around(world):
    _, ix = world
    msgs = ix.read_thread("imessage:g", around_ts=1_700_000_000 + 2 * 60, before=1, after=1)
    assert [m["text"][:5] for m in msgs] == ["the s", "Getti"]


def test_find_person_fuzzy_from_mentions(world):
    from autoagent.contacts import ContactBook

    s, ix = world
    s.add_events([ev(10, "harold sent the pdf"), ev(11, "ask harold again")])
    ix.sync_from_store(s)
    found = ix.find_person("Parold", contacts=ContactBook({"5550100": "Priya Shah"}))
    assert found[0]["name"].lower() == "harold"  # beats the weaker contact match


def test_project_match_scores():
    ps = [P.Project(name="Data licensing", description="", aliases=["data thing"], keywords=["sawmill", "labs"], people=["Harold"]),
          P.Project(name="Orbit", description="", keywords=["process mapping"])]
    top = P.match_scores("call the sawmill about labs", ps, people=["Harold Brown"])
    assert top[0]["project"] == "Data licensing" and top[0]["score"] >= 5


def test_projects_roundtrip(tmp_path):
    f = tmp_path / "p.json"
    P.save([P.Project(name="Orbit", description="d", aliases=["cosmo"])], f)
    assert P.find("cosmo", P.load(f)).name == "Orbit"


def _detect(s):
    with s._lock, s.conn:
        s.conn.executescript(BRIEFS_SCHEMA)
    rows = s.pending_events("imessage:g", 10)
    run = s.start_run("imessage:g", [r["id"] for r in rows], "m", "b")
    d = Detection(event_ref=2, intent_type="curiosity", owner="Alex", quote="some regulation stuff",
                  interpreted_intent="what regulation?", ai_can_help="fully", action="web_research", action_summary="Look up the regulation",
                  tools_needed=["web_search"], agent_prompt="find regs", urgency="today", confidence=0.8)
    s.finish_run(run, [r["id"] for r in rows], [(rows[1]["id"], d)], {}, 1)
    return s.list_detections()[0]["id"]


class FakeRunner:
    def __init__(self, fail=False, verdict="actionable"):
        self.fail, self.tasks, self.verdict = fail, [], verdict

    def run(self, task):
        self.tasks.append(task)
        if self.fail:
            return {"error": "boom", "latency_ms": 1}
        return {"latency_ms": 5, "cost_usd": 0.01, "brief": {"verdict": self.verdict, "project": "Data licensing", "summary": "s", "resolved_intent": "ri", "key_facts": [{"fact": "f", "source": "s"}]}}


def test_window_marks_flagged_item(world):
    s, _ = world
    det_id = _detect(s)
    from autoagent.context import detection_row

    w = window_for(s, detection_row(s, det_id))
    assert [m["flagged"] for m in w].count(True) == 1
    assert next(m for m in w if m["flagged"])["text"].startswith("the sawmill")


def test_task_redacts_and_marks(world):
    s, _ = world
    from autoagent.context import detection_row

    det = detection_row(s, _detect(s))
    task = build_task(det, [{"ts": 1, "speaker": "x", "text": "pw is Zebra-Kite42", "flagged": False},
                            {"ts": 2, "speaker": "y", "text": "flag me", "flagged": True}])
    assert "Zebra-Kite42" not in task and ">> " in task and "thread_id: imessage:g" in task


def test_brief_stored_and_retry_limited(world):
    s, ix = world
    det_id = _detect(s)
    brief_for(s, FakeRunner(fail=True), det_id)
    row = s.query("select status, attempts from briefs where detection_id=?", (det_id,))[0]
    assert (row["status"], row["attempts"]) == ("error", 1)
    w = ContextWorker(s, FakeRunner(fail=True), ix, since_ts=0)
    assert det_id in w.todo()  # one retry allowed
    brief_for(s, FakeRunner(fail=True), det_id)
    assert det_id not in w.todo()  # gave up after 2
    brief_for(s, FakeRunner(), det_id)
    row = s.query("select status, data from briefs where detection_id=?", (det_id,))[0]
    assert row["status"] == "done" and json.loads(row["data"])["project"] == "Data licensing"


def test_worker_only_briefs_new_confident_detections(world):
    s, ix = world
    det_id = _detect(s)
    assert det_id not in ContextWorker(s, FakeRunner(), ix, since_ts=time.time() + 10).todo()
    w = ContextWorker(s, FakeRunner(), ix, since_ts=0, interval=0.05)
    w.start()
    time.sleep(0.5)
    w.stop.set()
    assert s.query("select status from briefs where detection_id=?", (det_id,))[0]["status"] == "done"


def test_mcp_tools_server_lists_tools(world, tmp_path):
    import anyio
    from autoagent.mcp_tools import build_server

    _, ix = world
    srv = build_server(ix, tmp_path / "none.json")
    names = {t.name for t in anyio.run(srv.list_tools)}
    assert names == {"search_messages", "read_thread", "find_person", "list_projects", "get_project"}


def test_fallback_model_used_when_primary_fails(world):
    s, _ = world
    det_id = _detect(s)
    primary, backup = FakeRunner(fail=True), FakeRunner()
    primary.model, backup.model = "haiku", "sonnet"
    res = brief_for(s, primary, det_id, fallback=backup)
    assert res["model"] == "sonnet" and res["fallback_from"]["error"] == "boom"
    assert s.query("select status from briefs where detection_id=?", (det_id,))[0]["status"] == "done"


def test_already_done_verdict_closes_task_and_outcome_is_searchable(world):
    s, ix = world
    det_id = _detect(s)
    brief_for(s, FakeRunner(verdict="already_done"), det_id)
    t = s.query("select status, resolved_by from tasks where detection_id=?", (det_id,))[0]
    assert (t["status"], t["resolved_by"]) == ("done", "context_agent")
    ix.sync_from_store(s)
    assert any(r["source"] == "task" for r in ix.search("ri"))


def test_not_actionable_verdict_dismisses_task(world):
    s, _ = world
    det_id = _detect(s)
    brief_for(s, FakeRunner(verdict="not_actionable"), det_id)
    assert s.query("select status from tasks where detection_id=?", (det_id,))[0]["status"] == "dismissed"


def test_an_action_from_a_whole_conversation_is_not_waved_off_as_chatter(world):
    s, _ = world
    det_id = _detect(s)
    s.execute("update tasks set conversation_id=7 where detection_id=?", (det_id,))
    brief_for(s, FakeRunner(verdict="not_actionable"), det_id)
    assert s.query("select status from tasks where detection_id=?", (det_id,))[0]["status"] == "open"
