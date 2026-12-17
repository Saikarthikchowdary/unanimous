"""The meeting notes analyzer.

    parse -> analyze_segment (one per part of the transcript, in parallel) -> gather -> summarize
          -> critique <-> revise (at most wf_max_revisions times) -> save

What the code checks, so it does not depend on the model behaving:
* WHO SAID IT: every decision, action item and statement carries a quote, and the quote must be
  found in that speaker's own lines. A quote found under someone else is given to the right
  person; a quote found nowhere is dropped and reported.
* OWNERS THAT CHANGE: when the same action comes back with another owner, the last owner is kept
  and the earlier ones are listed (owner_history), with the turn where it changed.
* NO DATE: "I'll sort that" without a date keeps due = null and says "no date was given".
* NOTHING TWICE: the meeting id is a hash of the transcript, commitment ids come from the meeting
  and the item, and task ids from the commitment. Running the same transcript again changes
  nothing; replays are previews unless apply=true.
* FOLLOWED UNTIL CLOSED: an action that comes back in a later meeting of the same series is the
  same commitment (seen in both); someone saying it is done, or the user completing the task,
  closes it.
"""

import hashlib
import json
import operator
import re
from datetime import datetime, time as dtime
from pathlib import PurePosixPath
from typing import Annotated, TypedDict
from zoneinfo import ZoneInfo

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, Send

from assistant.services.errors import InvalidInput, NotFound
from assistant.timephrases import parse_phrase
from assistant.workflows.common import (Deps, ask_json, contains_quote, need, normalize, overlap, part_result,
                                        settle_parts)

MAX_TRANSCRIPT = 2_000_000
OVERLAP_TURNS = 3
HEADER_KEYS = {"title", "date", "attendees", "participants", "present", "meeting", "subject", "time", "location",
               "agenda", "recorded", "duration", "series", "when", "attendance"}
_TS = r"\(?\[?\d{1,2}:\d{2}(?::\d{2})?(?:\.\d+)?\]?\)?"
_TURN = re.compile(rf"^\s*(?:{_TS}\s*[-–|]?\s*)?(?:\*\*|__)?(?P<speaker>[A-Za-zऀ-ॿ][\w .'\-ऀ-ॿ]{{0,40}}?)"
                   rf"(?:\*\*|__)?\s*(?:{_TS})?\s*(?:\*\*|__)?\s*[:：]\s*(?:\*\*|__)?\s*(?P<text>.*)$")
_VTT_VOICE = re.compile(r"^<v\s+([^>]+)>(.*?)(?:</v>)?$")
_VTT_TIME = re.compile(r"^\d{1,2}:\d{2}(?::\d{2})?[.,]\d+\s+-->")
_DATE = re.compile(r"(20\d{2})[-_.](\d{1,2})[-_.](\d{1,2})")


# ---------------------------------------------------------------- reading transcripts

def _clean_speaker(name: str) -> str:
    return re.sub(r"\s+", " ", name.strip(" *_-")).strip()


def parse_transcript(text: str, file_name: str = "") -> dict:
    """Lenient: 'Name: text', '[00:01:02] Name: text', 'Name (00:01): text', '**Name**: text',
    WebVTT '<v Name>text', JSON [{speaker, text}]. Header lines (Title:, Date:, Attendees:) at the top.
    Lines without a speaker continue the previous turn."""
    meta = {"title": "", "date": "", "attendees": []}
    turns: list[dict] = []
    stripped = text.lstrip("﻿").strip()
    if stripped.startswith(("[", "{")):
        try:
            return _parse_json_transcript(json.loads(stripped), meta)
        except (ValueError, TypeError, KeyError):
            pass
    for raw in stripped.splitlines():
        line = raw.strip()
        if not line or line == "WEBVTT" or _VTT_TIME.match(line) or line.isdigit() or set(line) <= {"-", "=", "*"}:
            continue
        voice = _VTT_VOICE.match(line)
        if voice:
            turns.append({"speaker": _clean_speaker(voice.group(1)), "text": voice.group(2).strip()})
            continue
        if not turns and line.startswith("#"):
            meta["title"] = meta["title"] or line.lstrip("# ").strip()
            continue
        match = _TURN.match(line)
        if match:
            speaker = _clean_speaker(match.group("speaker"))
            key = speaker.lower()
            if key in HEADER_KEYS and not turns:
                value = match.group("text").strip()
                if key in ("title", "meeting", "subject"):
                    meta["title"] = meta["title"] or value
                elif key in ("date", "when"):
                    meta["date"] = meta["date"] or value
                elif key in ("attendees", "participants", "present", "attendance"):
                    meta["attendees"] = [a.strip() for a in re.split(r"[,;/]| and ", value) if a.strip()]
                elif key == "series":
                    meta["series"] = value
                continue
            if len(speaker.split()) <= 4 and match.group("text").strip():
                turns.append({"speaker": speaker, "text": match.group("text").strip()})
                continue
        if turns:
            turns[-1]["text"] += " " + line
        elif not meta["title"]:
            meta["title"] = line[:200]
    return _finish_parse(turns, meta, file_name)


