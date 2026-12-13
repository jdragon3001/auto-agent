"""The catalog: the kinds of action Jack wants the AI to use, and the areas of his life.

Both are lists the AI is shown while it reads. It picks from them when one fits and may name a new
one when none does; a new name lands here as "proposed" and waits for Jack to approve or turn it
down on the dashboard. Approved names are offered from then on; turned-down ones are listed as
names not to use.

Areas start from the project registry (projects.json) plus Personal, and each carries a short
description so the AI knows in the background what that part of Jack's life is about.
"""

from __future__ import annotations

import time

from autoagent import projects as P
from autoagent.store import Store

ACTION, AREA = "action", "area"

SEED_ACTIONS = {
    "research": "Look something up or dig into a question and report back.",
    "todo": "Something Jack has to do himself.",
    "reminder": "Remind Jack of something at a time or moment.",
    "calendar_hold": "Put a meeting, call or event on the calendar.",
    "shopping_list": "Something to buy or restock.",
    "gift_idea": "An idea for a present for someone.",
    "waiting_on": "Someone else owes Jack something; track it and nudge if it doesn't come.",
    "follow_up": "Someone (Jack or another person) said they'll start or do something later; check back on its due date. "
                 "Not waiting_on, which is a thing someone owes Jack.",
    "draft_message": "Draft a text, email or post for Jack to send.",
    "idea": "An idea for something to build, add or try in one of Jack's products, or for a new product.",
}
PERSONAL = ("Personal", "Jack's own life: family, friends, home, health, money, errands, gifts.")
NEW_PRODUCT = ("New product", "Ideas for a product or app that doesn't exist yet.")
DESCRIPTION_CHARS = 400


def seed(store: Store) -> None:
    """Make sure the built-in action kinds, Personal and New product exist (a kind added in a later version reaches an
    existing catalog; one Jack turned down stays turned down). The first time, add every registered project too."""
    now = time.time()
    first = not store.query("select 1 from catalog limit 1")
    rows = [(ACTION, n, d, "approved", now) for n, d in SEED_ACTIONS.items()]
    rows += [(AREA, *PERSONAL, "approved", now), (AREA, *NEW_PRODUCT, "approved", now)]
    if first:
        rows += [(AREA, p.name, p.description[:DESCRIPTION_CHARS], "approved", now) for p in P.load()]
    with store._lock, store.conn:
        store.conn.executemany("insert or ignore into catalog(type, name, description, status, created_at) values(?,?,?,?,?)", rows)


def entries(store: Store, type_: str | None = None) -> list[dict]:
    sql, args = "select * from catalog", ()
    if type_:
        sql, args = sql + " where type=?", (type_,)
    return [dict(r) for r in store.query(sql + " order by type, status, name", args)]


def propose(store: Store, type_: str, name: str, description: str = "") -> None:
    """A name the AI used that isn't in the catalog yet: kept as proposed until Jack decides."""
    if not name or name == "none":
        return
    store.execute("insert or ignore into catalog(type, name, description, status, created_at) values(?,?,?,'proposed',?)",
                  (type_, name, description[:DESCRIPTION_CHARS], time.time()))


def decide(store: Store, type_: str, name: str, status: str, description: str | None = None) -> None:
    store.execute("""insert into catalog(type, name, description, status, created_at) values(?,?,?,?,?)
                     on conflict(type, name) do update set status=excluded.status,
                     description=coalesce(?, catalog.description)""",
                  (type_, name, (description or "")[:DESCRIPTION_CHARS], status, time.time(), description))


# --- what Jack tells the AI about himself and each area (stored in settings; refresh_areas never touches it) ---

ABOUT_CAP, AREA_CAP = 2000, 1000
_CTX = "context."


def get_context(store: Store, scope: str) -> str:
    """scope: 'about' for the general context, else an area name."""
    return store.setting(_CTX + ("about" if scope == "about" else "area." + scope), "").strip()


def set_context(store: Store, scope: str, text: str) -> None:
    store.set_setting(_CTX + ("about" if scope == "about" else "area." + scope), text.strip())


def context_text(store: Store) -> str:
    """The general context and every area's, for prompts that don't list the areas themselves (MCP). '' when none."""
    about = get_context(store, "about")
    out = [f"ABOUT JACK:\n{about[:ABOUT_CAP]}"] if about else []
    per = [f"- {r['name']}: {get_context(store, r['name'])[:AREA_CAP]}" for r in entries(store, AREA)
           if r["status"] != "rejected" and get_context(store, r["name"])]
    return "\n\n".join(out + (["CONTEXT PER AREA:\n" + "\n".join(per)] if per else []))


