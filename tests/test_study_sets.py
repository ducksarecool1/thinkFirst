import io
import json
import random
import tempfile
import unittest
import zipfile
from datetime import date, datetime, timedelta, timezone
from email.message import Message
from pathlib import Path
from unittest import mock

from app import study_import
from app.services import supabase_client
from app.study_sets import (
    MASTERED, FlashcardRun, ItemProgress, LearnRun, StudyAssignment, StudyItem, StudySet,
    StudySubmission, TestQuestion, assignment_form_problem, assignment_report, assignment_status,
    build_test, check_typed, due_for_review, grade_question, items_from_engine,
    mastery_summary, missed_item_ids, questions_from_engine, rate, review_order, set_mastery,
    study_streak, test_score, weak_topics,
)

NOW = datetime(2026, 3, 2, 9, 0, tzinfo=timezone.utc)
ROOT = Path(__file__).resolve().parent.parent


def deck(n: int = 5) -> list[StudyItem]:
    return [StudyItem(term=f"Term {i}", definition=f"Meaning number {i}", id=str(i + 1),
                      set_id="9", topic="Odd" if i % 2 else "Even") for i in range(n)]


class TestSpacedRepetition(unittest.TestCase):
    def test_good_steps_up_one_then_three_days_then_by_ease(self) -> None:
        p = ItemProgress("1", "9")
        rate(p, "good", NOW)
        self.assertEqual(p.interval_days, 1.0)
        self.assertEqual(p.due_at, NOW + timedelta(days=1))
        rate(p, "good", NOW)
        self.assertEqual(p.interval_days, 3.0)
        rate(p, "good", NOW)
        self.assertAlmostEqual(p.interval_days, 3.0 * 2.5)
        self.assertEqual((p.reps, p.correct, p.lapses), (3, 3, 0))
        self.assertEqual(p.mastery, 1)  # Recall counts as recognised

    def test_again_resets_and_counts_a_lapse(self) -> None:
        p = ItemProgress("1", "9")
        rate(p, "good", NOW)
        rate(p, "again", NOW)
        self.assertEqual((p.reps, p.lapses, p.wrong), (0, 1, 1))
        self.assertEqual(p.due_at, NOW + timedelta(minutes=1))
        self.assertLess(p.ease, 2.5)

    def test_easy_beats_good_and_raises_ease(self) -> None:
        good, easy = ItemProgress("1"), ItemProgress("2")
        rate(good, "good", NOW)
        rate(easy, "easy", NOW)
        self.assertGreater(easy.interval_days, good.interval_days)
        self.assertGreater(easy.ease, good.ease)
        hard = rate(ItemProgress("3"), "hard", NOW)
        self.assertLess(hard.interval_days, good.interval_days)

    def test_unknown_rating_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            rate(ItemProgress("1"), "great", NOW)

    def test_review_order_puts_due_cards_first_then_new(self) -> None:
        items = deck(3)
        progress = {
            "1": ItemProgress("1", "9", due_at=NOW + timedelta(days=2)),
            "3": ItemProgress("3", "9", due_at=NOW - timedelta(hours=1), starred=True),
        }
        self.assertEqual(review_order(items, progress, NOW), [2, 1, 0])
        self.assertEqual(review_order(items, progress, NOW, starred_only=True), [2])
        self.assertEqual([p.item_id for p in due_for_review(list(progress.values()), NOW)], ["3"])


