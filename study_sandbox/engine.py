# Offline study-generate stand-in
from __future__ import annotations

import dataclasses
import difflib
import random
import re
import time

from app.services import SupabaseError
from app.study_sets import StudyItem, build_test, check_typed
from study_sandbox import backend

# Pause per stage, seconds
STAGE_DELAY = 0.45

# Typed-topic banks
TOPICS = {
    "photosynthesis": [
        ("Photosynthesis", "How plants turn light, water and carbon dioxide into glucose and oxygen", "Overview"),
        ("Chlorophyll", "The green pigment that absorbs light energy", "Light reactions"),
        ("Chloroplast", "The organelle where photosynthesis happens", "Overview"),
        ("Stomata", "Pores in a leaf that let carbon dioxide in and oxygen out", "Leaves"),
        ("Light reactions", "The stage that uses light to make ATP and NADPH and splits water", "Light reactions"),
        ("Calvin cycle", "The stage that fixes carbon dioxide into sugar using ATP and NADPH", "Calvin cycle"),
        ("Glucose", "The sugar made by photosynthesis, C6H12O6", "Products"),
        ("Thylakoid", "Membrane sacs inside the chloroplast where the light reactions run", "Light reactions"),
        ("Stroma", "The fluid around the thylakoids where the Calvin cycle runs", "Calvin cycle"),
        ("Rubisco", "The enzyme that fixes carbon dioxide in the Calvin cycle", "Calvin cycle"),
    ],
    "cell": [
        ("Nucleus", "Holds the cell's DNA and controls its activities", "Organelles"),
        ("Mitochondria", "Release energy from glucose by cellular respiration", "Organelles"),
        ("Ribosome", "Builds proteins from amino acids", "Organelles"),
        ("Cell membrane", "Controls what enters and leaves the cell", "Structure"),
        ("Cell wall", "A rigid layer outside the membrane in plant cells", "Structure"),
        ("Cytoplasm", "The jelly-like fluid where most reactions happen", "Structure"),
        ("Vacuole", "Stores water and nutrients; large in plant cells", "Organelles"),
        ("Golgi apparatus", "Packages and ships proteins", "Organelles"),
        ("Endoplasmic reticulum", "A network that makes and moves proteins and lipids", "Organelles"),
        ("Lysosome", "Breaks down waste with enzymes", "Organelles"),
    ],
    "world war": [
        ("Treaty of Versailles", "The 1919 peace treaty that blamed Germany for World War I", "Causes"),
        ("Appeasement", "Giving in to an aggressor's demands to avoid war", "Causes"),
        ("Blitzkrieg", "Fast attacks combining tanks, aircraft and infantry", "Tactics"),
        ("D-Day", "The Allied landings in Normandy on 6 June 1944", "Western Front"),
        ("Pearl Harbor", "The 1941 Japanese attack that brought the US into the war", "Pacific"),
        ("Holocaust", "The Nazi genocide of six million Jews", "Home fronts"),
        ("Axis powers", "Germany, Italy and Japan", "Alliances"),
        ("Allied powers", "Britain, the Soviet Union, the United States and others", "Alliances"),
        ("Battle of Stalingrad", "The 1942 to 1943 Soviet victory that turned the Eastern Front", "Eastern Front"),
        ("Manhattan Project", "The US program that built the atomic bomb", "Pacific"),
    ],
    "algebra": [
        ("Variable", "A letter that stands for an unknown number", "Basics"),
        ("Coefficient", "The number multiplying a variable, like 3 in 3x", "Basics"),
        ("Linear equation", "An equation whose graph is a straight line, like y = mx + b", "Lines"),
        ("Slope", "Rise over run: how steep a line is", "Lines"),
        ("y-intercept", "Where a line crosses the y axis", "Lines"),
        ("Quadratic", "A polynomial of degree 2, like ax^2 + bx + c", "Quadratics"),
        ("Factoring", "Writing an expression as a product of simpler ones", "Quadratics"),
        ("Discriminant", "b^2 - 4ac, which tells how many real roots a quadratic has", "Quadratics"),
        ("Function", "A rule that gives exactly one output for each input", "Functions"),
        ("Domain", "The set of inputs a function accepts", "Functions"),
    ],
    "chemistry": [
        ("Atom", "The smallest unit of an element", "Atoms"),
        ("Proton", "A positive particle in the nucleus", "Atoms"),
        ("Electron", "A negative particle that orbits the nucleus", "Atoms"),
        ("Isotope", "Atoms of one element with different numbers of neutrons", "Atoms"),
        ("Ionic bond", "A bond formed when electrons move from one atom to another", "Bonding"),
        ("Covalent bond", "A bond formed by sharing electrons", "Bonding"),
        ("Mole", "6.02 x 10^23 particles of a substance", "Quantities"),
        ("Catalyst", "Speeds up a reaction without being used up", "Reactions"),
        ("pH", "A scale of how acidic or basic a solution is", "Acids and bases"),
        ("Exothermic", "A reaction that gives out heat", "Reactions"),
    ],
    "spanish": [
        ("Hola", "Hello", "Greetings"), ("Adiós", "Goodbye", "Greetings"),
        ("Gracias", "Thank you", "Greetings"), ("Por favor", "Please", "Greetings"),
        ("La biblioteca", "The library", "Places"), ("El mercado", "The market", "Places"),
        ("Comer", "To eat", "Verbs"), ("Hablar", "To speak", "Verbs"),
        ("Escribir", "To write", "Verbs"), ("Vivir", "To live", "Verbs"),
    ],
}
ALIASES = {"plant": "photosynthesis", "biology": "cell", "organelle": "cell", "ww2": "world war",
           "wwii": "world war", "history": "world war", "math": "algebra", "equation": "algebra",
           "atom": "chemistry", "bond": "chemistry", "vocab": "spanish", "espa": "spanish"}

