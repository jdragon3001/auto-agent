"""Follow-ups with due dates, one commitment = one action, ideas by project and horizon, grounding context."""
import time
from datetime import datetime

from fastapi.testclient import TestClient

from autoagent import catalog
from autoagent.classifier import ClassifyResult, build_user_prompt
from autoagent.conversations import FRAME, ConversationAction, Conversations, NotesResult
from autoagent.index import Index
from autoagent.segmenting import Segmenter
from autoagent.server import create_app
from autoagent.speakers import Speakers
from autoagent.store import Store
from test_conversations import MIN, NoSplit, no_audio, talk
from test_ideas_and_mcp import H as MCP_H, call, tool

T0 = time.mktime((2026, 12, 11, 10, 0, 0, 0, 0, -1))   # Fri 2026-12-11
H = {"Authorization": "Bearer tok"}
PRACTICE = "Bakery & recipe app with Casey Lane"


def act(at, kind, summary, area="Personal", owner="me", quote="q", **kw):
    return ConversationAction(at=datetime.fromtimestamp(at).strftime("%H:%M:%S"), intent_type="commitment", owner=owner,
                              quote=quote, interpreted_intent=summary, ai_can_help="partially", action=kind,
                              action_summary=summary, area=area, tools_needed=[], agent_prompt="", urgency="this_week",
                              confidence=0.8, **kw)


class Seq:
    """Notes writer stand-in: each call returns the next scripted list of actions (or a function of the prompt)."""
    model = "scripted"

    def __init__(self, *rounds):
        self.rounds, self.calls, self.systems = list(rounds), [], []

    def factory(self, system, model):
        self.systems.append(system)
        return self

    def classify(self, prompt):
        self.calls.append(prompt)
        acts = self.rounds.pop(0) if self.rounds else []
        acts = acts(prompt) if callable(acts) else acts
        return ClassifyResult(NotesResult(title="t", kind="conversation", summary="s", notes="n", actions=acts), {}, 1, "scripted")


def world(tmp_path, *rounds):
    s = Store(tmp_path / "a.db")
    for area in ("Acorn", PRACTICE):
        catalog.decide(s, "area", area, "approved", "")
    w = Seq(*rounds)
    return s, Conversations(s, w.factory, Speakers(s, no_audio, tmp_path / "audio"), Segmenter(s, NoSplit)), w


def converse(s, c, start, first):
    """One 10-minute conversation starting at `start`, then let it be written."""
    end = talk(s, start, 10, first=first)
    c.tick(now=end + 11 * MIN)
    return end


# ---- 1-2. follow_up with an inferred due date, and the Due views ---------------------------

def test_follow_up_is_a_seeded_kind_even_in_an_old_catalog(tmp_path):
    s = Store(tmp_path / "a.db")
    catalog.seed(s)
    s.execute("delete from catalog where name='follow_up'")
    assert "- follow_up:" in catalog.prompt_block(s)


def test_notes_prompt_teaches_follow_up_vs_waiting_on_and_the_due_date():
    assert "follow_up" in FRAME and "waiting_on" in FRAME and "DUE DATES" in FRAME and "the day the line was said" in FRAME


def test_a_follow_up_keeps_its_due_date_and_a_bad_date_is_dropped(tmp_path):
    good = act(T0 + MIN, "follow_up", "Check in on Riley's outreach", owner="Riley", due="2026-12-17")
    bad = act(T0 + 2 * MIN, "follow_up", "Check in on the vendor", due="next week")
    s, c, w = world(tmp_path, [good, bad])
    converse(s, c, T0, 0)
    t = {x["title"]: x for x in s.list_tasks("open")}
    assert t["Check in on Riley's outreach"]["due"] == "2026-12-17" and t["Check in on Riley's outreach"]["action"] == "follow_up"
    assert t["Check in on the vendor"]["due"] is None


