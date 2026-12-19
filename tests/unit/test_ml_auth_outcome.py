"""Vérifier les décisions et les abstentions du contrôle d'authentification."""

import unittest

from ml.auth_outcome import detect_auth_outcome


class AuthOutcomeTests(unittest.TestCase):
    def assert_outcome(self, message, expected):
        result = detect_auth_outcome(message)
        self.assertEqual(result["outcome"], expected, result)

    def test_opposite_outcomes(self):
        self.assert_outcome("Connexion autorisée", "success")
        self.assert_outcome("Connexion refusée", "failure")

    def test_negated_authorization(self):
        self.assert_outcome("Connexion non autorisée", "failure")
        self.assert_outcome("Accès non autorisé", "failure")

    def test_negated_refusal_is_not_assumed_success(self):
        self.assert_outcome("Connexion non refusée", "unknown")

    def test_authentication_variants(self):
        self.assert_outcome(
            "Authentification validée pour utilisateur=alice", "success"
        )
        self.assert_outcome(
            "Échec d'authentification pour utilisateur=bob", "failure"
        )

    def test_session_failure(self):
        self.assert_outcome(
            "L'utilisateur ne parvient pas à ouvrir sa session", "failure"
        )

    def test_conflicting_results(self):
        result = detect_auth_outcome(
            "Connexion refusée puis session ouverte"
        )
        self.assertEqual(result["outcome"], "unknown")
        self.assertEqual(result["reason"], "conflicting_outcomes")

    def test_hypothetical_result(self):
        self.assert_outcome(
            "Si la connexion est refusée, réessayer", "unknown"
        )

    def test_unsupported_negation(self):
        self.assert_outcome("Session pas ouverte", "unknown")
        self.assert_outcome("Aucun échec d'authentification", "unknown")

    def test_other_topic(self):
        result = detect_auth_outcome("Notification acceptée")
        self.assertIsNone(result["topic"])
        self.assertEqual(result["outcome"], "unknown")

    def test_no_result(self):
        self.assert_outcome("Connexion en cours", "unknown")

    def test_evidence_is_available(self):
        result = detect_auth_outcome("Connexion refusée")
        self.assertTrue(result["evidence"])

    def test_non_text_rejected(self):
        with self.assertRaises(TypeError):
            detect_auth_outcome(None)


if __name__ == "__main__":
    unittest.main()