def prompt_block(store: Store) -> str:
    """What the AI is told about the catalog, ahead of the text it reads."""
    seed(store)
    rows = entries(store)
    pick = lambda t, s: [r for r in rows if r["type"] == t and r["status"] == s]  # noqa: E731
    out = ["ACTION KINDS (use the one that fits; if none does, name a new general kind and Jack will review it):"]
    out += [f"- {r['name']}: {r['description']}" for r in pick(ACTION, "approved")]
    if no := pick(ACTION, "rejected"):
        out.append("Jack turned these kinds down; don't use them: " + ", ".join(r["name"] for r in no))
    if maybe := pick(ACTION, "proposed"):
        out.append("Proposed, not yet reviewed (usable): " + ", ".join(r["name"] for r in maybe))
    out.append("\nAREAS of Jack's life (set area to the one this belongs to):")
    for r in pick(AREA, "approved") + pick(AREA, "proposed"):
        out.append(f"- {r['name']}: {r['description']}")
        if ctx := get_context(store, r["name"]):
            out.append("  What Jack says about it: " + " ".join(ctx[:AREA_CAP].split()))
    if about := get_context(store, "about"):
        out.insert(0, f"ABOUT JACK (background he gave you, to read everything below in light of):\n{about[:ABOUT_CAP]}\n")
    return "\n".join(out)


# --- refreshing areas from Jack's connected accounts ------------------------------------------

from pydantic import BaseModel, Field  # noqa: E402


class Area(BaseModel):
    name: str = Field(description="Short name; reuse the exact existing name when it is the same area")
    description: str = Field(description=f"At most {DESCRIPTION_CHARS} characters: what it is, Jack's role, who is "
                                         "involved and what is going on right now")


class AreaList(BaseModel):
    areas: list[Area]


REFRESH_TOOLS = ["ToolSearch"] + [f"mcp__claude_ai_Switchboard__{t}" for t in (
    "list_accounts", "gmail_search", "gmail_read_thread", "calendar_list_events", "drive_search",
    "slack_search", "slack_read_channel", "notion_search", "linear_search_issues")]

REFRESH_PROMPT = """You keep a short background brief on each area of {owner}'s life, so an assistant reading his
conversations knows what each project is and what is happening in it right now. Use the connected accounts
(list_accounts first; search mail, calendar, Drive, Slack, Notion and Linear across them) to see what each
area is about in the last few weeks. Read only; never send, create or change anything.

Current areas:
{current}

Return every current area with a fresh description, plus any clearly active project the accounts show that
is missing (not one-off errands or newsletters). Keep each description to {chars} characters: what it is,
{owner}'s role, the people involved, and what is going on now. Plain facts only, no speculation."""


def refresh_areas(store: Store, model: str = "claude-sonnet-5-5", timeout: int = 1800) -> list[Area]:
    """Ask Claude, with Jack's connectors, for a fresh brief on every area. Existing areas get the new
    description; new ones are proposed for Jack to approve."""
    import json
    import shutil
    import subprocess

    from autoagent.classifier import OWNER_NAME

    seed(store)
    current = "\n".join(f"- {r['name']}: {r['description']}" for r in entries(store, AREA) if r["status"] != "rejected")
    cmd = [shutil.which("claude") or "claude", "-p", "--model", model, "--no-session-persistence",
           "--output-format", "json", "--allowedTools", *REFRESH_TOOLS, "--disallowedTools", "Bash", "Edit", "Write",
           "--append-system-prompt", REFRESH_PROMPT.format(owner=OWNER_NAME, current=current, chars=DESCRIPTION_CHARS),
           "--json-schema", json.dumps(AreaList.model_json_schema())]
    proc = subprocess.run(cmd, input="Refresh the area briefs now.", capture_output=True, text=True, timeout=timeout)
    data = json.loads(proc.stdout)
    if data.get("is_error") or not data.get("structured_output"):
        raise RuntimeError(f"area refresh failed: {str(data.get('result'))[:300]}")
    areas = AreaList.model_validate(data["structured_output"]).areas
    known = {r["name"]: r["status"] for r in entries(store, AREA)}
    for a in areas:
        if a.name in known:
            decide(store, AREA, a.name, known[a.name], a.description)
        else:
            propose(store, AREA, a.name, a.description)
    return areas