def _parse_json_transcript(data, meta: dict) -> dict:
    if isinstance(data, dict):
        meta["title"] = str(data.get("title") or data.get("meeting") or "")
        meta["date"] = str(data.get("date") or "")
        meta["attendees"] = list(data.get("attendees") or data.get("participants") or [])
        data = data.get("turns") or data.get("transcript") or data.get("utterances") or []
    turns = [{"speaker": _clean_speaker(str(t.get("speaker") or t.get("name") or t.get("from"))),
              "text": str(t.get("text") or t.get("content") or t.get("message") or "").strip()}
             for t in data if isinstance(t, dict)]
    return _finish_parse([t for t in turns if t["text"]], meta, "")


def _finish_parse(turns: list[dict], meta: dict, file_name: str) -> dict:
    if not turns:
        raise InvalidInput("could not find who said what in this transcript; expected lines such as "
                           "'Name: what they said' or '[00:01] Name: what they said'")
    for number, turn in enumerate(turns, start=1):
        turn["n"] = number
    speakers = list(dict.fromkeys(t["speaker"] for t in turns))
    found = _DATE.search(meta["date"] or "") or _DATE.search(file_name or "")
    date = f"{int(found.group(1)):04d}-{int(found.group(2)):02d}-{int(found.group(3)):02d}" if found else ""
    if not date and meta["date"]:
        for fmt in ("%d %B %Y", "%B %d, %Y", "%d %b %Y", "%b %d, %Y", "%d/%m/%Y", "%A %d %B %Y"):
            try:
                date = datetime.strptime(meta["date"].strip(), fmt).date().isoformat()
                break
            except ValueError:
                continue
    title = meta["title"] or PurePosixPath(file_name).stem.replace("_", " ").replace("-", " ").strip() or "Meeting"
    return {"title": title[:200], "date": date, "attendees": meta["attendees"] or speakers, "speakers": speakers,
            "turns": turns, "series": meta.get("series") or ""}


def series_of(title: str) -> str:
    """'Beacon weekly sync - week 3 (2026-03-10)' -> 'beacon weekly sync': dates, numbers and
    'week N' / '#N' are dropped so every meeting of a series gets the same name."""
    text = _DATE.sub(" ", title.lower())
    text = re.sub(r"\b(week|wk|session|part|meeting|no|number)\s*\.?\s*\d+\b", " ", text)
    text = re.sub(r"#\s*\d+|\b\d+(st|nd|rd|th)?\b", " ", text)
    text = re.sub(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\b", " ", text)
    return " ".join(normalize(text).split())[:120] or "meetings"


def meeting_id_of(turns: list[dict]) -> str:
    body = "\n".join(f"{normalize(t['speaker'])}:{normalize(t['text'])}" for t in turns)
    return hashlib.sha256(body.encode()).hexdigest()[:32]


def _stable(*parts: str) -> str:
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:32]


# ---------------------------------------------------------------- the user

def is_me(name: str | None, settings) -> bool:
    if not name or not settings.user_name:
        return False
    target = normalize(name)
    if target in ("i", "me", "myself"):
        return True
    names = [settings.user_name, *settings.user_aliases]
    return any(target == normalize(n) or target == normalize(n).split(" ")[0] for n in names if n)


# ---------------------------------------------------------------- the graph state

class MeetingState(TypedDict, total=False):
    input: dict
    meeting: dict                  # id, title, date, series, attendees, speakers
    turns: list
    segments: list                 # [first turn, last turn] per segment
    parts: Annotated[list, operator.add]
    decisions: list
    actions: list
    completed: list
    topics: list
    statements: list
    unverified: list
    summary: str
    critique: list
    revisions: int
    issues: Annotated[list, operator.add]
    partial: bool
    saved: dict