class TestFlashcardRun(unittest.TestCase):
    def test_again_comes_back_and_the_pass_ends_when_all_are_remembered(self) -> None:
        run = FlashcardRun(deck(4), {}, now=NOW)
        first = run.current
        run.flip()
        self.assertTrue(run.flipped)
        run.rate("again", NOW)
        self.assertFalse(run.flipped)
        self.assertIn(int(first.id) - 1, run.order)  # Still in pass
        seen = 0
        while not run.finished and seen < 20:
            run.rate("good", NOW)
            seen += 1
        self.assertTrue(run.finished)
        self.assertEqual(run.remembered, 4)
        self.assertEqual(run.rated, 5)

    def test_hard_goes_to_the_end(self) -> None:
        run = FlashcardRun(deck(3), {}, now=NOW)
        first = run.order[0]
        run.rate("hard", NOW)
        self.assertEqual(run.order[-1], first)

    def test_star_and_starred_only(self) -> None:
        items = deck(3)
        progress: dict = {}
        run = FlashcardRun(items, progress, now=NOW)
        self.assertTrue(run.toggle_star(items[1]))
        starred = FlashcardRun(items, progress, starred_only=True, now=NOW)
        self.assertEqual([starred.current.id], ["2"])
        self.assertTrue(FlashcardRun(items, {}, starred_only=True).finished)

    def test_shuffle_and_moving(self) -> None:
        run = FlashcardRun(deck(5), {}, now=NOW)
        run.shuffle(random.Random(3))
        self.assertEqual(sorted(run.order), [0, 1, 2, 3, 4])
        run.move(10)
        self.assertEqual(run.position, 4)
        run.move(-10)
        self.assertEqual(run.position, 0)


class TestLearn(unittest.TestCase):
    def test_ladder_goes_choice_then_true_false_then_typed(self) -> None:
        items = deck(4)
        progress: dict = {}
        run = LearnRun(items, progress, seed=1)
        run.start_round()
        kinds = {}
        for _ in range(40):
            q = run.next_question()
            if q is None:
                break
            level = run.level(q.index)
            kinds.setdefault(level, set()).add(q.kind)
            if q.kind == "mc":
                self.assertIn(q.answer, q.choices)
                self.assertEqual(len(set(q.choices)), len(q.choices))
            run.answer(q, True, NOW)
        self.assertEqual(kinds, {0: {"mc"}, 1: {"tf"}, 2: {"typed"}})
        self.assertTrue(run.finished)
        self.assertEqual(run.counts(), (0, 0, 4))

    def test_wrong_moves_down_and_requeues(self) -> None:
        items = deck(4)
        progress = {"1": ItemProgress("1", "9", mastery=2)}
        run = LearnRun(items, progress, seed=2)
        run.start_round()
        self.assertEqual(run.queue[0], 0)  # Partway-up terms first
        q = run.next_question()
        self.assertEqual(q.kind, "typed")
        outcome = run.answer(q, False, NOW)
        self.assertEqual((outcome.before, outcome.after), (2, 1))
        self.assertIn(0, run.queue)
        self.assertEqual(progress["1"].wrong, 1)
        self.assertEqual(run.counts(), (3, 1, 0))

    def test_mastered_now(self) -> None:
        progress = {"1": ItemProgress("1", "9", mastery=2)}
        run = LearnRun(deck(1), progress, seed=0)
        run.start_round()
        outcome = run.answer(run.next_question(), True, NOW)
        self.assertTrue(outcome.mastered_now)
        self.assertEqual(progress["1"].mastery, MASTERED)
        self.assertTrue(run.round_done)


class TestTypedAnswers(unittest.TestCase):
    def test_tolerant_checking(self) -> None:
        self.assertEqual(check_typed("  photosynthesis. ", "Photosynthesis"), "right")
        self.assertEqual(check_typed("photosynthsis", "Photosynthesis"), "typo")
        self.assertEqual(check_typed("", "Photosynthesis"), "blank")
        self.assertEqual(check_typed("making food from light", "Photosynthesis"), "unsure")
        self.assertEqual(check_typed("RNA", "DNA", accepted=["rna"]), "right")