def test_due_today_overdue_upcoming_and_editing_the_date(tmp_path):
    s, c, w = world(tmp_path, [act(T0 + MIN, "follow_up", "Riley outreach", due="2026-12-17"),
                               act(T0 + 2 * MIN, "follow_up", "Old thing", due="2026-12-09"),
                               act(T0 + 3 * MIN, "todo", "Later thing", due="2026-12-30"),
                               act(T0 + 4 * MIN, "todo", "No date")])
    converse(s, c, T0, 0)
    api = TestClient(create_app(s, "tok"))
    ids = {t["title"]: t["id"] for t in api.get("/api/tasks", headers=H).json()}
    due = api.get("/api/tasks/due", params={"today": "2026-12-17"}, headers=H).json()
    assert [t["title"] for t in due["due_today"]] == ["Riley outreach"] and [t["title"] for t in due["overdue"]] == ["Old thing"]
    up = api.get("/api/tasks/upcoming", params={"today": "2026-12-11", "days": 30}, headers=H).json()
    assert [t["title"] for t in up] == ["Riley outreach", "Later thing"]
    assert [t["title"] for t in api.get("/api/tasks/upcoming", params={"today": "2026-12-11", "days": 5}, headers=H).json()] == []
    assert api.get("/api/tasks/due", params={"today": "soon"}, headers=H).status_code == 422
    # edit, reject nonsense, clear
    assert api.post(f"/api/tasks/{ids['Riley outreach']}", headers=H, json={"due": "2026-12-20"}).status_code == 200
    assert api.post(f"/api/tasks/{ids['Riley outreach']}", headers=H, json={"due": "soon"}).status_code == 422
    assert api.post(f"/api/tasks/{ids['Riley outreach']}", headers=H, json={"due": "2026-02-30"}).status_code == 422
    assert api.post(f"/api/tasks/{ids['No date']}", headers=H, json={"due": "2026-12-17"}).status_code == 200
    due = api.get("/api/tasks/due", params={"today": "2026-12-17"}, headers=H).json()
    assert [t["title"] for t in due["due_today"]] == ["No date"]
    assert api.post(f"/api/tasks/{ids['No date']}", headers=H, json={"due": None}).status_code == 200
    # completing takes it out of Due; a status change alone leaves other dates alone
    api.post(f"/api/tasks/{ids['Old thing']}", headers=H, json={"status": "done"})
    due = api.get("/api/tasks/due", params={"today": "2026-12-17"}, headers=H).json()
    assert due["overdue"] == [] and due["due_today"] == []
    assert next(t for t in api.get("/api/tasks", headers=H).json() if t["id"] == ids["Riley outreach"])["due"] == "2026-12-20"


# ---- 3. one commitment makes one action ----------------------------------------------------

def tnum(prompt, needle):
    line = next(ln.lstrip("- ") for ln in prompt.splitlines() if needle in ln and ln.lstrip("- ").startswith("[T"))
    return int(line[2:line.index("]")])


def test_one_commitment_makes_one_action_and_keeps_both_quotes(tmp_path):
    first = [act(T0 + MIN, "todo", "Change the Acorn payment card off 1234", area="Acorn", quote="change the payment card off 1234")]
    second = lambda p: [act(T0 + 3600 + MIN, "waiting_on", "Riley will switch the Acorn card to his own today", area="Acorn",
                            owner="Riley", quote="I'll switch it to my card today", same_as=tnum(p, "1234"))]
    s, c, w = world(tmp_path, first, second)
    converse(s, c, T0, 0)
    converse(s, c, T0 + 3600, 100)
    (t,) = s.list_tasks("open")
    assert t["action"] == "waiting_on" and t["owner"] == "Riley"             # the more specific kind wins
    assert [q["quote"] for q in t["quotes"]] == ["change the payment card off 1234", "I'll switch it to my card today"]
    assert s.list_detections(untasked=True) == []                              # the merged line is not an orphan


