"""The presentation creator: a topic or a document becomes ONE self-contained HTML file.

    gather_sources -> outline -> write_slide (one per slide, in parallel) -> collect -> render
                   -> check <-> revise (at most wf_max_revisions times) -> save

* Templates build on one another: base.html.j2 (the page) <- deck.html.j2 (slides, navigation,
  printing) <- theme_<name>.html.j2 (the look). Jinja2 escapes everything the model wrote.
* Brand rules come from a brand file (brands/default.toml, or data/brands/<name>.toml): colours,
  fonts, bullets per slide, words per bullet, banned words, tone, logo, closing slide. The rules
  that can be counted are checked in code; the tone is checked by the model's critique.
* Charts are SVG drawn here, and only from numbers that appear in the cited source passage: a
  chart whose numbers cannot be found is left out and reported. The title image is an SVG drawn
  from the brand colours.
* Self-contained: the file loads nothing from outside (checked before saving).
"""

import base64
import hashlib
import html
import mimetypes
import operator
import re
import tomllib
from pathlib import Path
from typing import Annotated, TypedDict

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, Send

from assistant.services.errors import InvalidInput, KnowledgeUnavailable, NotFound
from assistant.workflows.common import Deps, ask_json, need, part_result, settle_parts

HERE = Path(__file__).parent
TEMPLATES = HERE / "templates"
BUILT_IN_BRANDS = HERE / "brands"
BRAND_NAME = re.compile(r"^[a-z0-9_-]{1,40}$")
MAX_SOURCES = 24
_OUTSIDE = re.compile(r"""(?:src|href|action|poster|data)\s*=\s*["']?\s*(?:https?:)?//|url\(\s*["']?\s*(?:https?:)?//|@import""",
                      re.IGNORECASE)
_NUMBER = re.compile(r"-?\d[\d,]*(?:\.\d+)?")


# ---------------------------------------------------------------- brands

def _merge(base: dict, extra: dict) -> dict:
    out = dict(base)
    for key, value in extra.items():
        out[key] = _merge(base[key], value) if isinstance(value, dict) and isinstance(base.get(key), dict) else value
    return out


def load_brand(name: str, data_dir: Path) -> dict:
    """The brand's rules: the built-in default, with the brand file's values on top."""
    if not BRAND_NAME.match(name or ""):
        raise InvalidInput("a brand name is lower-case letters, digits, - and _ (it names data/brands/<name>.toml)")
    brand = tomllib.loads((BUILT_IN_BRANDS / "default.toml").read_text(encoding="utf-8"))
    folder = BUILT_IN_BRANDS
    if name != "default" or (Path(data_dir) / "brands" / "default.toml").is_file():
        path = Path(data_dir) / "brands" / f"{name}.toml"
        if not path.is_file():
            raise InvalidInput(f"no brand {name!r}: put its rules in {path} (copy the default brand to start)")
        try:
            brand = _merge(brand, tomllib.loads(path.read_bytes().decode("utf-8-sig")))
        except tomllib.TOMLDecodeError as exc:
            raise InvalidInput(f"the brand file {path} is not valid TOML: {exc}") from None
        folder = path.parent
    brand["name"] = name
    if not (TEMPLATES / f"theme_{brand.get('theme', 'standard')}.html.j2").is_file():
        raise InvalidInput(f"brand {name!r} names an unknown theme {brand.get('theme')!r}")
    for key, value in brand["colors"].items():
        if not re.fullmatch(r"#[0-9a-fA-F]{3,8}", str(value)):
            raise InvalidInput(f"brand colour {key} must look like #1F3A5F")
    for key, value in brand["fonts"].items():
        if re.search(r"[;{}<>]|url\(", str(value)):
            raise InvalidInput(f"brand font {key} may only name fonts")
    brand["_folder"] = str(folder)
    return brand


def logo_data(brand: dict) -> str:
    """The logo file as a data: URL (embedded, so the HTML stays one file)."""
    name = (brand.get("logo") or {}).get("file") or ""
    if not name:
        return ""
    folder = Path(brand["_folder"])
    path = (folder / name).resolve()
    if folder.resolve() not in path.parents or not path.is_file():
        return ""
    kind = mimetypes.guess_type(path.name)[0] or ""
    if kind not in ("image/png", "image/jpeg", "image/svg+xml", "image/gif", "image/webp"):
        return ""
    return f"data:{kind};base64,{base64.b64encode(path.read_bytes()).decode()}"