PAIR_PATTERNS = [
    re.compile(r"^\s*(?:[-*+]|\d+[.)])?\s*\*\*(.{1,80}?)\*\*\s*[:\-–—=]+\s*(.{4,})$"),
    re.compile(r"^\s*\|\s*([^|]{1,80}?)\s*\|\s*([^|]{4,}?)\s*\|\s*$"),
    re.compile(r"^\s*(?:[-*+]|\d+[.)])?\s*([^:\-–—=]{1,60}?)\s*(?::|\s[-–—=]\s)\s*(.{4,})$"),
]
IS_SENTENCE = re.compile(r"^(?:The |An? )?([A-Z][\w' -]{1,40}?) (?:is|are|was|were|means) (.{6,})$")
BOLD = re.compile(r"\*\*(.{1,60}?)\*\*")
VERB_SPLIT = re.compile(
    r"^(?:The |An? )?([A-Za-z][\w' -]{1,40}?) ((?:make|makes|build|builds|control|controls|hold|"
    r"holds|store|stores|carry|carries|contain|contains|produce|produces|cause|causes|help|helps|"
    r"turn|turns|break|breaks|let|lets|use|uses|has|have|keeps?|moves?|releases?)\b.{3,})$")


def _clean(text: str) -> str:
    return re.sub(r"[*_`]+", "", text).strip().rstrip(".")


def terms_from_notes(text: str) -> list[tuple[str, str, str]]:
    found, topic = [], ""
    for raw in text.splitlines():
        line = raw.strip()
        heading = re.match(r"^#{1,6}\s+(.+)$", line)
        if heading:
            topic = _clean(heading.group(1))[:60]
            continue
        if not line or set(line) <= set("|-: "):
            continue
        for pattern in PAIR_PATTERNS:
            m = pattern.match(line)
            if m:
                term, definition = _clean(m.group(1)), _clean(m.group(2))
                if term.lower() in ("term", "word") or len(term.split()) > 8:
                    break
                found.append((term, definition, topic))
                break
        else:
            for sentence in re.split(r"(?<=[.!?])\s+", line.lstrip("-*+ ")):
                bold = BOLD.search(sentence)
                plain = _clean(sentence)
                m = IS_SENTENCE.match(plain) or VERB_SPLIT.match(plain)
                if m:
                    found.append((m.group(1).strip(), m.group(2).strip().rstrip("."), topic))
                elif bold:
                    rest = _clean(sentence.replace(bold.group(0), "___"))
                    found.append((_clean(bold.group(1)), rest, topic))
    seen, unique = set(), []
    for term, definition, topic in found:
        if term.lower() not in seen and definition:
            seen.add(term.lower())
            unique.append((term[:200], definition[:900], topic))
    return unique