SEGMENT_INSTRUCTIONS = """You read part of a meeting transcript. Turns are numbered: [n] Speaker: text.
Find, ONLY from these turns:
- decisions: {"text", "speaker", "turn", "quote"}  (something the group agreed)
- actions: {"text", "owner", "said_by", "turn", "quote", "due"}  (a promise or task: owner = who will do it,
  "me"/"I" means the speaker; due = the words used for when, e.g. "by Friday", or null if no time was said)
- done: {"text", "said_by", "turn", "quote"}  (someone says an earlier task is finished)
- topics: short topic names (2-4 words)
- statements: {"speaker", "turn", "quote", "point"}  (important claims, objections, numbers)
Every quote must be copied word for word from that speaker's turn. Leave anything you are not sure of out.
JSON: {"decisions": [], "actions": [], "done": [], "topics": [], "statements": []}"""

SUMMARY_INSTRUCTIONS = """Write a short summary (at most 150 words) of a meeting from its checked decisions,
action items and topics. Name who owns each important action. Do not add anything that is not in the material.
JSON: {"summary": "..."}"""

CRITIQUE_INSTRUCTIONS = """Check a meeting summary against the checked decisions and action items.
List concrete problems: something stated that is not in the material, a wrong owner, an important decision
or action missing. If it is fine, return an empty list. JSON: {"problems": ["..."]}"""

REVISE_INSTRUCTIONS = """Rewrite the meeting summary so that it fixes every listed problem, using only the
material given. At most 150 words. JSON: {"summary": "..."}"""


def _check_segment(data: dict) -> list[str]:
    problems = need(data, decisions=list, actions=list, done=list, topics=list, statements=list)
    for item in data.get("actions", []) if not problems else []:
        if not isinstance(item, dict) or not item.get("text") or not item.get("quote"):
            problems.append("every action needs text and quote")
            break
    return problems