def test_a_todo_does_not_replace_a_more_specific_kind(tmp_path):
    first = [act(T0 + MIN, "waiting_on", "Riley sends the invoice", owner="Riley")]
    second = lambda p: [act(T0 + 3600 + MIN, "todo", "Get the invoice from Riley", same_as=tnum(p, "invoice"))]
    s, c, w = world(tmp_path, first, second)
    converse(s, c, T0, 0)
    converse(s, c, T0 + 3600, 100)
    (t,) = s.list_tasks("open")
    assert t["action"] == "waiting_on" and t["owner"] == "Riley" and len(t["quotes"]) == 2


def test_distinct_actions_stay_distinct_and_bad_merges_are_refused(tmp_path):
    first = [act(T0 + i, "todo", f"Distinct thing number {i}", area="Acorn") for i in range(20)]
    second = lambda p: [act(T0 + 3600 + MIN, "todo", "Different area same words", area="Beacon", same_as=tnum(p, "number 0")),
                        act(T0 + 3600 + 2 * MIN, "todo", "Points at nothing", area="Acorn", same_as=9999)]
    s, c, w = world(tmp_path, first, second)
    converse(s, c, T0, 0)
    assert len(s.list_tasks("open")) == 20
    converse(s, c, T0 + 3600, 100)
    assert len(s.list_tasks("open")) == 22
    assert all(len(t["quotes"]) == 1 for t in s.list_tasks("open"))


def test_an_old_action_is_not_merged_into(tmp_path):
    s, c, w = world(tmp_path, [act(T0 + MIN, "todo", "Renew the domain")],
                    [act(T0 + 9 * 86400 + MIN, "todo", "Renew the domain", same_as=1)])
    converse(s, c, T0, 0)
    converse(s, c, T0 + 9 * 86400, 100)                       # 9 days later: outside the 7-day window
    assert len(s.list_tasks("open")) == 2


def test_the_list_the_writer_sees_names_each_open_action_by_number(tmp_path):
    s, c, w = world(tmp_path, [act(T0 + MIN, "todo", "Renew the domain", area="Acorn")], [])
    converse(s, c, T0, 0)
    converse(s, c, T0 + 3 * 86400, 100)                       # days later: still inside the 7 days
    assert "[T1] Renew the domain (todo; owner: me; Acorn)" in w.calls[-1] and "same_as" in FRAME


# ---- 4. ideas by project, Soon and Future, New products apart ------------------------------

def idea(at, summary, area, horizon):
    a = act(at, "idea", summary, area=area, horizon=horizon)
    a.intent_type = "idea"
    return a


def test_ideas_group_by_project_soon_future_and_new_products(tmp_path):
    s, c, w = world(tmp_path, [idea(T0 + 1, "Beacon: dark mode", "Beacon", "short_term"),
                               idea(T0 + 2, "Comet: SOC2 export", "Comet", "long_term"),
                               idea(T0 + 3, "Comet: audit log", "Comet", "mid_term"),
                               idea(T0 + 4, "Fridge app that tracks leftovers", "New product", "long_term"),
                               idea(T0 + 5, "Beacon: no horizon yet", "Beacon", None),
                               act(T0 + 6, "todo", "Not an idea", area="Comet")])
    converse(s, c, T0, 0)
    g = TestClient(create_app(s, "tok")).get("/api/actions/ideas", headers=H).json()
    proj = {p["area"]: p for p in g["projects"]}
    assert [t["title"] for t in proj["Beacon"]["soon"]] == ["Beacon: no horizon yet", "Beacon: dark mode"] \
        or sorted(t["title"] for t in proj["Beacon"]["soon"]) == ["Beacon: dark mode", "Beacon: no horizon yet"]
    assert proj["Beacon"]["future"] == []
    assert sorted(t["title"] for t in proj["Comet"]["future"]) == ["Comet: SOC2 export", "Comet: audit log"]
    assert [t["title"] for t in g["new_products"]] == ["Fridge app that tracks leftovers"] and "New product" not in proj
    assert g["counts"] == {"total": 5, "soon": 2, "future": 2, "new_products": 1}
    assert len([t for t in s.list_tasks("open") if t["action"] == "idea"]) == g["counts"]["total"]    # nothing lost


# ---- context ----------------------------------------------------------------------------------

