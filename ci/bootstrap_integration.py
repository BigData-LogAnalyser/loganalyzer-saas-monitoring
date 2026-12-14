"""Préparer uniquement les bases vides de la stack CI isolée."""
import json
import os
from pathlib import Path
import re
from urllib.request import Request, urlopen

from pymongo import MongoClient
from redis import Redis


ES = 'http://elasticsearch:9200'
DATABASE = 'loganalyzer_ci'
MARKER = 'loganalyzer:ci:run'


def require_run():
    run_id = os.environ.get('CI_RUN_ID', '')
    if os.environ.get('CI_ISOLATED_RUN') != '1' or not re.fullmatch('[0-9a-f]{32}', run_id):
        raise RuntimeError('Exécuter dans le service integration via le lanceur CI.')
    if os.environ.get('MONGODB_DATABASE') != DATABASE:
        raise RuntimeError('Base MongoDB CI attendue.')
    return run_id


def call(path, payload=None, method='GET'):
    request = Request(ES + path, data=None if payload is None else json.dumps(payload).encode(),
                      headers={'Content-Type': 'application/json'}, method=method)
    with urlopen(request, timeout=20) as response:
        return json.load(response)


def main():
    run_id = require_run()
    if call('/').get('cluster_name') != 'loganalyzer-ci':
        raise RuntimeError('Cluster Elasticsearch différent du cluster CI.')
    indices = call('/_cat/indices?format=json&h=index')
    if any(row['index'].startswith('loganalyzer-logs-') for row in indices):
        raise RuntimeError('Le cluster contient déjà des logs : préparation refusée.')
    with MongoClient('mongodb', 27017, serverSelectionTimeoutMS=5000) as mongo:
        database = mongo[DATABASE]
        if database.imports.count_documents({}) or database.search_history.count_documents({}):
            raise RuntimeError('La base CI contient déjà des données : préparation refusée.')
        if database.ci_metadata.find_one({'_id': 'run'}) is not None:
            raise RuntimeError('Cette stack a déjà été préparée.')
        pipeline = json.loads(Path('elasticsearch/pipelines/loganalyzer-ingested.json').read_text())
        template = json.loads(Path('elasticsearch/templates/loganalyzer-logs.json').read_text())
        for path, value in [('/_ingest/pipeline/loganalyzer-ingested-v1', pipeline),
                            ('/_index_template/loganalyzer-logs-v1', template)]:
            if not call(path, value, 'PUT').get('acknowledged'):
                raise RuntimeError('Installation Elasticsearch non confirmée : ' + path)
        database.ci_metadata.insert_one({'_id': 'run', 'run_id': run_id})
    redis = Redis(host='redis', port=6379, socket_timeout=5, decode_responses=True)
    try:
        if not redis.set(MARKER, run_id, nx=True):
            raise RuntimeError('Redis possède déjà un marqueur de test.')
    finally:
        redis.close()
    print('OK : bases CI vides vérifiées, pipeline et template réels installés.', flush=True)


if __name__ == '__main__':
    main()