def terms_for_topic(prompt: str) -> list[tuple[str, str, str]]:
    low = prompt.lower()
    for key, bank in TOPICS.items():
        if key in low:
            return bank
    for word, key in ALIASES.items():
        if word in low:
            return TOPICS[key]
    name = prompt.split(",")[0].strip().title() or "This topic"
    return [
        (f"{name}", f"The subject of this sandbox set (no bank for '{name}', try photosynthesis, cells, World War 2, algebra, chemistry or Spanish)", "Overview"),
        ("Key term", f"A word you need to know to explain {name}", "Overview"),
        ("Cause", f"What makes something in {name} happen", "Reasoning"),
        ("Effect", f"What happens as a result in {name}", "Reasoning"),
        ("Example", f"A specific case that shows an idea from {name}", "Reasoning"),
        ("Evidence", f"Facts that support a claim about {name}", "Reasoning"),
    ]


# Words that carry meaning
def _words(text: str) -> set[str]:
    stop = {"the", "a", "an", "of", "and", "or", "to", "in", "is", "it", "that", "by", "for", "on",
            "with", "as", "are", "be", "from", "which", "its", "this", "at"}
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in stop and len(w) > 2}


def same_meaning(given: str, expected: str, accepted: list[str]) -> bool:
    for target in [expected, *accepted]:
        if check_typed(given, target) in ("right", "typo"):
            return True
        g, t = _words(given), _words(target)
        if t and len(g & t) / len(t) >= 0.5:
            return True
        if difflib.SequenceMatcher(None, given.lower(), target.lower()).ratio() >= 0.75:
            return True
    return False


