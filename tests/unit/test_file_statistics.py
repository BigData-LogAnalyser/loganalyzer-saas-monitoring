"""Les statistiques des imports portent sur toute la sélection filtrée."""
from unittest.mock import MagicMock

from flask import Flask

from app.files import register_files


def test_filtered_statistics_are_independent_of_pagination():
    app = Flask(__name__)
    factory = MagicMock()
    collection = factory.return_value.__enter__.return_value.__getitem__.return_value.imports
    summary = {
        'formats': [{'_id': 'CSV', 'count': 2, 'indexed': 6, 'rejected': 1}],
        'statuses': [{'_id': 'PARTIEL', 'count': 2}],
    }
    collection.aggregate.return_value = iter([summary])
    register_files(app, factory, dict)
    response = app.test_client().get('/api/v1/files/statistics?status=PARTIEL&page=3')
    assert response.status_code == 200 and response.json == summary
    stages = collection.aggregate.call_args.args[0]
    assert stages[0] == {'$match': {'status': 'PARTIEL'}}
    assert set(stages[1]['$facet']) == {'formats', 'statuses'}
    collection.find.assert_not_called()
