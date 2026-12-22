# Offline starter plans

import re

from app.study import StudyPlan, level_days

MAX_IDEAS = 8

# Term, meaning, wrong answers
_CELLS = {
    "words": ("mitosis", "meiosis", "cell division", "cell cycle"),
    "cards": [
        ("Mitosis", "Division that makes two identical body cells",
         ["Division that makes four different sex cells", "Two cells joining into one",
          "Copying DNA without dividing"]),
        ("Meiosis", "Division that makes four sex cells with half the chromosomes",
         ["Division that makes two identical body cells", "Two sex cells joining into one",
          "Growth between two divisions"]),
        ("Interphase", "The stage when a cell grows and copies its DNA",
         ["The stage when chromosomes line up", "The stage when the cell splits in two",
          "The stage when chromatids are pulled apart"]),
        ("Metaphase", "The stage when chromosomes line up in the middle",
         ["The stage when DNA is copied", "The stage when two nuclei form",
          "The stage when chromatids are pulled apart"]),
        ("Anaphase", "The stage when chromatids are pulled apart",
         ["The stage when chromosomes line up in the middle", "The stage when DNA is copied",
          "The stage when two nuclei form"]),
        ("Crossing over", "Matching chromosomes swapping pieces of DNA",
         ["Chromosomes lining up in the middle", "A cell splitting its cytoplasm",
          "A sex cell joining another"]),
    ],
    "questions": [
        ("A skin cell with 46 chromosomes divides by mitosis. What does each new cell have?",
         ["46 chromosomes", "23 chromosomes", "92 chromosomes", "It varies"], 0,
         "Mitosis makes identical cells, so the number stays the same."),
        ("Why does meiosis need to halve the chromosome number?",
         ["So cells can grow faster", "So fertilisation restores the full number",
          "So DNA is never copied", "So body cells stay identical"], 1,
         "Two half sets join at fertilisation to make one full set."),
        ("A drug stops chromatids from separating. Which stage is blocked?",
         ["Interphase", "Metaphase", "Anaphase", "Telophase"], 2,
         "Chromatids are pulled apart in anaphase."),
        ("Which process helps make siblings genetically different?",
         ["Mitosis", "Crossing over", "Cytokinesis", "Interphase growth"], 1,
         "Crossing over mixes DNA between matching chromosomes in meiosis."),
    ],
}
_PHOTOSYNTHESIS = {
    "words": ("photosynthesis", "chloroplast", "chlorophyll"),
    "cards": [
        ("Photosynthesis", "Using light energy to make glucose from carbon dioxide and water",
         ["Breaking down glucose to release energy", "Moving water up from the roots",
          "Taking in oxygen to make water"]),
        ("Chlorophyll", "The green pigment that absorbs light",
         ["The sugar a plant stores", "The pore that lets gas in", "The tube that carries water"]),
        ("Chloroplast", "The part of the cell where photosynthesis happens",
         ["The part of the cell that holds DNA", "The part of the cell that releases energy",
          "The part of the cell that stores water"]),
        ("Stomata", "Tiny pores in a leaf that let gases in and out",
         ["Tubes that carry sugar", "Cells that absorb the most light", "Hairs that take in water"]),
        ("Light-dependent reactions", "The stage that makes ATP and releases oxygen",
         ["The stage that builds sugar from carbon dioxide", "The stage that breaks down glucose",
          "The stage that stores starch"]),
        ("Calvin cycle", "The stage that builds sugar from carbon dioxide",
         ["The stage that splits water", "The stage that releases oxygen",
          "The stage that absorbs light"]),
    ],
    "questions": [
        ("A plant is moved from bright light into the dark. What stops first?",
         ["The light-dependent reactions", "Respiration", "Water uptake by roots",
          "Starch breakdown"], 0, "Those reactions need light directly."),
        ("Where does the oxygen a plant releases come from?",
         ["Carbon dioxide", "Water", "Glucose", "Chlorophyll"], 1,
         "Water is split in the light-dependent reactions."),
        ("Why do most leaves look green?",
         ["They absorb mostly green light", "They reflect green light", "Glucose is green",
          "Water in the leaf is green"], 1, "Chlorophyll absorbs red and blue light best."),
        ("A leaf's stomata are blocked. Which ingredient runs short?",
         ["Light", "Chlorophyll", "Carbon dioxide", "Minerals"], 2,
         "Carbon dioxide enters through the stomata."),
    ],
}
_LINEAR = {
    "words": ("linear equation", "linear equations", "linear function", "linear functions",
              "slope", "slope-intercept", "systems of equations"),
    "cards": [
        ("Slope", "How much y changes when x goes up by 1",
         ["Where the line crosses the y-axis", "Where the line crosses the x-axis",
          "The distance between two points"]),
        ("y-intercept", "Where the line crosses the y-axis",
         ["Where the line crosses the x-axis", "How steep the line is",
          "The highest point on the line"]),
        ("Slope-intercept form", "y = mx + b", ["y - y1 = m(x - x1)", "Ax + By = C", "y = ax^2 + b"]),
        ("Point-slope form", "y - y1 = m(x - x1)", ["y = mx + b", "Ax + By = C", "y = m + bx1"]),
        ("Parallel lines", "Lines with the same slope that never meet",
         ["Lines that meet at a right angle", "Lines with the same y-intercept only",
          "Lines that meet at two points"]),
        ("Solution of a system", "The point that makes every equation true",
         ["The point where a line crosses the y-axis", "The sum of the two slopes",
          "Any point on either line"]),
    ],
    "questions": [
        ("A line passes through (0, 3) and (2, 7). What is its slope?",
         ["2", "3", "4", "5"], 0, "y goes up 4 while x goes up 2, and 4 / 2 = 2."),
        ("A gym charges $20 to join and $15 a month. Which equation gives the cost after x months?",
         ["y = 20x + 15", "y = 15x + 20", "y = 35x", "y = 15x - 20"], 1,
         "The monthly fee repeats, so it is the slope."),
        ("How many solutions do y = 2x + 1 and y = 2x - 4 share?",
         ["None", "One", "Two", "Infinitely many"], 0,
         "Same slope, different intercepts, so the lines never meet."),
        ("Solve 3x - 5 = 10.", ["x = 3", "x = 5", "x = 15", "x = 45"], 1,
         "Add 5 to get 3x = 15, then divide by 3."),
    ],
}
UNITS = (_CELLS, _PHOTOSYNTHESIS, _LINEAR)