# ---------------------------------------------------------------- pictures

def _numbers(text: str) -> list[float]:
    found = []
    for raw in _NUMBER.findall(text or ""):
        try:
            found.append(float(raw.replace(",", "")))
        except ValueError:
            continue
    return found


def chart_problems(chart: dict, sources: dict) -> list[str]:
    source = sources.get(str(chart.get("source") or ""))
    if source is None:
        return [f"its source {chart.get('source')!r} is not one of the passages found"]
    labels, values = chart.get("labels") or [], chart.get("values") or []
    if not values or len(labels) != len(values) or len(values) > 12:
        return ["it needs 1-12 values, each with a label"]
    in_source = _numbers(source["text"])
    problems = []
    for value in values:
        try:
            number = float(str(value).replace(",", "").rstrip("%"))
        except ValueError:
            problems.append(f"{value!r} is not a number")
            continue
        if not any(abs(number - n) <= 1e-9 + abs(n) * 1e-6 for n in in_source):
            problems.append(f"the number {value} is not in {chart['source']}")
    return problems


def bar_chart_svg(chart: dict, brand: dict) -> str:
    colors = brand["colors"]
    labels = [str(l)[:18] for l in chart["labels"]]
    values = [float(str(v).replace(",", "").rstrip("%")) for v in chart["values"]]
    width, height, left, bottom, top = 400, 300, 40, 60, 36
    peak = max(max(values), 0) or 1.0
    floor = min(min(values), 0)
    span = peak - floor or 1.0
    bar_w = (width - left - 10) / len(values)
    zero_y = top + (height - top - bottom) * (peak / span)
    parts = [f'<svg class="chart-svg" viewBox="0 0 {width} {height}" role="img" aria-label="{html.escape(chart.get("title", ""))}">',
             f'<text x="{width / 2}" y="20" text-anchor="middle" font-size="15" fill="{colors["text"]}">'
             f'{html.escape(str(chart.get("title", ""))[:60])}</text>',
             f'<line x1="{left}" y1="{zero_y:.1f}" x2="{width - 5}" y2="{zero_y:.1f}" stroke="{colors["muted"]}"/>']
    for i, (label, value) in enumerate(zip(labels, values)):
        bar_h = (height - top - bottom) * abs(value) / span
        x = left + i * bar_w + bar_w * 0.15
        y = zero_y - bar_h if value >= 0 else zero_y
        shown = f"{value:g}{html.escape(str(chart.get('unit') or ''))}"
        parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_w * 0.7:.1f}" height="{max(bar_h, 1):.1f}" '
                     f'fill="{colors["secondary"]}"><title>{html.escape(label)}: {shown}</title></rect>')
        parts.append(f'<text x="{x + bar_w * 0.35:.1f}" y="{y - 4:.1f}" text-anchor="middle" font-size="11" '
                     f'fill="{colors["text"]}">{shown}</text>')
        parts.append(f'<text x="{x + bar_w * 0.35:.1f}" y="{height - bottom + 16}" text-anchor="middle" font-size="11" '
                     f'fill="{colors["muted"]}">{html.escape(label)}</text>')
    parts.append(f'<text x="{width / 2}" y="{height - 8}" text-anchor="middle" font-size="10" '
                 f'fill="{colors["muted"]}">Source: {html.escape(str(chart["source"]))}</text></svg>')
    return "".join(parts)


def title_image_svg(title: str, brand: dict) -> str:
    """A generated picture for the title slide: shapes placed from a hash of the title, in the
    brand's colours (the same title always gives the same picture)."""
    digest = hashlib.sha256(title.encode()).digest()
    colors = brand["colors"]
    shapes = []
    for i in range(9):
        a, b, c = digest[i * 3], digest[i * 3 + 1], digest[i * 3 + 2]
        cx, cy, r = 480 + a * 2, b * 2.2, 30 + c % 120
        color = (colors["secondary"], colors["accent"], colors["background"])[i % 3]
        shapes.append(f'<circle cx="{cx}" cy="{cy:.0f}" r="{r}" fill="{color}" opacity="{0.12 + (c % 30) / 100:.2f}"/>')
    return (f'<svg class="title-image" viewBox="0 0 960 540" preserveAspectRatio="xMidYMid slice" aria-hidden="true">'
            f'{"".join(shapes)}</svg>')