class TestPracticeTests(unittest.TestCase):
    def test_built_from_terms_with_every_type(self) -> None:
        items = deck(6)
        types = ["mc", "tf", "matching", "short", "written"]
        questions = build_test(items, 10, types, random.Random(4))
        self.assertTrue(1 <= len(questions) <= 10)
        self.assertTrue({q.type for q in questions} <= set(types))
        for q in questions:
            self.assertIsNotNone(TestQuestion.from_dict(q.to_dict()), q)

    def test_weak_items_come_first(self) -> None:
        questions = build_test(deck(8), 3, ["short"], random.Random(1), focus_item_ids={"7"})
        self.assertEqual(questions[0].item_id, "7")

    def test_grading_scores_and_weak_topics(self) -> None:
        mc = TestQuestion("mc", "Q1", ["a", "b"], answer_index=1, topic="Cells", item_id="1")
        tf = TestQuestion("tf", "Q2", answer_bool=False, topic="Cells", item_id="2")
        match = TestQuestion("matching", "Q3", pairs=[("x", "1"), ("y", "2")], topic="Maps")
        short = TestQuestion("short", "Q4", answer_text="Nucleus", topic="Genes", item_id="4")
        written = TestQuestion("written", "Q5", answer_text="An essay", topic="Genes")
        results = [
            grade_question(mc, 0), grade_question(tf, False),
            grade_question(match, {"x": "1", "y": "1"}), grade_question(short, "nucleous"),
            grade_question(written, "Something"),
        ]
        self.assertEqual([r.credit for r in results], [0.0, 1.0, 0.5, 1.0, None])
        self.assertTrue(results[4].pending)
        results[4].credit = 0.0  # Engine said no
        self.assertEqual(test_score(results), (50.0, 2, 5))
        self.assertEqual(weak_topics(results), [("Maps", 0, 1), ("Cells", 1, 2), ("Genes", 1, 2)])
        self.assertEqual(missed_item_ids(results), {"1"})

    def test_engine_output_is_checked(self) -> None:
        questions = questions_from_engine({"questions": [
            {"type": "mc", "prompt": "Q", "choices": ["a", "b"], "answer_index": 5},
            {"type": "tf", "prompt": "Q", "answer_bool": True},
            {"type": "essay", "prompt": "Q"},
            {"type": "short", "prompt": "Q"},
        ]})
        self.assertEqual([q.type for q in questions], ["tf"])
        items = items_from_engine({"items": [
            {"term": "A", "definition": "first", "distractors": ["first", "other"]},
            {"term": "a", "definition": "again"},
            {"term": "", "definition": "no term"},
        ]})
        self.assertEqual([(i.term, i.distractors) for i in items], [("A", ["other"])])


class TestAssignments(unittest.TestCase):
    def assignment(self, **extra) -> StudyAssignment:
        return StudyAssignment(**{"id": "1", "set_id": "9", "course_id": "c", "title": "Cells",
                                  "due_at": NOW + timedelta(days=1), **extra})

    def test_status(self) -> None:
        a = self.assignment()
        self.assertEqual(assignment_status(a, None, NOW), "not_started")
        going = StudySubmission("1", "s", status="in_progress")
        self.assertEqual(assignment_status(a, going, NOW), "in_progress")
        self.assertEqual(assignment_status(a, going, NOW + timedelta(days=2)), "overdue")
        done = StudySubmission("1", "s", status="complete")
        self.assertEqual(assignment_status(a, done, NOW + timedelta(days=2)), "complete")

    def test_who_its_for_and_what_counts(self) -> None:
        a = self.assignment(student_ids=["s1"], modes=["flashcards", "test"], min_score=90)
        self.assertTrue(a.is_for("s1"))
        self.assertFalse(a.is_for("s2"))
        self.assertTrue(self.assignment().is_for("anyone"))
        self.assertEqual(a.requirement_text(),
                         "Review every flashcard and score 90% or more on a practice test.")

    def test_form_problems(self) -> None:
        later = NOW + timedelta(days=1)
        self.assertEqual(assignment_form_problem("Cells", ["c"], later, ["learn"], "80", NOW), "")
        self.assertIn("class", assignment_form_problem("Cells", [], later, ["learn"], "80", NOW))
        self.assertTrue(assignment_form_problem("Cells", ["c"], later, [], "80", NOW))
        self.assertTrue(assignment_form_problem("Cells", ["c"], later, ["test"], "150", NOW))
        self.assertTrue(assignment_form_problem("Cells", ["c"], NOW - timedelta(days=1),
                                                ["learn"], "80", NOW))
        self.assertTrue(assignment_form_problem("", ["c"], later, ["learn"], "80", NOW))

    def test_report(self) -> None:
        a = self.assignment()
        items = deck(3)
        roster = [("s1", "Ana"), ("s2", "Ben"), ("s3", "Cy")]
        subs = [StudySubmission("1", "s1", status="complete", best_score=90.0),
                StudySubmission("1", "s2", status="in_progress", best_score=70.0)]
        progress = [ItemProgress("2", "9", wrong=3, user_id="s2"),
                    ItemProgress("2", "9", wrong=1, user_id="s3"),
                    ItemProgress("3", "9", wrong=1, user_id="s1"),
                    ItemProgress("1", "9", wrong=9, user_id="teacher")]
        report = assignment_report(a, roster, subs, items, progress, NOW)
        self.assertEqual([s.name for s in report.students], ["Cy", "Ben", "Ana"])
        self.assertAlmostEqual(report.completion_rate, 1 / 3)
        self.assertEqual(report.average_score, 80.0)
        self.assertEqual([(i.id, who, wrong) for i, who, wrong in report.missed],
                         [("2", 2, 4), ("3", 1, 1)])
        self.assertEqual(report.count("not_started"), 1)


