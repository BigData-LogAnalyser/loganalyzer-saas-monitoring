"""Une mauvaise configuration doit être refusée avant de lancer la stack CI."""
from copy import deepcopy
from pathlib import Path

import pytest

from checks.run_ci_integration import SERVICES, VOLUMES, validate_config


PROJECT = 'loganalyzer-ci-123456abcdef'
REPORTS = Path('/tmp/ci-report-fixture')


def isolated_model():
    return {'name': PROJECT, 'services': {name: {} for name in SERVICES},
            'volumes': {key: {'name': PROJECT + '_' + key} for key in VOLUMES},
            'networks': {'default': {'name': PROJECT + '_default'}}}


def test_unique_stack_configuration_accepted():
    model = isolated_model()
    model['services']['integration']['volumes'] = [
        {'type': 'bind', 'source': str(REPORTS), 'target': '/reports', 'read_only': False}]
    validate_config(model, PROJECT, REPORTS)


@pytest.mark.parametrize('mistake', [
    'production-project', 'missing-service', 'port', 'container-name', 'host-network',
    'external-volume', 'fixed-volume', 'external-network', 'unknown-volume',
    'host-write', 'shared-build-image',
])
def test_unsafe_stack_configuration_refused(mistake):
    model = deepcopy(isolated_model())
    project = PROJECT
    if mistake == 'production-project':
        project = 'loganalyzer'
    elif mistake == 'missing-service':
        del model['services']['tracker']
    elif mistake == 'port':
        model['services']['webapp']['ports'] = [{'published': '8000', 'target': 8000}]
    elif mistake == 'container-name':
        model['services']['webapp']['container_name'] = 'loganalyzer-webapp-1'
    elif mistake == 'host-network':
        model['services']['webapp']['network_mode'] = 'host'
    elif mistake == 'external-volume':
        model['volumes']['test_es_data']['external'] = True
    elif mistake == 'fixed-volume':
        model['volumes']['test_es_data']['name'] = 'loganalyzer_es_data'
    elif mistake == 'external-network':
        model['networks']['default']['external'] = True
    elif mistake == 'unknown-volume':
        model['services']['webapp']['volumes'] = [{'type': 'volume', 'source': 'uploads'}]
    elif mistake == 'host-write':
        model['services']['webapp']['volumes'] = [
            {'type': 'bind', 'source': '/home/user/project', 'target': '/app'}]
    elif mistake == 'shared-build-image':
        model['services']['webapp'].update(build={'context': 'app'}, image='loganalyzer-webapp:scrum13')
    with pytest.raises(ValueError):
        validate_config(model, project, REPORTS)