# ---------------------------------------------------------------- rendering and brand checks

def environment() -> Environment:
    return Environment(loader=FileSystemLoader(str(TEMPLATES)), autoescape=select_autoescape(["j2", "html"]),
                       undefined=StrictUndefined, trim_blocks=True, lstrip_blocks=True)


def render(deck: dict, brand: dict) -> str:
    template = environment().get_template(f"theme_{brand.get('theme', 'standard')}.html.j2")
    return template.render(deck=deck, brand=brand, title_image=title_image_svg(deck["title"], brand),
                           logo_data=logo_data(brand))


def outside_links(page: str) -> list[str]:
    return sorted({m.group(0) for m in _OUTSIDE.finditer(page)})


def brand_problems(deck: dict, brand: dict) -> list[dict]:
    rules = brand["rules"]
    banned = [w.lower() for w in rules.get("banned_words", [])]
    problems = []
    if len(deck["title"].split()) > rules["max_title_words"]:
        problems.append({"slide": 0, "problem": f"the title has more than {rules['max_title_words']} words"})
    for number, slide in enumerate(deck["slides"], start=1):
        if len(slide["bullets"]) > rules["max_bullets"]:
            problems.append({"slide": number, "problem": f"{len(slide['bullets'])} bullets; the brand allows "
                                                         f"{rules['max_bullets']}"})
        for bullet in slide["bullets"]:
            if len(bullet.split()) > rules["max_words_per_bullet"]:
                problems.append({"slide": number, "problem": f"a bullet has {len(bullet.split())} words; the brand "
                                                             f"allows {rules['max_words_per_bullet']}: '{bullet[:50]}'"})
        text = " ".join([slide["heading"], *slide["bullets"]]).lower()
        for word in banned:
            if re.search(rf"\b{re.escape(word)}\b", text):
                problems.append({"slide": number, "problem": f"uses the banned word '{word}'"})
    return problems


# ---------------------------------------------------------------- the graph

class DeckState(TypedDict, total=False):
    input: dict
    brand: dict
    sources: dict                  # S1 -> {text, where}
    outline: dict
    parts: Annotated[list, operator.add]
    slides: list
    page: str
    critique: list
    revisions: int
    issues: Annotated[list, operator.add]
    partial: bool
    saved: dict


OUTLINE_INSTRUCTIONS = """Plan a presentation from the source passages (S1, S2, ...). Use only facts in them.
For a slide whose source has several numbers to compare, add a chart with numbers copied exactly from ONE passage.
JSON: {"title": "...", "subtitle": "...", "slides": [{"heading": "...", "points": ["what this slide must say"],
"sources": ["S1"], "chart": null or {"title": "...", "labels": ["..."], "values": [12, 15], "unit": "", "source": "S2"}}]}"""

SLIDE_INSTRUCTIONS = """Write one slide from its plan and its source passages. Short bullets, facts only from the
sources. Speaker notes may explain more. JSON: {"heading": "...", "bullets": ["..."], "notes": "...", "sources": ["S1"]}"""

CRITIQUE_INSTRUCTIONS = """Check a presentation against its brand voice and its sources. List concrete problems
per slide (slide numbers from 1): a claim not in the sources, wrong tone, unclear heading. Empty list if fine.
JSON: {"problems": [{"slide": 1, "problem": "..."}]}"""

REVISE_INSTRUCTIONS = """Rewrite one slide so that it fixes every listed problem and follows the brand rules.
JSON: {"heading": "...", "bullets": ["..."], "notes": "...", "sources": ["S1"]}"""


def _check_outline(max_slides: int):
    def check(data: dict) -> list[str]:
        problems = need(data, title=str, slides=list)
        if problems:
            return problems
        if not 1 <= len(data["slides"]) <= max_slides:
            return [f"between 1 and {max_slides} slides, not {len(data['slides'])}"]
        if any(not isinstance(s, dict) or not str(s.get("heading") or "").strip() for s in data["slides"]):
            return ["every slide needs a heading"]
        return []
    return check


def _check_slide(data: dict) -> list[str]:
    problems = need(data, heading=str, bullets=list)
    if not problems and not all(isinstance(b, str) for b in data["bullets"]):
        problems.append("bullets must be strings")
    return problems


def _sources_text(sources: dict, names) -> str:
    chosen = [n for n in names if n in sources] or list(sources)[:6]
    return "\n\n".join(f"{n} ({sources[n]['where']}):\n{sources[n]['text']}" for n in chosen) or "(no sources)"


