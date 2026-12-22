"""Tests for scripts/clean_unicode.py, the sanitize-data step."""

import tempfile
import unittest
from pathlib import Path

import yaml

from scripts import clean_unicode


class NormalizeYamlTextTests(unittest.TestCase):
    """Typographic characters are replaced without breaking YAML quoting."""

    def assert_round_trip(self, original: str, expected_text: str) -> None:
        normalized, _ = clean_unicode.normalize_yaml_text(original)
        self.assertEqual(normalized, expected_text)
        clean_unicode.check_yaml_normalization(original, normalized)

    def test_apostrophe_in_single_quoted_scalar_is_doubled(self):
        original = (
            "ref_title: 'PDON: Parkinson\u2019s disease ontology for representation and modeling\n"
            "  of the Parkinson\u2019s disease knowledge domain'\n"
        )
        expected = (
            "ref_title: 'PDON: Parkinson''s disease ontology for representation and modeling\n"
            "  of the Parkinson''s disease knowledge domain'\n"
        )
        self.assert_round_trip(original, expected)
        self.assertEqual(
            yaml.safe_load(expected)["ref_title"],
            "PDON: Parkinson's disease ontology for representation and modeling "
            "of the Parkinson's disease knowledge domain",
        )

    def test_curly_double_quote_in_double_quoted_scalar_is_escaped(self):
        original = 'title: "The \u201cbest\u201d model"\n'
        self.assert_round_trip(original, 'title: "The \\"best\\" model"\n')

    def test_apostrophe_in_double_quoted_scalar_and_plain_scalar(self):
        original = 'a: "O\u2019Neil"\nb:\n- O\u2019Donnell LJ\n'
        self.assert_round_trip(original, "a: \"O'Neil\"\nb:\n- O'Donnell LJ\n")

    def test_dashes_inside_single_quoted_scalar(self):
        original = "t: 'Foresight\u2014a model \u2013 part two'\n"
        self.assert_round_trip(original, "t: 'Foresight--a model - part two'\n")

    def test_plain_scalar_that_would_become_quoted_is_rejected(self):
        original = "t: \u2018quoted\u2019 word\n"
        normalized, _ = clean_unicode.normalize_yaml_text(original)
        with self.assertRaises(clean_unicode.UnsafeNormalizationError):
            clean_unicode.check_yaml_normalization(original, normalized)

    def test_change_that_still_parses_but_alters_data_is_rejected(self):
        # "- \u2013 item" would become "- - item", a nested list.
        original = "items:\n- \u2013 item\n"
        normalized, _ = clean_unicode.normalize_yaml_text(original)
        yaml.safe_load(normalized)  # still parses
        with self.assertRaisesRegex(
            clean_unicode.UnsafeNormalizationError, "different data"
        ):
            clean_unicode.check_yaml_normalization(original, normalized)

    def test_text_without_typographic_characters_is_unchanged(self):
        original = "name: plain\nlist:\n- 'it''s fine'\n"
        normalized, replaced = clean_unicode.normalize_yaml_text(original)
        self.assertEqual(normalized, original)
        self.assertFalse(replaced)


class ProcessPathTests(unittest.TestCase):
    """process_path writes safe results and leaves unsafe files untouched."""

    def write(self, directory: str, text: str) -> Path:
        path = Path(directory) / "data.yaml"
        path.write_text(text, encoding="utf-8")
        return path

    def test_safe_file_is_rewritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write(tmp, "t: 'Parkinson\u2019s'\n")
            report = clean_unicode.process_path(path, dry_run=False)
            self.assertIsNone(report["error"])
            self.assertTrue(report["changed"])
            self.assertEqual(path.read_text(encoding="utf-8"), "t: 'Parkinson''s'\n")

    def test_unsafe_file_is_not_written(self):
        original = "t: \u2018quoted\u2019 word\n"
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write(tmp, original)
            report = clean_unicode.process_path(path, dry_run=False)
            self.assertIn("lines 1", report["error"])
            self.assertFalse(report["changed"])
            self.assertEqual(path.read_text(encoding="utf-8"), original)

    def test_main_returns_2_for_unsafe_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write(tmp, "t: \u2018quoted\u2019 word\n")
            self.assertEqual(clean_unicode.main([str(path)]), 2)


if __name__ == "__main__":
    unittest.main()