def _unit_for(text: str) -> dict | None:
    low = text.lower()
    return next((unit for unit in UNITS
                 if any(re.search(rf"\b{re.escape(word)}\b", low) for word in unit["words"])),
                None)


def topic_ideas(topic: str) -> list[str]:
    parts = (p.strip(" .:-\t") for p in re.split(r"[,;\n]+|\.\s+", topic))
    return list(dict.fromkeys(p for p in parts if p))[:MAX_IDEAS] or ["this topic"]


def starter_materials(plan: StudyPlan) -> dict:
    count = len(level_days(plan.start_date, plan.due_date, plan.days_per_week, plan.pace))
    unit = _unit_for(f"{plan.title} {plan.topic}")
    if unit is not None:
        ideas = [term for term, _meaning, _wrong in unit["cards"]]
        made = {
            "summary": "A built-in starter unit. It doesn't use your course materials.",
            "flashcards": [{"front": term, "back": meaning, "distractors": wrong}
                           for term, meaning, wrong in unit["cards"]],
            "practice_test": [
                {"question": q, "choices": choices, "answer": answer, "explanation": why}
                for q, choices, answer, why in unit["questions"]],
        }
    else:
        # Prompts only, no quiz facts
        ideas = topic_ideas(plan.topic)
        made = {
            "summary": "Starter prompts made from your topic. Check your answers in your notes.",
            "modes": ["flashcards"],
            "flashcards": [card for idea in ideas for card in (
                {"front": f"Explain in your own words: {idea}",
                 "back": "Check your notes. Did you cover what it is, why it matters and "
                         "an example?"},
                {"front": f"Make up a test question about: {idea}",
                 "back": "Answer it without notes, then check it in your notes."},
            )],
            "practice_test": [],
        }
    made["starter"] = True
    made["sessions"] = [
        {"title": ideas[i % len(ideas)][:60],
         "focus": "Try it from memory first, then check.",
         "tasks": ["Write what you remember, without notes", "Check it and fix the gaps"]}
        for i in range(count)]
    return made