class PresentationWorkflow:
    kind = "presentation"
    description = "turn a topic or a document into one self-contained HTML presentation, in the brand's style"

    def prepare(self, services, values: dict) -> dict:
        unknown = set(values) - {"topic", "document_id", "workspace", "path", "title", "audience", "slides",
                                 "brand", "notes"}
        if unknown:
            raise InvalidInput(f"unknown fields: {', '.join(sorted(unknown))}")
        if not (values.get("topic") or values.get("document_id") or (values.get("workspace") and values.get("path"))):
            raise InvalidInput("give a topic, a document_id (an indexed document), or a workspace and path")
        settings = services.knowledge.settings()
        slides = int(values.get("slides") or min(8, settings.wf_max_slides))
        if not 1 <= slides <= settings.wf_max_slides:
            raise InvalidInput(f"slides: 1 to {settings.wf_max_slides} (wf_max_slides)")
        brand = values.get("brand") or settings.brand
        load_brand(brand, Path(settings.data_dir))                   # an unknown brand fails now
        prepared = {"topic": (values.get("topic") or "").strip()[:500], "document_id": values.get("document_id"),
                    "title": (values.get("title") or "").strip()[:200], "audience": (values.get("audience") or "")[:200],
                    "slides": slides, "brand": brand, "notes": (values.get("notes") or "")[:2000]}
        if values.get("document_id"):
            services.knowledge.document(values["document_id"])        # NotFound now, not halfway
        if values.get("workspace") and values.get("path"):
            read = services.files.read(values["workspace"], values["path"])
            prepared["file"] = {"where": f"{values['workspace']}/{read['path']}", "text": read["content"][:200_000]}
        return prepared

    def initial_state(self, values: dict) -> dict:
        return {"input": values, "parts": [], "issues": [], "revisions": 0, "partial": False}

    def build(self, deps: Deps) -> StateGraph:
        settings = deps.settings
        graph = StateGraph(DeckState)

        def gather_sources(state: DeckState) -> dict:
            values = state["input"]
            brand = load_brand(values["brand"], Path(settings.data_dir))
            sources, issues = {}, []
            if values.get("file"):
                pieces = [p.strip() for p in re.split(r"\n\s*\n", values["file"]["text"]) if len(p.strip()) > 40]
                for piece in pieces[:MAX_SOURCES]:
                    sources[f"S{len(sources) + 1}"] = {"text": piece[:1500], "where": values["file"]["where"]}
            elif values.get("document_id"):
                try:
                    document = deps.services.knowledge.document(values["document_id"])
                except NotFound:
                    raise _permanent(f"the document {values['document_id']} is no longer indexed") from None
                for passage in document["passages"][:MAX_SOURCES]:
                    sources[f"S{len(sources) + 1}"] = {"text": passage["text"][:1500],
                                                       "where": f"{document['path']} {passage.get('location') or ''}".strip()}
            else:
                try:
                    found = deps.services.knowledge.search(values["topic"], assistant="presentations", k=12)
                    for passage in found["passages"] if found["enough"] else []:
                        sources[f"S{len(sources) + 1}"] = {"text": passage["text"][:1500],
                                                           "where": f"{passage['path']} {passage['location']}".strip()}
                except KnowledgeUnavailable as exc:
                    issues.append(f"documents could not be searched ({exc.message})")
            if not sources:
                issues.append("no source passages were found: the slides come from the topic alone, so every "
                              "fact on them needs checking, and there are no charts")
            deps.progress(f"{len(sources)} source passage(s) found", sources=len(sources))
            public_brand = {k: v for k, v in brand.items()}
            return {"brand": public_brand, "sources": sources, "issues": issues}

        def outline(state: DeckState) -> dict:
            values, brand = state["input"], state["brand"]
            content = (f"Topic: {values.get('topic') or 'the document below'}\nTitle wanted: {values.get('title') or '(choose)'}\n"
                       f"Audience: {values.get('audience') or 'colleagues'}\nSlides: {values['slides']}\n"
                       f"Brand voice: {brand['voice']['tone']}\nAt most {brand['rules']['max_bullets']} points per slide.\n"
                       f"Extra wishes: {values.get('notes') or 'none'}\n\nSources:\n"
                       + _sources_text(state["sources"], list(state["sources"])))
            data = ask_json(deps, "deck_outline", OUTLINE_INSTRUCTIONS, content, _check_outline(values["slides"] + 2),
                            workflow="presentation")
            data["slides"] = data["slides"][:values["slides"]]
            if values.get("title"):
                data["title"] = values["title"]
            return {"outline": data}

        def fan_out(state: DeckState):
            return [Send("write_slide", {"index": i, "plan": plan, "outline": state["outline"],
                                         "sources": state["sources"], "brand": state["brand"]})
                    for i, plan in enumerate(state["outline"]["slides"])]

        def write(index: int, plan: dict, outline_: dict, sources: dict, brand: dict) -> dict:
            content = (f"Presentation: {outline_['title']}\nSlide {index + 1}: {plan['heading']}\n"
                       f"Must say: {'; '.join(map(str, plan.get('points') or []))}\n"
                       f"Brand: at most {brand['rules']['max_bullets']} bullets of at most "
                       f"{brand['rules']['max_words_per_bullet']} words; tone: {brand['voice']['tone']}; never use: "
                       f"{', '.join(brand['rules']['banned_words'])}\n\nSources:\n"
                       + _sources_text(sources, plan.get("sources") or []))
            data = ask_json(deps, "deck_slide", SLIDE_INSTRUCTIONS, content, _check_slide, workflow="presentation")
            deps.progress(f"slide {index + 1} written", slide=index + 1)
            return {"heading": data["heading"].strip(), "bullets": [b.strip() for b in data["bullets"] if b.strip()],
                    "notes": str(data.get("notes") or ""), "sources": [s for s in data.get("sources") or [] if s in sources]}

        def write_slide(arg: dict) -> dict:
            return {"parts": [part_result(arg["index"], write, arg["index"], arg["plan"], arg["outline"],
                                          arg["sources"], arg["brand"])]}

        def collect(state: DeckState) -> dict:
            plans = state["outline"]["slides"]

            def retry(index: int) -> dict:
                return part_result(index, write, index, plans[index], state["outline"], state["sources"], state["brand"])

            settled = settle_parts(state.get("parts") or [], len(plans), retry, deps, "slide")
            slides, issues = [], list(settled["issues"])
            for part in settled["parts"]:
                if not part["ok"]:
                    continue
                slide = dict(part["result"])
                chart = plans[part["index"]].get("chart")
                if isinstance(chart, dict) and chart:
                    problems = chart_problems(chart, state["sources"])
                    if problems:
                        issues.append(f"chart on slide '{slide['heading']}' left out: " + "; ".join(problems))
                    else:
                        slide["chart"] = chart
                slides.append(slide)
            return {"slides": slides, "issues": issues, "partial": settled["partial"]}

        def render_deck(state: DeckState) -> dict:
            brand = state["brand"]
            deck = _deck(state)
            for slide in deck["slides"]:
                slide["chart_svg"] = bar_chart_svg(slide["chart"], brand) if slide.get("chart") else ""
                slide.setdefault("notes", "")
            return {"page": render(deck, brand)}

        def check(state: DeckState) -> Command:
            problems = brand_problems(_deck(state), state["brand"])
            problems += [{"slide": 0, "problem": f"loads something from outside: {link}"} for link in outside_links(state["page"])]
            slides_text = "\n\n".join(f"Slide {n}: {s['heading']}\n" + "\n".join(f"- {b}" for b in s["bullets"])
                                      + f"\n(sources: {', '.join(s['sources']) or 'none'})"
                                      for n, s in enumerate(state["slides"], start=1))
            data = ask_json(deps, "deck_critique", CRITIQUE_INSTRUCTIONS,
                            f"Brand voice: {state['brand']['voice']['tone']}\n\n{slides_text}\n\nSources:\n"
                            + _sources_text(state["sources"], list(state["sources"])),
                            lambda d: need(d, problems=list), workflow="presentation")
            for item in data["problems"]:
                if isinstance(item, dict) and str(item.get("problem") or "").strip():
                    problems.append({"slide": int(item.get("slide") or 0), "problem": str(item["problem"])})
            fixable = [p for p in problems if 1 <= p["slide"] <= len(state["slides"])]
            if fixable and state.get("revisions", 0) < settings.wf_max_revisions:
                deps.progress(f"self-check found {len(problems)} problem(s); revising", problems=len(problems))
                return Command(goto="revise", update={"critique": problems})
            left = [f"slide {p['slide']}: {p['problem']}" if p["slide"] else p["problem"] for p in problems]
            update = {"critique": problems}
            if left:
                update["issues"] = [f"still wrong after {state.get('revisions', 0)} revision(s): {p}" for p in left]
            return Command(goto="save", update=update)

        def revise(state: DeckState) -> dict:
            slides = [dict(s) for s in state["slides"]]
            brand = state["brand"]
            for number in sorted({p["slide"] for p in state["critique"] if 1 <= p["slide"] <= len(slides)}):
                slide = slides[number - 1]
                listed = [p["problem"] for p in state["critique"] if p["slide"] == number]
                content = (f"Slide {number}: {slide['heading']}\n" + "\n".join(f"- {b}" for b in slide["bullets"])
                           + f"\nNotes: {slide['notes']}\n\nProblems:\n" + "\n".join(f"- {p}" for p in listed)
                           + f"\n\nBrand: at most {brand['rules']['max_bullets']} bullets of at most "
                             f"{brand['rules']['max_words_per_bullet']} words; never use "
                             f"{', '.join(brand['rules']['banned_words'])}; tone: {brand['voice']['tone']}\n\nSources:\n"
                           + _sources_text(state["sources"], slide["sources"]))
                data = ask_json(deps, "deck_revise", REVISE_INSTRUCTIONS, content, _check_slide, workflow="presentation")
                slide.update({"heading": data["heading"].strip(), "bullets": [b.strip() for b in data["bullets"] if b.strip()],
                              "notes": str(data.get("notes") or slide["notes"]),
                              "sources": [s for s in data.get("sources") or slide["sources"] if s in state["sources"]]})
            return {"slides": slides, "revisions": state.get("revisions", 0) + 1}

        def save(state: DeckState) -> dict:
            if outside_links(state["page"]):
                raise _permanent("the page would load something from outside; it was not saved")
            folder = Path(settings.data_dir) / "artifacts" / deps.run["id"]
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "presentation.html").write_text(state["page"], encoding="utf-8", newline="\n")
            relative = f"artifacts/{deps.run['id']}/presentation.html"
            deps.progress("presentation saved", file=relative)
            return {"saved": {"artifact": relative, "bytes": len(state["page"].encode())}}

        graph.add_node("gather_sources", gather_sources)
        graph.add_node("outline", outline)
        graph.add_node("write_slide", write_slide)
        graph.add_node("collect", collect)
        graph.add_node("render", render_deck)
        graph.add_node("check", check, destinations=("revise", "save"))
        graph.add_node("revise", revise)
        graph.add_node("save", save)
        graph.add_edge(START, "gather_sources")
        graph.add_edge("gather_sources", "outline")
        graph.add_conditional_edges("outline", fan_out, ["write_slide"])
        graph.add_edge("write_slide", "collect")
        graph.add_edge("collect", "render")
        graph.add_edge("render", "check")
        graph.add_edge("revise", "render")
        graph.add_edge("save", END)
        return graph

    def output(self, state: dict) -> dict:
        outline_ = state.get("outline") or {}
        return {"title": outline_.get("title"), "subtitle": outline_.get("subtitle"),
                "brand": (state.get("brand") or {}).get("name"),
                "slides": [{"heading": s["heading"], "bullets": s["bullets"], "sources": s["sources"],
                            "chart": bool(s.get("chart"))} for s in state.get("slides") or []],
                "sources": {k: v["where"] for k, v in (state.get("sources") or {}).items()},
                "revisions": state.get("revisions", 0), **(state.get("saved") or {})}

    def compare_view(self, output: dict) -> dict:
        return {"title": [output["title"]] if output.get("title") else [],
                "slides": [s["heading"] for s in output.get("slides", [])],
                "bullets": [b for s in output.get("slides", []) for b in s["bullets"]]}


def _deck(state: dict) -> dict:
    outline_ = state.get("outline") or {}
    return {"title": str(outline_.get("title") or state["input"].get("topic") or "Presentation"),
            "subtitle": str(outline_.get("subtitle") or ""),
            "slides": [{**s, "sources": [f"{n} {state['sources'][n]['where']}" for n in s["sources"]
                                         if n in state["sources"]]} for s in state.get("slides") or []]}


def _permanent(message: str):
    from assistant.workflows.common import PermanentStepError

    return PermanentStepError(message, "invalid_input")


WORKFLOW = PresentationWorkflow()
