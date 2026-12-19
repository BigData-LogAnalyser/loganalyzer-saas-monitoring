import unittest

from ml.recurrence import group_document, message_template


def document(message, service="demo-service"):
    return {
        "message": message,
        "service": {"name": service},
        "event": {"dataset": "saas.application"},
    }


class RecurrenceTests(unittest.TestCase):
    def test_user_and_ip_changes_keep_same_group(self):
        first = document(
            "Connexion refusée pour utilisateur=alice depuis 192.0.2.10"
        )
        second = document(
            "Connexion refusée pour utilisateur=bob depuis 2001:db8::20"
        )
        self.assertEqual(
            group_document(first)["id"], group_document(second)["id"]
        )

    def test_opposite_results_remain_separate(self):
        self.assertNotEqual(
            group_document(document("Connexion autorisée"))["id"],
            group_document(document("Connexion refusée"))["id"],
        )

    def test_negation_is_preserved(self):
        self.assertNotEqual(
            message_template("Connexion autorisée"),
            message_template("Connexion non autorisée"),
        )

    def test_services_remain_separate(self):
        self.assertNotEqual(
            group_document(document("Traitement terminé", "service-a"))["id"],
            group_document(document("Traitement terminé", "service-b"))["id"],
        )

    def test_http_codes_remain_separate(self):
        first = document("Requête traitée")
        second = document("Requête traitée")
        first["http"] = {"response": {"status_code": 200}}
        second["http"] = {"response": {"status_code": 503}}
        self.assertNotEqual(
            group_document(first)["id"], group_document(second)["id"]
        )

    def test_other_numbers_are_not_erased(self):
        self.assertNotEqual(
            message_template("Erreur HTTP 200"),
            message_template("Erreur HTTP 503"),
        )

    def test_email_and_url_values_are_masked(self):
        self.assertEqual(
            message_template(
                "Notification à alice@example.org via https://a.example.org/send"
            ),
            message_template(
                "Notification à bob@example.org via https://b.example.org/send"
            ),
        )

    def test_reproducible_identifier(self):
        event = document("Traitement terminé")
        original_message = event["message"]
        first = group_document(event)
        second = group_document(dict(event))
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(event["message"], original_message)
        self.assertNotIn("group", event)


if __name__ == "__main__":
    unittest.main()
