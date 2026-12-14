"""Suivi des imports : reprise des six tests existants et coordination réelle."""
import hashlib
import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock

import pytest
from pymongo.errors import PyMongoError

from tracker import logstash_client


FOLLOWUP_CASES = [
    'test_fin_lecture_attend_indexation',
    'test_resultats_manquants_finissent_en_echec',
    'test_panne_http_ne_devient_pas_rejet_de_donnees',
    'test_echec_conserve_les_indexations_deja_constatees',
    'test_tous_rejetes_produisent_echec',
    'test_panne_mongodb_permet_reprise',
]


@pytest.mark.parametrize('name', FOLLOWUP_CASES)
def test_existing_followup_suite(tracker_module, monkeypatch, name):
    # Le script historique importait "main" depuis le dossier tracker.
    # Les alias sont limités au test et restaurés automatiquement.
    monkeypatch.setitem(sys.modules, 'main', tracker_module)
    monkeypatch.setitem(sys.modules, 'logstash_client', logstash_client)
    path = Path(tracker_module.__file__).parent / 'checks/test_followup.py'
    spec = importlib.util.spec_from_file_location('scrum29_existing_followup', path)
    existing = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(existing)
    result = unittest.TestResult()
    existing.FollowupTests(name).run(result)
    assert result.testsRun == 1
    assert result.wasSuccessful(), str(result.errors + result.failures)


@pytest.fixture
def confirmed_file(tracker_module):
    document = {'_id': 'test-import', 'upload_id': 'test-import',
                'original_filename': 'logs.jsonl',
                'source_relative_path': 'confirmed/test-import/source.jsonl'}
    path = tracker_module.UPLOAD_ROOT / document['source_relative_path']
    path.parent.mkdir(parents=True)
    path.write_text('{}\n', encoding='utf-8')
    return document, path


def test_confirmed_path_and_fingerprint(tracker_module, confirmed_file):
    document, path = confirmed_file
    assert tracker_module.source_path(document) == path
    assert tracker_module.fingerprint(path) == hashlib.sha256(b'{}\n').hexdigest()


@pytest.mark.parametrize('upload,relative', [
    ('../escape', 'confirmed/../escape/source.jsonl'),
    ('..', 'confirmed/../source.jsonl'), (None, 'confirmed/test/source.jsonl'),
    ('test', '../source.jsonl'), ('test', 'confirmed/test/source.exe'),
    ('test', 'confirmed/other/source.jsonl'),
    ('test', '/confirmed/test/source.jsonl'),
])
def test_path_traversal_refused(tracker_module, upload, relative):
    with pytest.raises(ValueError):
        tracker_module.source_path({'upload_id': upload, 'source_relative_path': relative})


def test_missing_or_symlink_source_refused(tracker_module, confirmed_file, tmp_path):
    document, path = confirmed_file
    path.unlink()
    with pytest.raises(ValueError):
        tracker_module.source_path(document)
    other = tmp_path / 'outside.jsonl'
    other.write_text('{}\n')
    path.symlink_to(other)
    with pytest.raises(ValueError):
        tracker_module.source_path(document)


def test_progress_waits_and_caps_at_99(tracker_module):
    database = MagicMock()
    document = {'_id': 'test-import', 'expected_count': 2}
    assert tracker_module.save_progress(database, document, 2, 0, False) == 'EN_COURS'
    values = database.imports.update_one.call_args.args[1]['$set']
    assert values['progress_percent'] == 99
    assert 'finished_at' not in values
    assert tracker_module.save_progress(database, document, 1, 1, True) == 'PARTIEL'
    values = database.imports.update_one.call_args.args[1]['$set']
    assert values['progress_percent'] == 100 and 'finished_at' in values


def test_collect_results_separates_data_and_technical_rejections(tracker_module, monkeypatch):
    database = MagicMock()
    rows = {
        2: {'failure_kind': 'data', 'errors': [{'code': 'INVALID', 'message': 'bad data'}]},
        3: {'failure_kind': 'technical', 'errors': [{'code': 'TECHNICAL', 'message': 'service down'}]},
    }
    monkeypatch.setattr(tracker_module, 'read_indexed_lines', lambda *a: {1})
    monkeypatch.setattr(tracker_module, 'read_rejections', lambda *a: rows)
    indexed, rejected, error = tracker_module.collect_results(
        database, {'upload_id': 'test-import'}, range(1, 4))
    assert (indexed, rejected) == (1, 1)
    assert error == {'code': 'TECHNICAL', 'message': 'service down', 'source_line': 3}
    assert database.import_rejections.update_one.call_count == 2
    assert database.import_rejections.update_one.call_args.kwargs['upsert'] is True


