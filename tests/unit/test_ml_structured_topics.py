"""Non-régression des sujets structurés et de la portée HTTP."""
import unittest
from ml.log_decision import analyze_log


class StructuredTopicTests(unittest.TestCase):
    def test_business_topic_with_rejected_sql(self):
        result = analyze_log(
            {"message": "Action task-created effectuée",
             "event": {"dataset": "saas.business", "action": "task-created"}},
            model_category="sql_normal", rejection_reason="low_category_similarity",
        )
        self.assertEqual(result["topic"], "business")
        self.assertEqual(result["decision"], "known_topic_only")
        self.assertIn("model_topic_conflict", result["reasons"])
        self.assertIsNone(result["confirmed_category"])

    def test_sql_duration_does_not_prove_success(self):
        result = analyze_log(
            {"message": "Requête SQL exécutée",
             "event": {"dataset": "saas.database", "duration": 55000000}},
            model_category="sql_cancelled", rejection_reason="small_result_margin",
        )
        self.assertEqual(result["topic"], "database")
        self.assertEqual(result["outcome"], "unknown")
        self.assertEqual(result["decision"], "known_topic_only")
        self.assertIsNone(result["confirmed_category"])

    def test_http_status_is_separate(self):
        result = analyze_log(
            {"message": "Requête HTTP traitée", "event": {"dataset": "saas.http"},
             "http": {"response": {"status_code": 200}}},
            model_category="sql_cancelled", rejection_reason="low_category_similarity",
        )
        self.assertEqual(result["topic"], "http")
        self.assertEqual(result["http_status_code"], 200)
        self.assertEqual(result["outcome"], "unknown")
        self.assertEqual(result["decision"], "known_topic_only")
        self.assertIsNone(result["confirmed_category"])

    def test_application_is_only_a_broad_family(self):
        result = analyze_log(
            {"message": "Traitement applicatif terminé",
             "event": {"dataset": "saas.application"}},
            model_category="report_ready", rejection_reason="small_result_margin",
        )
        self.assertEqual(result["topic"], "application")
        self.assertEqual(result["outcome"], "unknown")
        self.assertEqual(result["decision"], "known_topic_only")
        self.assertIsNone(result["confirmed_category"])

    def test_application_can_be_refined_by_explicit_auth_text(self):
        result = analyze_log(
            {"message": "Connexion autorisée pour utilisateur=demo depuis 192.0.2.25",
             "event": {"dataset": "saas.application"}},
            model_category="auth_failure", rejection_reason="small_result_margin",
        )
        self.assertEqual(result["topic"], "authentication")
        self.assertEqual(result["confirmed_category"], "auth_success")
        self.assertEqual(result["decision"], "confirmed_by_explicit_evidence")

    def test_unknown_topic_stays_unknown(self):
        result = analyze_log(
            {"message": "Un message non reconnu"}, model_category="sql_normal",
            rejection_reason="low_category_similarity",
        )
        self.assertEqual(result["decision"], "unknown_candidate")

    def test_conflicting_accepted_model_requires_review(self):
        result = analyze_log(
            {"message": "Requête HTTP traitée", "event": {"dataset": "saas.http"}},
            model_category="sql_normal",
        )
        self.assertEqual(result["decision"], "review_required")
        self.assertIsNone(result["confirmed_category"])


if __name__ == "__main__":
    unittest.main()