class TestDashboardNumbers(unittest.TestCase):
    def test_streak(self) -> None:
        today = date(2026, 3, 2)
        days = {today - timedelta(days=n) for n in (1, 2, 3, 5)}
        self.assertEqual(study_streak(days, today), 3)  # Today pending still counts
        self.assertEqual(study_streak(days | {today}, today), 4)
        self.assertEqual(study_streak(set(), today), 0)

    def test_mastery(self) -> None:
        sets = [StudySet("A", id="1", item_count=4), StudySet("B", id="2", item_count=0)]
        progress = [ItemProgress("a", "1", mastery=3), ItemProgress("b", "1", mastery=2),
                    ItemProgress("c", "7", mastery=3)]
        self.assertEqual(mastery_summary(sets, progress), (1, 4))
        self.assertEqual(set_mastery(sets[0], progress), 0.25)
        self.assertEqual(set_mastery(sets[1], progress), 0.0)


class TestImportingNotes(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def test_markdown_comes_through_as_written(self) -> None:
        notes = "# Cells\n\n- The **nucleus** holds DNA\n- $E = mc^2$\n"
        path = self.folder / "cells.md"
        path.write_text(notes, encoding="utf-8")
        text, cut = study_import.read_notes(path)
        self.assertEqual(text.strip(), notes.strip())
        self.assertFalse(cut)

    def test_word_headings_and_lists_become_markdown(self) -> None:
        w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        body = (
            f'<w:document {w}><w:body>'
            '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Cells</w:t></w:r></w:p>'
            '<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/></w:numPr></w:pPr>'
            '<w:r><w:t>Nucleus holds </w:t></w:r><w:r><w:t>DNA</w:t></w:r></w:p>'
            '<w:p><w:r><w:t>Plain line about how cells divide by mitosis</w:t></w:r></w:p>'
            '</w:body></w:document>'
        )
        path = self.folder / "cells.docx"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("word/document.xml", body)
        text, _cut = study_import.read_notes(path)
        self.assertIn("# Cells", text)
        self.assertIn("- Nucleus holds DNA", text)
        self.assertIn("Plain line", text)

    def test_long_notes_are_cut_and_odd_files_refused(self) -> None:
        path = self.folder / "long.txt"
        path.write_text("word " * 40_000, encoding="utf-8")
        text, cut = study_import.read_notes(path)
        self.assertTrue(cut)
        self.assertLessEqual(len(text), study_import.MAX_SOURCE_CHARS)
        with self.assertRaises(study_import.ImportProblem):
            study_import.read_notes(self.folder / "missing.md")
        odd = self.folder / "picture.png"
        odd.write_bytes(b"\x89PNG")
        with self.assertRaises(study_import.ImportProblem):
            study_import.read_notes(odd)


class TestEngineReplies(unittest.TestCase):
    def ask(self, body: bytes, kind: str) -> tuple[dict, list[dict]]:
        reply = io.BytesIO(body)
        reply.headers = Message()
        reply.headers["Content-Type"] = kind
        events: list[dict] = []
        with mock.patch("urllib.request.urlopen", return_value=reply):
            made = supabase_client.generate_study_materials(
                "https://example.test", "key", "token", {"topic": "Slope"}, events.append)
        return made, events

    def test_streamed_reply_reports_progress_then_the_plan(self) -> None:
        lines = [{"step": "cards", "done": 1, "total": 2}, {"result": {"summary": "s"}}]
        body = "\n".join(map(json.dumps, lines)).encode()
        self.assertEqual(self.ask(body, "application/x-ndjson"), ({"summary": "s"}, lines[:1]))

    def test_plain_reply_from_an_older_engine_still_works(self) -> None:
        self.assertEqual(self.ask(b'{"summary": "s"}', "application/json"), ({"summary": "s"}, []))

    def test_broken_replies_are_explained(self) -> None:
        for body, kind in ((b"{oops", "application/json"), (b"", "application/x-ndjson"),
                           (b'{"error": "No", "status": 429}', "application/x-ndjson")):
            with self.subTest(body=body), self.assertRaises(supabase_client.SupabaseError):
                self.ask(body, kind)


class TestTheKeyStaysOnTheServer(unittest.TestCase):

    def test_no_client_file_mentions_openrouter_or_a_key(self) -> None:
        client_files = [*ROOT.joinpath("app").rglob("*.py"), ROOT / "main.py"]
        client_files += [p for p in ROOT.glob(".env*") if p.is_file()]
        for path in client_files:
            if not path.exists():
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            self.assertNotIn("sk-or-", text, path)  # OpenRouter key prefix
            self.assertNotIn("OPENROUTER_API_KEY", text, path)
            self.assertNotIn("openrouter.ai", text.lower(), path)

    def test_the_function_reads_the_key_from_secrets_and_never_sends_it_back(self) -> None:
        functions = ROOT / "supabase/functions"
        shared = (functions / "study-engine/openrouter.ts").read_text(encoding="utf-8")
        source = (functions / "study-generate/index.ts").read_text(encoding="utf-8")
        engine = (functions / "study-engine/index.ts").read_text(encoding="utf-8")
        for text in (shared, source, engine):
            self.assertNotIn("sk-or-", text)
        # Only the shared caller reads it
        code = [line for line in shared.splitlines() if not line.strip().startswith("//")]
        reads = [line for line in code if 'Deno.env.get("OPENROUTER_API_KEY")' in line]
        self.assertEqual(len(reads), 1)
        for text in (source, engine):
            self.assertNotIn('get("OPENROUTER_API_KEY")', text)
            self.assertNotIn('env("OPENROUTER_API_KEY")', text)
        # Used only in Authorization
        uses = [line.strip() for line in code if "${key}" in line]
        self.assertEqual(uses, ["Authorization: `Bearer ${key}`,"])
        # Fixed error message only
        self.assertIn("The study engine couldn't make that right now", source)
        self.assertNotIn("error: String(error)", source)
        self.assertNotIn("error.message", source.replace("error: error.message, status", ""))

    def test_requests_cap_the_reply_and_the_reasoning(self) -> None:
        shared = (ROOT / "supabase/functions/study-engine/openrouter.ts").read_text(encoding="utf-8")
        self.assertIn("max_tokens: MAX_TOKENS", shared)
        self.assertIn('reasoning: { effort: request.effort ?? "low", exclude: !request.think }', shared)


if __name__ == "__main__":
    unittest.main()