@pytest.mark.parametrize('indexed,rejected', [({1}, {1: {}}), (set(), {4: {}})])
def test_conflicting_results_refused(tracker_module, monkeypatch, indexed, rejected):
    monkeypatch.setattr(tracker_module, 'read_indexed_lines', lambda *a: indexed)
    monkeypatch.setattr(tracker_module, 'read_rejections', lambda *a: rejected)
    with pytest.raises(ValueError):
        tracker_module.collect_results(MagicMock(), {'upload_id': 'test-import'}, range(1, 3))


def states(database):
    return [call.args[1]['$set'] for call in database.imports.update_one.call_args_list
            if 'status' in call.args[1].get('$set', {})]


def test_changed_source_fails_before_sending(tracker_module, confirmed_file, monkeypatch):
    document, path = confirmed_file
    document['source_sha256'] = 'previous-checksum'
    database = MagicMock()
    sender = MagicMock()
    monkeypatch.setattr(tracker_module, 'send_event', sender)
    tracker_module.process_import(database, document)
    sender.assert_not_called()
    assert states(database)[-1]['status'] == 'ECHEC'


def test_csv_progress_and_finalization(tracker_module, confirmed_file, monkeypatch):
    document, old = confirmed_file
    path = old.with_suffix('.csv')
    from tracker.source_reader import FIELDS
    path.write_text(';'.join(FIELDS) + '\n' + '{}\n' * 50)
    document['source_relative_path'] = 'confirmed/test-import/source.csv'
    sender = MagicMock()
    collector = MagicMock(side_effect=[(50, 0, None), (50, 0, None)])
    monkeypatch.setattr(tracker_module, 'send_event', sender)
    monkeypatch.setattr(tracker_module, 'collect_results', collector)
    database = MagicMock()
    tracker_module.process_import(database, document)
    assert sender.call_count == 50
    assert sender.call_args_list[0].args[0]['context']['source_line'] == 2
    assert list(collector.call_args.args[2]) == list(range(2, 52))
    assert [row['status'] for row in states(database)] == ['EN_COURS', 'TERMINE']


def test_technical_rejection_stops_during_reading(tracker_module, confirmed_file, monkeypatch):
    document, path = confirmed_file
    path.write_text('{}\n' * 50)
    monkeypatch.setattr(tracker_module, 'send_event', MagicMock())
    error = {'code': 'TECHNICAL', 'message': 'test failure'}
    monkeypatch.setattr(tracker_module, 'collect_results', lambda *a: (1, 0, error))
    database = MagicMock()
    tracker_module.process_import(database, document)
    final = states(database)[-1]
    assert final['status'] == 'ECHEC' and final['error'] == error
    assert final['reading_complete'] is False


def test_transmission_failure_keeps_counts_if_final_read_fails(tracker_module, confirmed_file, monkeypatch):
    document, _ = confirmed_file
    document['indexed_count'] = 1
    monkeypatch.setattr(tracker_module, 'send_event', MagicMock(side_effect=OSError('send failed')))
    monkeypatch.setattr(tracker_module, 'collect_results', MagicMock(side_effect=RuntimeError('read failed')))
    database = MagicMock()
    tracker_module.process_import(database, document)
    assert states(database)[-1]['indexed_count'] == 1
    assert states(database)[-1]['status'] == 'ECHEC'


def test_mongo_failure_in_last_read_keeps_import_resumable(tracker_module, confirmed_file, monkeypatch):
    document, _ = confirmed_file
    monkeypatch.setattr(tracker_module, 'send_event', MagicMock(side_effect=OSError('send failed')))
    monkeypatch.setattr(tracker_module, 'collect_results', MagicMock(side_effect=PyMongoError('read failed')))
    database = MagicMock()
    with pytest.raises(PyMongoError):
        tracker_module.process_import(database, document)
    assert states(database) == []


def test_mongo_factory_uses_configured_endpoint(tracker_module, monkeypatch):
    factory = MagicMock()
    monkeypatch.setattr(tracker_module, 'MongoClient', factory)
    tracker_module.mongo_client()
    assert factory.call_args.kwargs['host'] == 'ci-mongodb'
    assert factory.call_args.kwargs['port'] == 27017


def test_invalid_tracker_settings_refused(tracker_module, monkeypatch):
    monkeypatch.setattr(tracker_module, 'RESULT_TIMEOUT', 0)
    with pytest.raises(ValueError):
        tracker_module.run()