class MeetingWorkflow:
    kind = "meeting"
    description = "turn a transcript into a summary, decisions, action items (who said it) and tasks"

    # ---------------- input ----------------

    def prepare(self, services, values: dict) -> dict:
        unknown = set(values) - {"transcript", "workspace", "path", "title", "date", "series"}
        if unknown:
            raise InvalidInput(f"unknown fields: {', '.join(sorted(unknown))}")
        text, file_name = values.get("transcript"), ""
        if not text:
            if not (values.get("workspace") and values.get("path")):
                raise InvalidInput("give the transcript text, or a workspace and path of the transcript file")
            text = services.files.read(values["workspace"], values["path"])["content"]
            file_name = values["path"]
        if len(text) > MAX_TRANSCRIPT:
            raise InvalidInput(f"the transcript is too long ({len(text)} characters, limit {MAX_TRANSCRIPT})")
        if values.get("date") and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", values["date"]):
            raise InvalidInput("date must look like 2026-03-10")
        parse_transcript(text, file_name)                 # refuses at once if nobody can be found speaking
        return {"transcript": text, "file": file_name, "title": values.get("title") or "",
                "date": values.get("date") or "", "series": values.get("series") or ""}

    def initial_state(self, values: dict) -> dict:
        return {"input": values, "parts": [], "issues": [], "revisions": 0, "partial": False}

    # ---------------- the graph ----------------

    def build(self, deps: Deps) -> StateGraph:
        settings = deps.settings
        graph = StateGraph(MeetingState)

        def parse(state: MeetingState) -> dict:
            values = state["input"]
            parsed = parse_transcript(values["transcript"], values.get("file") or "")
            turns = parsed["turns"]
            issues = []
            date = values.get("date") or parsed["date"]
            if not date:
                date = deps.services.clock.now().astimezone(ZoneInfo(settings.timezone)).date().isoformat()
                issues.append(f"no date found in the transcript or its file name; used today ({date})")
            title = values.get("title") or parsed["title"]
            meeting = {"id": meeting_id_of(turns), "title": title, "date": date,
                       "series": values.get("series") or parsed["series"] or series_of(title),
                       "attendees": parsed["attendees"], "speakers": parsed["speakers"]}
            size = settings.wf_segment_turns
            context = min(OVERLAP_TURNS, size // 3)      # a few turns of the previous part, for context
            segments = [[max(0, first - context), min(len(turns), first + size)] for first in range(0, len(turns), size)]
            deps.progress(f"read {len(turns)} turns by {len(parsed['speakers'])} people; "
                          f"{len(segments)} part(s) to analyse", turns=len(turns), segments=len(segments))
            return {"meeting": meeting, "turns": turns, "segments": segments, "issues": issues}

        def fan_out(state: MeetingState):
            return [Send("analyze_segment", {"index": i, "turns": state["turns"][a:b], "meeting": state["meeting"],
                                             "total": len(state["segments"])})
                    for i, (a, b) in enumerate(state["segments"])]

        def analyze(index: int, turns: list[dict], meeting: dict, total: int) -> dict:
            lines = "\n".join(f"[{t['n']}] {t['speaker']}: {t['text']}" for t in turns)
            content = (f"Meeting: {meeting['title']} on {meeting['date']}. People: {', '.join(meeting['speakers'])}.\n"
                       f"Part {index + 1} of {total}:\n{lines}")
            result = ask_json(deps, "meeting_segment", SEGMENT_INSTRUCTIONS, content, _check_segment,
                              workflow="meeting")
            deps.progress(f"part {index + 1} of {total} analysed", part=index + 1, of=total)
            return result

        def analyze_segment(arg: dict) -> dict:
            return {"parts": [part_result(arg["index"], analyze, arg["index"], arg["turns"], arg["meeting"],
                                          arg["total"])]}

        def gather(state: MeetingState) -> dict:
            turns = state["turns"]

            def retry(index: int) -> dict:
                a, b = state["segments"][index]
                return part_result(index, analyze, index, turns[a:b], state["meeting"], len(state["segments"]))

            settled = settle_parts(state.get("parts") or [], len(state["segments"]), retry, deps, "part")
            merged = merge_findings(settled["results"], turns, state["meeting"], settings)
            for action in merged["actions"]:
                action["due_at"] = due_at(action.get("due"), state["meeting"]["date"], settings)
            return {**merged, "issues": settled["issues"] + merged.pop("notes"), "partial": settled["partial"]}

        def summarize(state: MeetingState) -> dict:
            data = ask_json(deps, "meeting_summary", SUMMARY_INSTRUCTIONS, _material(state),
                            lambda d: need(d, summary=str) or ([] if d["summary"].strip() else ["summary is empty"]),
                            workflow="meeting")
            return {"summary": data["summary"].strip(), "critique": [], "revisions": state.get("revisions", 0)}

        def critique(state: MeetingState) -> Command:
            problems = _code_problems(state)
            data = ask_json(deps, "meeting_critique", CRITIQUE_INSTRUCTIONS,
                            f"{_material(state)}\n\nSummary to check:\n{state['summary']}",
                            lambda d: need(d, problems=list), workflow="meeting")
            problems += [str(p) for p in data["problems"] if str(p).strip()]
            if not problems:
                return Command(goto="save", update={"critique": []})
            if state.get("revisions", 0) < settings.wf_max_revisions:
                deps.progress(f"self-check found {len(problems)} problem(s); revising", problems=problems)
                return Command(goto="revise", update={"critique": problems})
            return Command(goto="save", update={"critique": problems, "issues": [
                f"still wrong after {state.get('revisions', 0)} revision(s): {p}" for p in problems]})

        def revise(state: MeetingState) -> dict:
            data = ask_json(deps, "meeting_revise", REVISE_INSTRUCTIONS,
                            f"{_material(state)}\n\nSummary:\n{state['summary']}\n\nProblems:\n"
                            + "\n".join(f"- {p}" for p in state["critique"]),
                            lambda d: need(d, summary=str), workflow="meeting")
            return {"summary": data["summary"].strip(), "revisions": state.get("revisions", 0) + 1}

        def save(state: MeetingState) -> dict:
            return {"saved": save_meeting(deps, state)}

        graph.add_node("parse", parse)
        graph.add_node("analyze_segment", analyze_segment)
        graph.add_node("gather", gather)
        graph.add_node("summarize", summarize)
        graph.add_node("critique", critique, destinations=("revise", "save"))
        graph.add_node("revise", revise)
        graph.add_node("save", save)
        graph.add_edge(START, "parse")
        graph.add_conditional_edges("parse", fan_out, ["analyze_segment"])
        graph.add_edge("analyze_segment", "gather")
        graph.add_edge("gather", "summarize")
        graph.add_edge("summarize", "critique")
        graph.add_edge("revise", "critique")
        graph.add_edge("save", END)
        return graph

    # ---------------- results ----------------

    def output(self, state: dict) -> dict:
        meeting = state.get("meeting") or {}
        return {"meeting_id": meeting.get("id"), "title": meeting.get("title"), "date": meeting.get("date"),
                "series": meeting.get("series"), "summary": state.get("summary", ""),
                "decisions": state.get("decisions", []), "actions": state.get("actions", []),
                "completed": state.get("completed", []), "topics": state.get("topics", []),
                "statements": state.get("statements", []), "unverified": state.get("unverified", []),
                "revisions": state.get("revisions", 0), "saved": state.get("saved", {})}

    def compare_view(self, output: dict) -> dict:
        return {"summary": [output.get("summary", "")] if output.get("summary") else [],
                "decisions": [d["text"] for d in output.get("decisions", [])],
                "actions": [f"{a['text']} (owner: {a.get('owner') or '?'}, due: {a.get('due') or 'no date'})"
                            for a in output.get("actions", [])],
                "topics": list(output.get("topics", []))}


def _material(state: dict) -> str:
    decisions = "\n".join(f"- {d['text']} ({d['speaker']})" for d in state.get("decisions", [])) or "- none"
    actions = "\n".join(f"- {a['text']} - owner {a.get('owner') or 'nobody named'}, due {a.get('due') or 'no date'}"
                        for a in state.get("actions", [])) or "- none"
    meeting = state["meeting"]
    return (f"Meeting: {meeting['title']} ({meeting['date']}), people: {', '.join(meeting['speakers'])}\n"
            f"Topics: {', '.join(state.get('topics', [])) or 'none'}\nDecisions:\n{decisions}\nAction items:\n{actions}")


def _code_problems(state: dict) -> list[str]:
    summary = state.get("summary", "")
    problems = []
    if len(summary.split()) > 220:
        problems.append(f"the summary is too long ({len(summary.split())} words, at most 150)")
    for decision in state.get("decisions", []):
        if overlap(decision["text"], summary) < 0.3:
            problems.append(f"the summary leaves out the decision: {decision['text']}")
    return problems


# ---------------------------------------------------------------- merging and checking findings

def _speaker_turns(turns: list[dict], speaker: str) -> list[dict]:
    key = normalize(speaker)
    return [t for t in turns if normalize(t["speaker"]) == key or normalize(t["speaker"]).split(" ")[:1] == key.split(" ")[:1]]


def verify(item: dict, who_key: str, turns: list[dict]) -> tuple[dict | None, str | None]:
    """Find the quote in that speaker's lines (turn number fixed to where it really is); if it is in
    someone else's line, give it to them; if it is nowhere, return None and the reason."""
    quote = str(item.get("quote") or "").strip()
    speaker = str(item.get(who_key) or "").strip()
    if not quote:
        return None, "no quote given"
    for turn in _speaker_turns(turns, speaker) if speaker else []:
        if contains_quote(turn["text"], quote):
            return {**item, who_key: turn["speaker"], "turn": turn["n"]}, None
    for turn in turns:
        if contains_quote(turn["text"], quote):
            note = f"said by {turn['speaker']}, not {speaker or 'nobody named'}: corrected"
            return {**item, who_key: turn["speaker"], "turn": turn["n"], "speaker_corrected": True}, note
    return None, f"the quote is not in the transcript: \"{quote[:80]}\""


def merge_findings(results: list[dict], turns: list[dict], meeting: dict, settings) -> dict:
    notes, unverified = [], []
    decisions, actions, completed, statements = [], [], [], []
    topics: dict[str, int] = {}

    def checked(items, who_key: str, label: str):
        for item in items:
            if not isinstance(item, dict) or not str(item.get("text") or item.get("point") or "").strip():
                continue
            good, why = verify(item, who_key, turns)
            if good is None:
                unverified.append({"kind": label, "text": item.get("text") or item.get("point"), "why": why})
                continue
            if why:
                notes.append(f"{label} '{str(good.get('text') or good.get('point'))[:60]}': {why}")
            yield good

    for result in results:
        for item in checked(result.get("decisions", []), "speaker", "decision"):
            if not any(overlap(item["text"], d["text"]) >= 0.7 for d in decisions):
                decisions.append({"text": item["text"].strip(), "speaker": item["speaker"], "turn": item["turn"],
                                  "quote": item["quote"]})
        for item in checked(result.get("actions", []), "said_by", "action"):
            owner = str(item.get("owner") or "").strip() or None
            if owner and normalize(owner) in ("i", "me", "myself", "speaker"):
                owner = item["said_by"]
            entry = {"text": item["text"].strip(), "owner": owner, "said_by": item["said_by"], "turn": item["turn"],
                     "quote": item["quote"], "due": (str(item.get("due")).strip() or None) if item.get("due") else None}
            _add_action(actions, entry)
        for item in checked(result.get("done", []), "said_by", "done"):
            if not any(overlap(item["text"], c["text"]) >= 0.7 for c in completed):
                completed.append({"text": item["text"].strip(), "said_by": item["said_by"], "turn": item["turn"],
                                  "quote": item["quote"]})
        for item in checked(result.get("statements", []), "speaker", "statement"):
            if not any(s["turn"] == item["turn"] and overlap(s["quote"], item["quote"]) >= 0.8 for s in statements):
                statements.append({"speaker": item["speaker"], "turn": item["turn"], "quote": item["quote"],
                                   "point": str(item.get("point") or "").strip()})
        for topic in result.get("topics", []):
            name = " ".join(str(topic).lower().split())[:60]
            if name:
                topics[name] = topics.get(name, 0) + 1

    actions.sort(key=lambda a: a["turn"])
    for action in actions:
        action["mine"] = is_me(action["owner"], settings)
        if action["due"] is None:
            action["due_note"] = "no date was given"
        if action["owner"] is None:
            action["owner_note"] = "nobody took it on"
        # finished later in the same meeting?
        done = next((c for c in completed if c["turn"] > action["turn"] and overlap(c["text"], action["text"]) >= 0.5),
                    None)
        action["status"] = "done" if done else "open"
        if done:
            action["closed_quote"] = done["quote"]
    statements.sort(key=lambda s: s["turn"])
    if not settings.user_name:
        notes.append("user_name is not set in config.toml, so no action can be told apart as yours: every action "
                     "becomes a follow-up task")
    return {"decisions": decisions, "actions": actions, "completed": completed, "statements": statements,
            "topics": [t for t, _ in sorted(topics.items(), key=lambda kv: -kv[1])][:15],
            "unverified": unverified, "notes": notes}


def _add_action(actions: list[dict], entry: dict) -> None:
    """The same action said again (often with another owner: 'actually Priya will take it')."""
    for action in actions:
        if overlap(action["text"], entry["text"]) >= 0.6:
            first, second = (action, entry) if action["turn"] <= entry["turn"] else (entry, action)
            if second["owner"] and first["owner"] and normalize(second["owner"]) != normalize(first["owner"]):
                history = first.get("owner_history", []) + [{"owner": first["owner"], "until_turn": second["turn"],
                                                             "changed_by": second["said_by"],
                                                             "quote": second["quote"]}]
                action.update({"owner": second["owner"], "owner_history": history})
            elif second["owner"] and not first["owner"]:
                action["owner"] = second["owner"]
            if second.get("due"):
                action["due"] = second["due"]
            action.setdefault("also_turns", []).append(entry["turn"])
            return
    actions.append(entry)


def due_at(phrase: str | None, meeting_date: str, settings) -> str | None:
    """'by Friday' said in a meeting on Tuesday 10 March -> Friday 13 March (relative to the meeting)."""
    if not phrase:
        return None
    zone = ZoneInfo(settings.timezone)
    try:
        reference = datetime.combine(datetime.fromisoformat(meeting_date).date(), dtime(9, 0), tzinfo=zone)
    except ValueError:
        return None
    cleaned = re.sub(r"^(by|before|until|on|in|end of|eod)\s+", "", phrase.strip().lower())
    for candidate in (phrase, cleaned):
        try:
            parsed = parse_phrase(candidate, reference, settings.timezone)
        except Exception:                                  # noqa: BLE001 - an unreadable phrase is no date
            parsed = None
        if parsed:
            return parsed["at"].isoformat()
    return None


# ---------------------------------------------------------------- saving (and the preview)

def _task_title(action: dict) -> str:
    if action.get("mine"):
        return action["text"][:480]
    if action.get("owner"):
        return f"Follow up with {action['owner']}: {action['text']}"[:480]
    return f"Agree who does it: {action['text']}"[:480]


def save_meeting(deps: Deps, state: dict) -> dict:
    """Save the meeting, its commitments and their tasks - or, for a preview (apply=false), say what
    would be saved. Safe to repeat: everything has a stable id and is looked up first."""
    store, services, settings = deps.services.store, deps.services, deps.settings
    meeting = state["meeting"]
    earlier = [c for c in store.meetings.commitments(series=meeting["series"])
               if c["meeting_id"] != meeting["id"]]
    mine_here = store.meetings.commitments(meeting_id=meeting["id"])
    plan = {"meeting_id": meeting["id"], "applied": deps.apply, "new_commitments": [], "same_as_earlier": [],
            "already_saved": [], "closed": [], "tasks_created": [], "tasks_existing": []}
    actor = f"run:{deps.run['id']}"[:50]
    if deps.apply:
        store.meetings.save_meeting({
            "id": meeting["id"], "title": meeting["title"], "held_on": meeting["date"], "series": meeting["series"],
            "participants": meeting["speakers"], "source": state["input"].get("file") or "pasted",
            "summary": state.get("summary", ""), "decisions": state.get("decisions", []),
            "topics": state.get("topics", []), "statements": state.get("statements", []), "run_id": deps.run["id"]})

    for action in state.get("actions", []):
        same = next((c for c in mine_here if overlap(c["text"], action["text"]) >= 0.5), None)
        carried = None if same else next((c for c in earlier if c["status"] == "open"
                                          and overlap(c["text"], action["text"]) >= 0.6), None)
        if same:
            plan["already_saved"].append(same["id"])
            commitment = same
        elif carried:
            commitment = dict(carried)
            history = list(carried.get("owner_history") or [])
            if action.get("owner") and carried.get("owner") and normalize(action["owner"]) != normalize(carried["owner"]):
                history.append({"owner": carried["owner"], "until_meeting": meeting["id"], "date": meeting["date"],
                                "changed_by": action["said_by"], "quote": action["quote"]})
                commitment["owner"] = action["owner"]
            commitment["owner_history"] = history + list(action.get("owner_history") or [])
            commitment["seen_in"] = list(dict.fromkeys([*(carried.get("seen_in") or []), meeting["id"]]))
            if action.get("due_at"):
                commitment.update({"due_phrase": action["due"], "due_at": _as_dt(action["due_at"])})
            plan["same_as_earlier"].append({"commitment_id": carried["id"], "text": carried["text"],
                                            "first_meeting": carried["meeting_id"]})
        else:
            commitment = {"id": _stable(meeting["id"], normalize(action["text"])), "meeting_id": meeting["id"],
                          "series": meeting["series"], "text": action["text"], "owner": action.get("owner"),
                          "said_by": action["said_by"], "quote": action["quote"], "due_phrase": action.get("due"),
                          "due_at": _as_dt(action.get("due_at")), "status": "open", "mine": bool(action.get("mine")),
                          "owner_history": action.get("owner_history") or [], "seen_in": [meeting["id"]]}
            plan["new_commitments"].append({"id": commitment["id"], "text": action["text"],
                                            "owner": action.get("owner"), "task": _task_title(action)})
        if action.get("status") == "done" and commitment.get("status") == "open":
            commitment.update({"status": "done", "closed_in": meeting["id"], "closed_quote": action.get("closed_quote")})
        if not deps.apply:
            continue
        task_id = commitment.get("task_id") or _stable("task", commitment["id"])
        commitment["task_id"] = task_id
        store.meetings.save_commitment(_commitment_columns(commitment))
        if same or carried:
            plan["tasks_existing"].append(task_id)
            continue
        if _task_exists(store, task_id):                     # made by an earlier run (or deleted by the user)
            plan["tasks_existing"].append(task_id)
            continue
        services.tasks.create({
            "title": _task_title(action), "priority": "normal", "due_at": _as_dt(action.get("due_at")),
            "notes": (f"From the meeting '{meeting['title']}' on {meeting['date']}. {action['said_by']} said "
                      f"(turn {action['turn']}): \"{action['quote']}\"" + (f" Owner: {action['owner']}."
                                                                           if action.get("owner") else "")
                      + ("" if action.get("due") else " No date was given.")),
            "status": "done" if commitment["status"] == "done" else "todo"}, actor=actor, record_id=task_id)
        plan["tasks_created"].append(task_id)

    # promises from earlier meetings that someone now says are done
    for item in state.get("completed", []):
        for commitment in earlier:
            if commitment["status"] == "open" and overlap(commitment["text"], item["text"]) >= 0.5:
                plan["closed"].append({"commitment_id": commitment["id"], "text": commitment["text"],
                                       "said_by": item["said_by"], "quote": item["quote"]})
                if deps.apply:
                    close_commitment(deps.services, commitment["id"], meeting["id"], item["quote"], actor)
                commitment["status"] = "done"
                break
    return plan


def _task_exists(store, task_id: str) -> bool:
    from assistant.storage.errors import NotFoundError

    try:
        store.tasks.get(task_id, include_deleted=True)
        return True
    except NotFoundError:
        return False


def _as_dt(value):
    if value is None or isinstance(value, datetime):
        return value
    return datetime.fromisoformat(value)


def _commitment_columns(c: dict) -> dict:
    keys = ("id", "meeting_id", "series", "text", "owner", "said_by", "quote", "due_phrase", "due_at", "status",
            "mine", "task_id", "owner_history", "seen_in", "closed_in", "closed_quote")
    row = {k: c.get(k) for k in keys if k in c}
    for key in ("owner", "due_phrase", "closed_quote", "said_by"):
        if key in row and row[key] is None:
            row[key] = ""
    return row


def close_commitment(services, commitment_id: str, meeting_id: str | None, quote: str | None, actor: str) -> dict:
    store = services.store
    commitment = store.meetings.commitment(commitment_id)
    if commitment is None:
        raise NotFound(f"no commitment {commitment_id}", kind="commitment", id=commitment_id)
    commitment = store.meetings.save_commitment({"id": commitment_id, "status": "done", "closed_in": meeting_id,
                                                 "closed_quote": quote or ""})
    if commitment.get("task_id"):
        try:
            task = services.tasks.get(commitment["task_id"])
            if task["status"] != "done":
                services.tasks.complete(task["id"], task["version"], actor=actor)
        except NotFound:
            pass
    return commitment


# ---------------------------------------------------------------- reading meetings back

class MeetingService:
    def __init__(self, services):
        self.services = services
        self.store = services.store

    def meetings(self, series: str | None = None) -> list[dict]:
        return self.store.meetings.meetings(series=series)

    def meeting(self, meeting_id: str) -> dict:
        from assistant.storage.errors import NotFoundError

        try:
            meeting = self.store.meetings.meeting(meeting_id)
        except NotFoundError:
            raise NotFound(f"no meeting {meeting_id}", kind="meeting", id=meeting_id) from None
        by_person: dict[str, list] = {}
        for statement in meeting.get("statements") or []:
            by_person.setdefault(statement["speaker"], []).append(statement)
        return {**meeting, "commitments": self.commitments(meeting_id=meeting_id), "by_person": by_person}

    def commitments(self, status: str | None = None, series: str | None = None, meeting_id: str | None = None) -> list[dict]:
        """Commitments; an open one whose task the user has completed is closed here (the task list
        is where the user ticks things off)."""
        items = self.store.meetings.commitments(series=series, meeting_id=meeting_id)
        for item in items:
            if item["status"] == "open" and item.get("task_id"):
                try:
                    task = self.services.tasks.get(item["task_id"])
                except NotFound:
                    continue
                if task["status"] == "done":
                    item.update(self.store.meetings.save_commitment({
                        "id": item["id"], "status": "done", "closed_quote": "closed: you completed the task"}))
        return [i for i in items if status is None or i["status"] == status]

    def close(self, commitment_id: str) -> dict:
        return close_commitment(self.services, commitment_id, None, "closed by you", "user")

    def trends(self, series: str | None = None) -> dict:
        """Across the meetings of a series: topics over time, decisions per meeting, commitments that
        keep coming back (slipping), owners that changed, and what is still open."""
        meetings = self.meetings(series)
        if not meetings:
            return {"series": series, "meetings": [], "topics": [], "slipping": [], "owner_changes": [], "open": []}
        all_series = sorted({m["series"] for m in meetings})
        commitments = self.commitments(series=series)
        order = {m["id"]: i for i, m in enumerate(meetings)}
        topic_seen: dict[str, list] = {}
        for meeting in meetings:
            for topic in meeting.get("topics") or []:
                key = next((k for k in topic_seen if overlap(k, topic) >= 0.75), topic)
                topic_seen.setdefault(key, []).append(meeting["held_on"])
        topics = [{"topic": t, "meetings": len(dates), "first": dates[0], "last": dates[-1], "dates": dates}
                  for t, dates in sorted(topic_seen.items(), key=lambda kv: (-len(kv[1]), kv[0]))]
        slipping = [{"id": c["id"], "text": c["text"], "owner": c["owner"], "meetings": len(c.get("seen_in") or []),
                     "first": c["meeting_id"], "due_at": c["due_at"]}
                    for c in commitments if c["status"] == "open" and len(c.get("seen_in") or []) >= 2]
        owner_changes = [{"id": c["id"], "text": c["text"], "now": c["owner"], "before": c["owner_history"]}
                         for c in commitments if c.get("owner_history")]
        return {
            "series": series or all_series,
            "meetings": [{"id": m["id"], "title": m["title"], "date": m["held_on"],
                          "decisions": [d["text"] for d in m.get("decisions") or []],
                          "topics": m.get("topics") or [],
                          "new_commitments": sum(1 for c in commitments if c["meeting_id"] == m["id"])}
                         for m in meetings],
            "topics": topics,
            "recurring_topics": [t["topic"] for t in topics if t["meetings"] >= 2],
            "slipping": slipping,
            "owner_changes": owner_changes,
            "open": [{"id": c["id"], "text": c["text"], "owner": c["owner"], "since": c["meeting_id"],
                      "meetings_ago": len(meetings) - 1 - order.get(c["meeting_id"], 0), "due_at": c["due_at"]}
                     for c in commitments if c["status"] == "open"],
            "closed": [{"id": c["id"], "text": c["text"], "how": c.get("closed_quote")}
                       for c in commitments if c["status"] == "done"],
        }


WORKFLOW = MeetingWorkflow()
