"""Reviewer fixtures requested by Fenju Fu (SparkLLM) on discussion #39.

Fixture A: one breaking + one compatible change sharing a single source line.
Scores whether both survive quote-based deduplication.

Fixture B: paraphrased negation (removed / ya no / deja de) to separate
validator flag errors from Spanish claim-splitter fragmentation, plus an
audit-format check proving `breaking=` no longer splits into isolated claims.
"""

import unittest

from src.audit import build_payload
from src.domain import (
    ChecklistItem,
    ChecklistResult,
    SourceDocument,
    SourceLine,
    ValidationError,
)
from src.source import parse_source
from src.validator import validate_draft


def _payload_item(item_id, title, affects, quote, breaking):
    return {
        "id": item_id,
        "title": title,
        "affects": affects,
        "source_quote": quote,
        "breaking": breaking,
    }


class SameLineBreakingFixtureTests(unittest.TestCase):
    """Two distinct changes can share one source line."""

    SOURCE_TEXT = (
        "cortiq 0.8.67 adds a native CUDA backend "
        "and removes the legacy Vulkan path."
    )

    def setUp(self):
        self.source = parse_source(self.SOURCE_TEXT)

    def test_both_distinct_quotes_survive_deduplication(self):
        raw = {
            "items": [
                _payload_item(
                    "C1",
                    "adds CUDA backend",
                    "CUDA backend",
                    "adds a native CUDA backend",
                    False,
                ),
                _payload_item(
                    "C2",
                    "removes legacy Vulkan path",
                    "Vulkan path",
                    "removes the legacy Vulkan path",
                    True,
                ),
            ]
        }
        outcome = validate_draft(raw, self.source)
        survival = len(outcome.items) / len(raw["items"])
        self.assertEqual(len(outcome.items), 2)
        self.assertEqual(survival, 1.0)
        # Both ground to the same line but keep distinct quotes.
        self.assertEqual(outcome.items[0].line_start, 1)
        self.assertEqual(outcome.items[1].line_start, 1)
        self.assertNotEqual(
            outcome.items[0].source_quote, outcome.items[1].source_quote
        )
        # Breaking flags are preserved side by side for human review.
        flags = {item.id: item.breaking for item in outcome.items}
        self.assertEqual(flags, {"C1": False, "C2": True})
        self.assertEqual(outcome.warnings, ())

    def test_duplicate_quote_still_drops_to_half(self):
        quote = "adds a native CUDA backend"
        raw = {
            "items": [
                _payload_item("C1", "adds CUDA backend", "CUDA backend", quote, False),
                _payload_item("C2", "otra afirmacion", "CUDA backend", quote, False),
            ]
        }
        outcome = validate_draft(raw, self.source)
        survival = len(outcome.items) / len(raw["items"])
        self.assertEqual(len(outcome.items), 1)
        self.assertEqual(survival, 0.5)
        self.assertTrue(any("duplicate" in w for w in outcome.warnings))