def test_with_no_context_the_prompts_are_unchanged(tmp_path):
    s = Store(tmp_path / "a.db")
    base = catalog.prompt_block(s)
    catalog.set_context(s, "about", "")
    catalog.set_context(s, "Acorn", "   ")
    assert catalog.prompt_block(s) == base and "ABOUT" not in base and catalog.context_text(s) == ""


def test_context_reaches_the_notes_prompt_and_the_live_classifier(tmp_path):
    s, c, w = world(tmp_path, [])
    catalog.seed(s)
    api = TestClient(create_app(s, "tok"))
    r = api.post("/api/context", headers=H, json={"about": "Jack is a music teacher", "areas": {
        PRACTICE: "bakery Jack is launching in Springfield, partner is Nora"}})
    assert r.status_code == 200
    got = api.get("/api/context", headers=H).json()
    assert got["about"] == "Jack is a music teacher" and got["areas"][PRACTICE].startswith("bakery")
    assert got["areas"]["Acorn"] == "" and got["caps"]["about"] > 0
    converse(s, c, T0, 0)
    p = w.calls[-1]
    assert "Jack is a music teacher" in p and p.index("partner is Nora") > p.index(f"- {PRACTICE}:")
    live = build_user_prompt("x", "imessage", [], [{"ts": T0, "speaker": "Nora", "text": "logo by Monday"}], [],
                             catalog=catalog.prompt_block(s))
    assert "Jack is a music teacher" in live and "partner is Nora" in live


def test_context_is_capped_and_only_known_areas_accepted(tmp_path):
    s = Store(tmp_path / "a.db")
    catalog.seed(s)
    catalog.decide(s, "area", "Acorn", "approved", "")
    api = TestClient(create_app(s, "tok"))
    cap = api.get("/api/context", headers=H).json()["caps"]
    assert api.post("/api/context", headers=H, json={"about": "x" * (cap["about"] + 1)}).status_code == 422
    assert api.post("/api/context", headers=H, json={"areas": {"Acorn": "x" * (cap["area"] + 1)}}).status_code == 422
    assert api.post("/api/context", headers=H, json={"areas": {"No such area": "hi"}}).status_code == 404
    api.post("/api/context", headers=H, json={"areas": {"Acorn": "keep"}})
    api.post("/api/context", headers=H, json={"areas": {"Acorn": ""}})               # empty clears
    assert api.get("/api/context", headers=H).json()["areas"]["Acorn"] == ""
    catalog.set_context(s, "about", "y" * 99999)                                       # a stored overlong value is clamped in prompts
    assert len(catalog.prompt_block(s)) < 20000


def test_mcp_instructions_carry_the_context_and_list_actions_carries_due_dates(tmp_path):
    s, c, w = world(tmp_path, [act(T0 + MIN, "follow_up", "Riley outreach", due="2026-12-17"), act(T0 + 2 * MIN, "todo", "No date")])
    converse(s, c, T0, 0)
    app = create_app(s, "tok", audio_root=tmp_path / "audio", index=Index(tmp_path / "index.db"))
    hdr = {**MCP_H, "Authorization": "Bearer tok"}
    with TestClient(app) as client:
        init = lambda: call(client, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                                  "clientInfo": {"name": "t", "version": "0"}})["instructions"]
        base = init()
        assert "ABOUT JACK" not in base
        TestClient(app).post("/api/context", headers=H, json={"about": "Jack is a music teacher", "areas": {"Acorn": "doc product"}})
        withc = init()
        assert withc.startswith(base) and "Jack is a music teacher" in withc and "- Acorn: doc product" in withc
        rows = tool(client, "list_actions")
        assert {r["summary"]: r["due"] for r in rows} == {"Riley outreach": "2026-12-17", "No date": None}
        assert [r["summary"] for r in tool(client, "list_actions", due_by="2026-12-17")] == ["Riley outreach"]
        assert tool(client, "list_actions", due_by="2026-12-16") == []
        assert len(rows[0]["quotes"]) == 1
    assert hdr  # same headers helper as test_ideas_and_mcp
