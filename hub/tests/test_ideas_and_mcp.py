"""Ideas are one more kind of action, tagged with a product, a horizon and an effort; assistants read everything
through the hub's MCP endpoint."""
import asyncio
import json

from fastapi.testclient import TestClient

from autoagent import catalog, mcp_tools
from autoagent.index import Index
from autoagent.server import create_app
from test_conversation_actions import T0, act, setup
from test_conversations import MIN, talk

H = {"Authorization": "Bearer tok", "Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


def idea(at, summary, area, horizon, effort):
    a = act(at, "idea", summary, area=area)
    a.intent_type, a.horizon, a.effort = "idea", horizon, effort
    return a


def conversation_with_ideas(tmp_path):
    s, c, _ = setup(tmp_path, actions=[
        idea(T0 + 2 * MIN, "Add a 'message whole team' button to the Beacon roster", "Beacon", "short_term", "low"),
        idea(T0 + 4 * MIN, "Build an app that turns voice memos into recipes", "New product", "mid_term", "medium"),
        act(T0 + 6 * MIN, "shopping_list", "Buy coffee filters"),
    ])
    end = talk(s, T0, 10)
    c.tick(now=end + 11 * MIN)
    return s


def test_an_idea_keeps_its_product_horizon_and_effort(tmp_path):
    s = conversation_with_ideas(tmp_path)
    tasks = {t["action_summary"]: t for t in s.list_tasks("open")}
    roster = tasks["Add a 'message whole team' button to the Beacon roster"]
    assert roster["action"] == "idea" and roster["area"] == "Beacon"
    assert (roster["det_data"]["horizon"], roster["det_data"]["effort"]) == ("short_term", "low")
    assert tasks["Build an app that turns voice memos into recipes"]["area"] == "New product"
    assert tasks["Buy coffee filters"]["det_data"]["horizon"] is None    # only ideas carry a horizon


def test_an_existing_catalog_gains_idea_and_new_product_but_keeps_what_jack_turned_down(tmp_path):
    s, _, _ = setup(tmp_path)
    s.execute("insert into catalog(type, name, description, status, created_at) values('action','todo','','approved',0)")
    catalog.decide(s, "area", "New product", "rejected")
    block = catalog.prompt_block(s)
    status = {(r["type"], r["name"]): r["status"] for r in catalog.entries(s)}
    assert status[("action", "idea")] == "approved" and "- idea:" in block
    assert status[("area", "New product")] == "rejected"


def call(client, method, params=None, id_=1):
    r = client.post("/mcp", headers=H, json={"jsonrpc": "2.0", "id": id_, "method": method, "params": params or {}})
    assert r.status_code == 200, r.text
    return r.json()["result"]


def tool(client, name, **args):
    res = call(client, "tools/call", {"name": name, "arguments": args})
    assert not res.get("isError"), res
    return json.loads(res["content"][0]["text"])


def test_assistants_read_conversations_actions_and_ideas_over_mcp(tmp_path):
    s = conversation_with_ideas(tmp_path)
    app = create_app(s, "tok", audio_root=tmp_path / "audio", index=Index(tmp_path / "index.db"))
    with TestClient(app) as client:
        assert client.post("/mcp", headers={**H, "Authorization": "Bearer nope"},
                           json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).status_code == 401
        assert client.post("/mcp", headers={k: v for k, v in H.items() if k != "Authorization"},
                           json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).status_code == 401
        call(client, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                    "clientInfo": {"name": "test", "version": "0"}})
        names = {t["name"] for t in call(client, "tools/list")["tools"]}
        assert {"search_messages", "read_thread", "list_conversations", "get_conversation", "list_actions",
                "list_topics"} <= names

        ideas = tool(client, "list_actions", kind="idea")
        assert {(i["area"], i["horizon"], i["effort"]) for i in ideas} == {
            ("Beacon", "short_term", "low"), ("New product", "mid_term", "medium")}
        assert [i["summary"] for i in tool(client, "list_actions", kind="idea", area="beacon")] == [
            "Add a 'message whole team' button to the Beacon roster"]
        assert len(tool(client, "list_actions")) == 3

        convs = tool(client, "list_conversations", days=36500)
        assert len(convs) == 1 and convs[0]["actions"] == 3
        assert tool(client, "list_conversations", days=36500, query="no such words") == []
        full = tool(client, "get_conversation", conversation_id=convs[0]["id"], max_lines=5)
        assert len(full["transcript"]) == 5 and full["transcript_lines_total"] == 20
        assert "camp app" in full["transcript"][0] and {a["kind"] for a in full["actions"]} == {"idea", "shopping_list"}
        assert "error" in tool(client, "get_conversation", conversation_id=999)

        hits = tool(client, "search_messages", query="camp app")   # the index catches up with the hub first
        assert hits and hits[0]["thread_id"] == s.query("select thread_id from events limit 1")[0][0]


def test_the_context_agent_still_sees_only_the_history_tools(tmp_path):
    server = mcp_tools.build_server(Index(tmp_path / "index.db"))
    names = {t.name for t in asyncio.run(server.list_tools())}
    assert names == {"search_messages", "read_thread", "find_person", "list_projects", "get_project"}


def test_the_dashboard_api_is_unchanged_when_mcp_is_mounted(tmp_path):
    s = conversation_with_ideas(tmp_path)
    with TestClient(create_app(s, "tok", audio_root=tmp_path / "audio", index=Index(tmp_path / "index.db"))) as client:
        assert len(client.get("/api/tasks", headers={"Authorization": "Bearer tok"}).json()) == 3
        assert client.get("/api/tasks").status_code == 401
