"""Tester les preuves structurées, les conflits et les abstentions."""

import unittest

from ml.log_decision import analyze_log


class LogDecisionTests(unittest.TestCase):
    def test_explicit_text_can_correct_model_suggestion(self):
        result = analyze_log(
            {"message": "Connexion autorisée"},
            model_category="auth_failure",
        )
        self.assertEqual(result["topic"], "authentication")
        self.assertEqual(result["outcome"], "success")
        self.assertEqual(result["confirmed_category"], "auth_success")
        self.assertEqual(result["suggested_category"], "auth_failure")

    def test_structured_authentication(self):
        result = analyze_log({
            "message": "Contrôle terminé",
            "event": {
                "category": ["authentication"],
                "outcome": "failure",
            },
        })
        self.assertEqual(result["confirmed_category"], "auth_failure")

    def test_structured_text_conflict_requires_review(self):
        result = analyze_log({
            "message": "Connexion refusée",
            "event": {
                "category": ["authentication"],
                "outcome": "success",
            },
        })
        self.assertEqual(result["decision"], "review_required")
        self.assertIsNone(result["confirmed_category"])
        self.assertIn("outcome_conflict", result["reasons"])

    def test_http_200_does_not_prove_auth_success(self):
        result = analyze_log({
            "message": "Réponse HTTP envoyée",
            "event": {"dataset": "saas.http"},
            "http": {"response": {"status_code": 200}},
        }, model_category="auth_success")
        self.assertEqual(result["topic"], "http")
        self.assertEqual(result["http_status_class"], "2xx")
        self.assertEqual(result["outcome"], "unknown")
        self.assertIsNone(result["confirmed_category"])

    def test_http_503_is_kept_separate(self):
        result = analyze_log({
            "message": "Service indisponible",
            "event": {"dataset": "saas.http"},
            "http": {"response": {"status_code": 503}},
        })
        self.assertEqual(result["http_status_class"], "5xx")
        self.assertIsNone(result["confirmed_category"])

    def test_semantic_suggestion_does_not_confirm_category(self):
        result = analyze_log(
            {"message": "La requête SQL a été annulée"},
            model_category="sql_slow",
        )
        self.assertEqual(result["decision"], "suggestion_only")
        self.assertIsNone(result["confirmed_category"])

    def test_rejection_is_a_candidate_not_proven_novelty(self):
        result = analyze_log(
            {"message": "La sauvegarde est bloquée"},
            model_category="sql_slow",
            rejection_reason="development_policy_rejection",
        )
        self.assertEqual(result["decision"], "unknown_candidate")
        self.assertIsNone(result["confirmed_category"])

    def test_conflicting_text_requires_review(self):
        result = analyze_log({
            "message": "Connexion refusée puis session ouverte",
        })
        self.assertEqual(result["decision"], "review_required")

    def test_subject_without_outcome_stays_undetermined(self):
        result = analyze_log({
            "message": "Requête en cours",
            "event": {"dataset": "saas.database"},
        })
        self.assertEqual(result["topic"], "database")
        self.assertEqual(result["outcome"], "unknown")
        self.assertEqual(result["decision"], "undetermined")

    def test_non_document_is_rejected(self):
        with self.assertRaises(TypeError):
            analyze_log(None)


if __name__ == "__main__":
    unittest.main()
