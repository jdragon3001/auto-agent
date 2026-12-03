"""Project registry: what the user works on, who is involved, which chats and words signal it.

Lives in ~/.autoagent/projects.json so the user can edit it. `seed()` drafts it from recent
conversations with a stronger model; the context agent reads it to decide which project a
detection belongs to before searching for context.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from pydantic import BaseModel, Field

from autoagent.index import Index
from autoagent.redact import redact

PROJECTS_FILE = Path.home() / ".autoagent" / "projects.json"


class Project(BaseModel):
    name: str
    description: str = Field(description="One or two sentences: what it is and the user's role")
    aliases: list[str] = Field(default_factory=list, description="Other names/abbreviations used in chat")
    keywords: list[str] = Field(default_factory=list, description="Distinctive words that signal this project")
    people: list[str] = Field(default_factory=list, description="People involved, as named in chats")
    threads: list[str] = Field(default_factory=list, description="Chat names where it is discussed")


class ProjectList(BaseModel):
    projects: list[Project]


def load(path: Path = PROJECTS_FILE) -> list[Project]:
    if not path.exists():
        return []
    return ProjectList.model_validate_json(path.read_text()).projects


def save(projects: list[Project], path: Path = PROJECTS_FILE) -> None:
    path.write_text(ProjectList(projects=projects).model_dump_json(indent=2))
    path.chmod(0o600)


def find(name: str, projects: list[Project] | None = None) -> Project | None:
    projects = projects if projects is not None else load()
    n = name.lower().strip()
    for p in projects:
        if p.name.lower() == n or n in (a.lower() for a in p.aliases):
            return p
    return None


def match_scores(text: str, projects: list[Project] | None = None, people: list[str] = ()) -> list[dict]:
    """Cheap keyword/person/alias scoring of which projects a piece of text is about."""
    projects = projects if projects is not None else load()
    t = text.lower()
    out = []
    for p in projects:
        hits = [w for w in [p.name, *p.aliases, *p.keywords] if w and w.lower() in t]
        ppl = [x for x in p.people if any(x.lower().split()[0] == q.lower().split()[0] for q in people if q)]
        score = len(set(hits)) * 2 + len(ppl)
        if score:
            out.append({"project": p.name, "score": score, "matched": sorted(set(hits)) + ppl})
    return sorted(out, key=lambda x: -x["score"])


def activity(p: Project, ix: Index, days: float = 30, limit: int = 15) -> list[dict]:
    """Recent messages that mention the project (name, aliases, keywords)."""
    terms = " ".join([p.name, *p.aliases, *p.keywords[:6]])
    return ix.search(terms, since_days=days, limit=limit)


SEED_PROMPT = """You are building a registry of the projects, companies, and recurring efforts in
{owner}'s life from samples of their recent chats. "me" is {owner}.

Return every distinct project with real ongoing activity (businesses, products, clients,
side projects, school/work initiatives). Skip one-off logistics, family/social plans, and
spam. Merge duplicates (e.g. an app and the company that builds it only if they are the same
effort). For each: a short description of what it is and {owner}'s role, aliases and
abbreviations actually used in chat, 5-12 distinctive keywords that would signal a message is
about it, the people involved (names as they appear), and the chat names where it comes up.
Only use information present in the samples."""


def seed(ix: Index, owner: str = "Jack", days: float = 90, top_threads: int = 40, per_thread: int = 35,
         model: str = "claude-sonnet-5-5") -> list[Project]:
    """Draft a registry from the most active recent threads."""
    from autoagent.classifier import ClaudeCLIBackend  # CLI path; reuses the user's Claude login
    import subprocess

    since = time.time() - days * 86400
    with ix._lock:
        threads = ix.conn.execute(
            """select thread_id, thread_name, count(*) n from docs where ts>=? group by thread_id
               having n >= 10 order by n desc limit ?""", (since, top_threads)).fetchall()
    chunks = []
    for t in threads:
        msgs = ix.read_thread(t["thread_id"], before=per_thread, after=0)
        lines = [f"{m['speaker']}: {redact(m['text'])[:220]}" for m in msgs if m["text"] != "[attachment]"]
        chunks.append(f"### Chat: {t['thread_name']} ({t['n']} msgs in {int(days)}d)\n" + "\n".join(lines))
    prompt = "\n\n".join(chunks)
    schema = json.dumps(ProjectList.model_json_schema())
    cli = ClaudeCLIBackend(model)
    cmd = [cli.binary, "-p", "--model", model, "--tools", "", "--strict-mcp-config", "--setting-sources", "",
           "--no-session-persistence", "--output-format", "json",
           "--system-prompt", SEED_PROMPT.format(owner=owner), "--json-schema", schema]
    proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=600)
    data = json.loads(proc.stdout)
    if data.get("is_error") or not data.get("structured_output"):
        raise RuntimeError(f"seed failed: {str(data.get('result'))[:300]}")
    return ProjectList.model_validate(data["structured_output"]).projects
