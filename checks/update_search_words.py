"""Prévisualiser ou appliquer la mise à jour des mots composés dans les index de logs locaux."""
import argparse
import os
import re

from elasticsearch import Elasticsearch


TEMPLATE = 'loganalyzer-logs-v1'
PATTERN = 'loganalyzer-logs-*'
SUBFIELD = {'type': 'text', 'analyzer': 'simple'}
FIELD = 'loganalyzer.search_text.words'
MISSING = {'bool': {'must_not': [{'exists': {'field': FIELD}}]}}


def parent(mapping):
    return mapping['properties']['loganalyzer']['properties']['search_text']


def validate(field):
    if field.get('type') != 'text' or field.get('analyzer', 'standard') != 'standard':
        raise ValueError('Mapping inattendu pour loganalyzer.search_text.')
    words = field.get('fields', {}).get('words', SUBFIELD)
    if words != SUBFIELD:
        raise ValueError('Le sous-champ words existe avec une autre définition.')


def migrate(es, apply):
    template = es.indices.get_index_template(name=TEMPLATE)['index_templates'][0]['index_template']
    if template.get('index_patterns') != [PATTERN]:
        raise ValueError('Motif du template inattendu.')
    text_field = parent(template['template']['mappings'])
    validate(text_field)
    indices = es.indices.get_mapping(index=PATTERN, allow_no_indices=True)
    for index, definition in indices.items():
        if not re.fullmatch(r'loganalyzer-logs-\d{4}\.\d{2}\.\d{2}', index):
            raise ValueError(f'Index inattendu : {index}')
        validate(parent(definition['mappings']))
        count = es.count(index=index, query=MISSING)['count']
        print(f'{index} : {count} documents à actualiser.', flush=True)
    if not apply:
        return
    text_field.setdefault('fields', {})['words'] = SUBFIELD
    template['version'] = max(4, template.get('version', 0))
    if not es.indices.put_index_template(name=TEMPLATE, body=template)['acknowledged']:
        raise RuntimeError('Mise à jour du template non confirmée.')
    # Relire après installation du template en cas de création d'un index au changement de jour.
    for index in es.indices.get_mapping(index=PATTERN, allow_no_indices=True):
        if not re.fullmatch(r'loganalyzer-logs-\d{4}\.\d{2}\.\d{2}', index):
            raise ValueError(f'Index inattendu : {index}')
        mapping = {'properties': {'loganalyzer': {'properties': {
            'search_text': {'type': 'text', 'analyzer': 'standard', 'fields': {'words': SUBFIELD}}
        }}}}
        if not es.indices.put_mapping(index=index, body=mapping)['acknowledged']:
            raise RuntimeError(f'Mapping non confirmé : {index}')
        if es.count(index=index, query=MISSING)['count']:
            result = es.update_by_query(index=index, query=MISSING, requests_per_second=100,
                                        refresh=True, conflicts='proceed')
            if result.get('timed_out') or result.get('failures') or es.count(index=index, query=MISSING)['count']:
                raise RuntimeError(f'Actualisation incomplète : {index}. Vérifier avant de reprendre.')
        print(f'{index} : vérifié.', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true', help='Mettre à jour le template et les index affichés.')
    args = parser.parse_args()
    hosts = os.environ.get('ELASTICSEARCH_URL') or [{
        'scheme': 'http', 'host': os.environ.get('ELASTICSEARCH_HOST', 'elasticsearch'),
        'port': int(os.environ.get('ELASTICSEARCH_PORT', '9200')),
    }]
    with Elasticsearch(hosts, request_timeout=1800, max_retries=0) as client:
        migrate(client, args.apply)
