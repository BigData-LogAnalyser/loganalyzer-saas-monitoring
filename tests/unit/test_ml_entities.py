"""Tests de l'extraction des entités techniques."""

import json
from pathlib import Path
import unittest

from ml.entities import extract_entities


ROOT = Path(__file__).resolve().parents[2]


class EntityExtractionTests(unittest.TestCase):
    def test_reference_examples(self):
        examples = json.loads(
            (ROOT / "generator/ml/nlp-entity-examples.json").read_text(
                encoding="utf-8"
            )
        )
        for example in examples:
            with self.subTest(example=example["id"]):
                self.assertEqual(
                    extract_entities(example["message"]),
                    example["expected_entities"],
                )

    def test_invalid_ip_and_version_are_not_ips(self):
        result = extract_entities(
            "Adresse 999.1.2.3 et version 8.19.0"
        )
        self.assertEqual(result["ips"], [])

    def test_duplicates_and_trailing_punctuation(self):
        result = extract_entities(
            "IP 192.0.2.10, puis 192.0.2.10. "
            "Voir https://example.org/status."
        )
        self.assertEqual(result["ips"], ["192.0.2.10"])
        self.assertEqual(
            result["urls"], ["https://example.org/status"]
        )

    def test_ipv6_is_normalized(self):
        result = extract_entities(
            "Adresse 2001:0db8:0000:0000:0000:0000:0000:0025"
        )
        self.assertEqual(result["ips"], ["2001:db8::25"])

    def test_username_requires_explicit_marker(self):
        result = extract_entities(
            "demo_user contacte demo@example.org ; USER=test_user"
        )
        self.assertEqual(result["usernames"], ["test_user"])
        self.assertEqual(result["emails"], ["demo@example.org"])

    def test_non_text_is_rejected(self):
        with self.assertRaises(TypeError):
            extract_entities(None)


if __name__ == "__main__":
    unittest.main()