class ParaphrasedNegationFixtureTests(unittest.TestCase):
    """Separate validator flag errors from Spanish splitter fragmentation."""

    def test_paraphrased_removed_triggers_negation_guard(self):
        source = parse_source("The legacy Vulkan path was removed in cortiq 0.8.67.")
        bad = {
            "items": [
                _payload_item(
                    "C1",
                    "El motor soporta Vulkan legacy",
                    "motor Vulkan",
                    "was removed in cortiq 0.8.67",
                    False,
                )
            ]
        }
        with self.assertRaisesRegex(ValidationError, "negation inverted"):
            validate_draft(bad, source)

    def test_spanish_paraphrase_ya_no_triggers_guard(self):
        source = parse_source("La ruta Vulkan ya no tiene soporte en cortiq 0.8.67.")
        bad = {
            "items": [
                _payload_item(
                    "C1",
                    "El motor soporta Vulkan",
                    "motor Vulkan",
                    "ya no tiene soporte en cortiq 0.8.67",
                    False,
                )
            ]
        }
        with self.assertRaisesRegex(ValidationError, "negation inverted"):
            validate_draft(bad, source)

    def test_spanish_deja_de_triggers_negation_guard(self):
        source = parse_source("La funcion deja de funcionar en cortiq 0.8.67.")
        bad = {
            "items": [
                _payload_item(
                    "C1",
                    "La funcion funciona",
                    "motor",
                    "deja de funcionar en cortiq 0.8.67",
                    False,
                )
            ]
        }
        with self.assertRaisesRegex(ValidationError, "negation inverted"):
            validate_draft(bad, source)

    def test_no_longer_supported_triggers_guard(self):
        source = parse_source("The old path is no longer supported in cortiq 0.8.67.")
        bad = {
            "items": [
                _payload_item(
                    "C1",
                    "The old path works",
                    "path",
                    "is no longer supported in cortiq 0.8.67",
                    False,
                )
            ]
        }
        with self.assertRaisesRegex(ValidationError, "negation inverted"):
            validate_draft(bad, source)

    def test_deprecated_but_still_supported_is_not_rejected(self):
        source = parse_source(
            "The feature is deprecated but remains supported in cortiq 0.8.67."
        )
        good = {
            "items": [
                _payload_item(
                    "C1",
                    "The feature remains supported",
                    "motor",
                    "is deprecated but remains supported in cortiq 0.8.67",
                    False,
                )
            ]
        }
        outcome = validate_draft(good, source)
        self.assertEqual(len(outcome.items), 1)

    def test_negation_without_contrary_affirmation_is_accepted(self):
        source = parse_source("The legacy path was removed in cortiq 0.8.67.")
        good = {
            "items": [
                _payload_item(
                    "C1",
                    "Removes legacy path",
                    "legacy path",
                    "was removed in cortiq 0.8.67",
                    True,
                )
            ]
        }
        outcome = validate_draft(good, source)
        self.assertEqual(len(outcome.items), 1)
        self.assertTrue(outcome.items[0].breaking)

    def test_concession_does_not_neutralize_explicit_negation(self):
        source = parse_source(
            "The old path is no longer supported, but remains deprecated "
            "in cortiq 0.8.67."
        )
        bad = {
            "items": [
                _payload_item(
                    "C1",
                    "The old path works",
                    "path",
                    "is no longer supported, but remains deprecated in cortiq 0.8.67",
                    False,
                )
            ]
        }
        # remains + NEG (deprecated) is not a conceded affirm, so it rejects.
        with self.assertRaisesRegex(ValidationError, "negation inverted"):
            validate_draft(bad, source)

    def test_audit_answer_keeps_breaking_inside_single_claim(self):
        source = SourceDocument(
            name="release_notes.txt",
            url="https://example.invalid/notes",
            lines=(
                SourceLine(1, "cortiq 0.8.67 adds a native CUDA backend."),
                SourceLine(2, "The legacy Vulkan path was removed in cortiq 0.8.67."),
            ),
        )
        result = ChecklistResult(
            source_name=source.name,
            items=(
                ChecklistItem(
                    id="C1",
                    title="adds CUDA backend",
                    affects="CUDA backend",
                    source_quote="cortiq 0.8.67 adds a native CUDA backend.",
                    breaking=False,
                    line_start=1,
                    line_end=1,
                ),
                ChecklistItem(
                    id="C2",
                    title="removes legacy Vulkan path",
                    affects="Vulkan path",
                    source_quote="The legacy Vulkan path was removed in cortiq 0.8.67.",
                    breaking=True,
                    line_start=2,
                    line_end=2,
                ),
            ),
            raw_output="",
        )
        payload = build_payload(result, source)
        answer = payload["answer"]
        # Commas keep each item atomic for the skill splitter (CLAIM_BOUNDARY
        # splits on ';' and newlines, not on commas).
        self.assertNotIn("; breaking=", answer)
        self.assertIn(", breaking=", answer)
        lines = answer.splitlines()
        self.assertEqual(len(lines), 2)
        for line, item in zip(lines, result.items):
            self.assertIn(item.id, line)
            self.assertIn(f"breaking={item.breaking}", line)


if __name__ == "__main__":
    unittest.main(verbosity=2)