def _stages(on_event, total: int) -> None:
    if on_event is None:
        return
    for stage in ("reading", "ideas"):
        on_event({"stage": stage})
        time.sleep(STAGE_DELAY)
    for done in range(0, total + 1, max(1, total // 4)):
        on_event({"stage": "writing", "done": min(done, total), "total": total})
        time.sleep(STAGE_DELAY / 2)
    on_event({"stage": "checking"})
    time.sleep(STAGE_DELAY)


# Request entry point
def study_generate(url, key, access_token, request, on_event=None):
    backend.uid(access_token)
    kind = request.get("type")
    if kind in ("flashcards", "learn"):
        return _make_set(request, on_event)
    if kind == "test":
        return _make_test(access_token, request, on_event)
    if kind == "grade":
        right = same_meaning(request.get("given", ""), request.get("expected", ""),
                             request.get("accepted") or [])
        time.sleep(STAGE_DELAY)
        return {"correct": right, "explanation": (
            "That says the same thing in other words." if right else
            f"That misses the key idea: {request.get('expected', '')}.")}
    if kind == "explain":
        time.sleep(STAGE_DELAY)
        return {"explanation": (
            f"The answer is \"{request.get('expected', '')}\". You wrote "
            f"\"{request.get('given', '')}\", which describes something else. "
            f"Link the prompt \"{request.get('prompt', '')[:80]}\" to that answer.")}
    raise SupabaseError("The study engine couldn't make that right now.", 400)


def _make_set(request: dict, on_event) -> dict:
    source = request.get("source") or {}
    options = request.get("options") or {}
    text = str(source.get("text") or "")
    # #fail triggers error screen
    if "#fail" in text.lower():
        _stages(on_event, 4)
        raise SupabaseError("The study engine couldn't make that right now. Try again.", 502)
    if source.get("kind") == "topic":
        terms = terms_for_topic(text)
    else:
        terms = terms_from_notes(text)
        if len(terms) < 2:
            raise SupabaseError(
                "No terms found in those notes. In the sandbox, write lines like "
                "'Term: definition' or 'Term - definition'.", 422)
    focus = str(options.get("focus") or "").lower()
    if focus:
        terms.sort(key=lambda t: focus not in f"{t[0]} {t[1]} {t[2]}".lower())
    terms = terms[: max(1, int(options.get("count") or 20))]
    _stages(on_event, len(terms))
    definitions = [d for _t, d, _p in terms]
    rng = random.Random(len(text))
    items = []
    for term, definition, topic in terms:
        others = [d for d in definitions if d != definition]
        rng.shuffle(others)
        items.append({"term": term, "definition": definition, "topic": topic,
                      "distractors": others[:3], "answers": [],
                      "explanation": f"{term}: {definition}.",
                      "source_ref": topic and f"Section: {topic}"})
    return {"title": "", "items": items}


def _make_test(access_token: str, request: dict, on_event) -> dict:
    options = request.get("options") or {}
    rows = backend.fetch_study_items("", "", access_token, str(request.get("set_id")))
    items = [StudyItem.from_row(r) for r in rows]
    weak = {t.lower() for t in options.get("weak_topics") or []}
    focus = {i.id for i in items if i.label.lower() in weak}
    questions = build_test(items, int(options.get("count") or 10),
                           list(options.get("types") or ["mc"]), focus_item_ids=focus)
    _stages(on_event, len(questions))
    out = []
    for q in questions:
        row = dataclasses.asdict(q)
        row["pairs"] = [{"left": a, "right": b} for a, b in q.pairs]
        out.append(row)
    return {"questions": out}


# Stand-in for the fetched passage
READING = {
    "title": "The Tell-Tale Heart", "author": "Edgar Allan Poe",
    "source": "https://www.gutenberg.org/ebooks/2148",
    "note": "A short story with a narrator you can't quite trust.",
    "text": "TRUE! nervous, very, very dreadfully nervous I had been and am; but why *will* you say "
            "that I am mad? The disease had sharpened my senses, not destroyed, not dulled them. "
            "Above all was the sense of hearing acute. I heard all things in the heaven and in the "
            "earth. I heard many things in hell. How, then, am I mad? Hearken! and observe how "
            "healthily, how calmly, I can tell you the whole story.\n\n"
            "It is impossible to say how first the idea entered my brain; but, once conceived, it "
            "haunted me day and night. Object there was none. Passion there was none. I loved the "
            "old man. He had never wronged me. He had never given me insult.",
    "questions": [{
        "question": "Why does the narrator say they can tell the story \"healthily\" and \"calmly\"?",
        "choices": ["To prove they aren't mad", "To comfort the old man",
                    "To show they have forgotten it", "To make the story shorter"],
        "answer": 0, "explanation": "It answers their own question, \"How, then, am I mad?\""}],
}


SKILLS = {"learn": ("Understanding {}", "concept"), "flashcards": ("Recalling {} terms", "recall"),
          "test": ("{} check", "test")}


# Bank topics shared out over the sections
def _sections(bank: list, count: int) -> list[tuple[str, list]]:
    topics: dict[str, list] = {}
    for row in bank:
        topics.setdefault(row[2], []).append(row)
    groups = list(topics.items())
    while len(groups) > count:
        (name, rows), (extra, more) = groups[-2], groups[-1]
        groups[-2:] = [(f"{name} and {extra.lower()}", rows + more)]
    return groups + [(f"{groups[i % len(groups)][0]} in depth", groups[i % len(groups)][1])
                     for i in range(count - len(groups))]


def _items(rows: list, bank: list, turn: int) -> list[dict]:
    items = []
    for term, meaning, _topic in rows:
        terms = [t for t, _d, _p in bank if t != term][turn:turn + 3]
        meanings = [d for _t, d, _p in bank if d != meaning][turn:turn + 3]
        items += [
            {"front": f"Which term fits this: {meaning}?", "back": term, "distractors": terms},
            {"front": f"What does \"{term}\" tell you?", "back": meaning, "distractors": meanings},
            {"front": f"A classmate mixed up {term} and {terms[0]}. What is {term}?",
             "back": meaning, "distractors": meanings}]
    start = turn * 2 % len(items)
    return (items[start:] + items[:start])[:7]


def _plan(request: dict, topic: str, bank: list) -> dict:
    modes = request.get("session_modes") or []
    sizes = request.get("sections") or [len(modes)]
    sessions, cards, questions = [], [], []
    for (name, rows), size in zip(_sections(bank, len(sizes)), sizes):
        for turn in range(size):
            level, mode = len(sessions), modes[len(sessions)]
            title, practice = SKILLS[mode]
            title = title.format(name if title.startswith("{") else name.lower())
            if turn > 1 and mode != "test":
                title, practice = f"Comparing {name.lower()} ideas", "compare"
            sessions.append({
                "title": title, "focus": f"Get {name.lower()} right without notes.", "mode": mode,
                "practice": practice, "section": name,
                "tasks": ["Answer every question once", "Redo the ones you missed"]})
            for item in _items(rows, bank, turn):
                if mode != "test":
                    cards.append({**item, "level": level})
                    continue
                choices = [item["back"], *item["distractors"]]
                random.Random(level).shuffle(choices)
                questions.append({"question": item["front"], "choices": choices, "level": level,
                                  "answer": choices.index(item["back"]),
                                  "explanation": f"The answer is {item['back']}."})
    return {"title": f"{topic.split(',')[0].strip().capitalize()} essentials",
            "summary": f"Work through {topic} one topic at a time, checking each before the next.",
            "sessions": sessions, "flashcards": cards, "practice_test": questions}


def _show_writing(on_event, topic: str, plan: dict) -> None:
    def say(**event) -> None:
        on_event(event)
        time.sleep(STAGE_DELAY / 2)

    say(step="materials", state="started")
    say(step="materials", state="finished", courses=1, assignments=2)
    say(step="levels", state="started")
    say(thought=f"The student wants {topic}, so each part of it gets its own section.")
    say(step="levels", named=plan["title"])
    sessions, shown = plan["sessions"], []
    for i, session in enumerate(sessions, start=1):
        if session["section"] not in shown:
            shown.append(session["section"])
            say(step="levels", section=session["section"])
        say(step="levels", done=i, total=len(sessions))
        say(step="levels", wrote=session["title"])
    say(step="levels", state="finished")
    say(step="questions", state="started")
    for i, name in enumerate(shown, start=1):
        say(step="questions", done=7 * len(sessions) * i // len(shown), total=7 * len(sessions))
        say(step="questions", section=name)
    say(step="questions", state="finished")


# Old plan engine
def generate_study_materials(url, key, access_token, request, on_event=None):
    time.sleep(STAGE_DELAY * 2)
    topic = request.get("topic") or request.get("title") or "the topic"
    bank = terms_for_topic(topic)
    # New test questions
    if request.get("action") == "questions":
        return {"practice_test": [
            {"question": f"A classmate says {t.lower()} means \"{o}\". What did they mix up?",
             "choices": [f"They gave the meaning of a different term; {t} is: {d}",
                         "Nothing, that is right", f"They mixed up {t} with its opposite",
                         f"They described where {t} is, not what it does"],
             "answer": 0, "explanation": d}
            for (t, d, _p), (_x, o, _y) in zip(bank, bank[1:] + bank[:1])
        ][:int(request.get("count") or 8)]}
    # #fail triggers error screen
    if "#fail" in topic.lower():
        raise SupabaseError("The study engine couldn't make materials right now. Try again.", 502)
    plan = _plan(request, topic, bank)
    if on_event is not None:
        _show_writing(on_event, topic, plan)
    return {
        **plan,
        "readings": [READING] if any(w in topic.lower() for w in ("story", "poe", "reading",
                                                                  "novel", "english")) else [],
    }
