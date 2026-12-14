"""Génération reproductible : contrat commun, scénarios et fichiers temporaires."""
import argparse
from datetime import datetime, timezone
import json
import random
import sys

from faker import Faker
import pytest

from app.import_reader import parse_event
from app.validation import validate_event
from generator import generate
from tracker.source_reader import inspect_source, iter_source_lines


START = datetime(2026, 11, 4, 10, tzinfo=timezone.utc)


def events(scenario, count=100):
    rng, fake = random.Random(42), Faker('fr_FR')
    fake.seed_instance(42)
    return [generate.make_event(n, START, 60000, scenario, rng, fake)
            for n in range(count)]


@pytest.mark.parametrize('scenario', ['normal', 'erreurs', 'lenteurs', 'pic'])
def test_scenarios_produce_valid_reproducible_events(scenario):
    rows = events(scenario)
    assert rows == events(scenario)
    assert {row['event_type'] for row in rows} == {'http', 'application', 'sql', 'business'}
    for row in rows:
        assert validate_event(row) == []
        instant = datetime.fromisoformat(row['timestamp'].replace('Z', '+00:00'))
        assert 0 <= (instant - START).total_seconds() < 60
        if scenario == 'lenteurs' and row['event_type'] == 'http':
            assert 3001 <= row['response_time_ms'] <= 8000
        if scenario == 'lenteurs' and row['event_type'] == 'sql':
            assert 1001 <= row['sql_duration_ms'] <= 5000


def test_error_scenario_has_more_errors_for_fixed_seed():
    assert sum(row['level'] == 'ERROR' for row in events('erreurs')) > sum(
        row['level'] == 'ERROR' for row in events('normal'))


def test_peak_scenario_concentrates_events_in_middle():
    rows = events('pic')
    offsets = [(datetime.fromisoformat(row['timestamp'].replace('Z', '+00:00')) - START).total_seconds()
               for row in rows]
    assert sum(27 <= offset < 33 for offset in offsets) > 60


def test_deliberately_invalid_events_match_declared_diagnostics():
    rows, expected = generate.invalid_events(START)
    assert len(rows) == len(expected) == 6
    for row, item in zip(rows, expected):
        assert any(error['code'] == item['code'] and error['field'] == item['field']
                   for error in validate_event(row))
        assert item['ligne_csv'] == item['ligne_jsonl_txt'] + 1


def test_three_formats_roundtrip_to_identical_events(tmp_path):
    expected = events('normal', 12)
    generate.write_formats(tmp_path, iter(expected))
    for name in ['logs.csv', 'logs.jsonl', 'logs.txt']:
        path = tmp_path / name
        assert inspect_source(path) == 12
        actual = []
        for row in iter_source_lines(path):
            value, errors = parse_event(row['raw'], path.suffix)
            assert errors == []
            actual.append(value)
        assert actual == expected


def test_parse_date_converts_timezone():
    assert generate.parse_date('2026-11-04T11:00:00+01:00') == START


@pytest.mark.parametrize('value', ['2026-11-04T10:00:00', 'invalid', '2026-02-30T10:00:00Z'])
def test_parse_date_requires_valid_timezone(value):
    with pytest.raises(argparse.ArgumentTypeError):
        generate.parse_date(value)


def cli(monkeypatch, output, *extra):
    monkeypatch.setattr(sys, 'argv', ['generate.py',
                                      '--start', '2026-11-04T10:00:00Z', '--end', '2026-11-04T11:00:00Z',
                                      '--output', str(output), *extra])


@pytest.mark.parametrize('extra', [
    ['--count', '0'], ['--end', '2026-11-04T09:00:00Z'],
    ['--end', '2026-11-04T10:00:00.0005Z'], ['--scenario', 'invalid'],
])
def test_cli_invalid_configuration_creates_no_output(tmp_path, monkeypatch, extra):
    output = tmp_path / 'output'
    cli(monkeypatch, output, *extra)
    with pytest.raises(SystemExit) as error:
        generate.main()
    assert error.value.code == 2 and not output.exists()


def test_cli_refuses_overwriting_existing_output(tmp_path, monkeypatch):
    marker = tmp_path / 'keep.txt'
    marker.write_text('useful data')
    cli(monkeypatch, tmp_path)
    with pytest.raises(SystemExit):
        generate.main()
    assert marker.read_text() == 'useful data'


def test_cli_writes_dataset_and_copies_reference(tmp_path, monkeypatch, capsys):
    # Mini-référence temporaire pour vérifier la copie, sans dépendre du jeu utilisateur.
    fixture_root = tmp_path / 'fixture-project'
    samples = fixture_root / 'samples'
    (samples / 'valides').mkdir(parents=True)
    (samples / 'valides/logs.jsonl').write_text('{}\n')
    (samples / 'attendus.json').write_text('{"fixture":true}')
    (samples / 'README.md').write_text('Reference fixture')
    monkeypatch.setattr(generate, '__file__', str(fixture_root / 'generator/generate.py'))
    output = tmp_path / 'output'
    cli(monkeypatch, output, '--count', '4', '--seed', '42')
    generate.main()
    assert inspect_source(output / 'valides/logs.jsonl') == 4
    assert inspect_source(output / 'invalides/logs.csv') == 6
    assert len(json.loads((output / 'invalides/attendus.json').read_text())) == 6
    assert (output / 'reference/README-source.md').read_text() == 'Reference fixture'
    assert (output / 'reference/valides/logs.jsonl').read_text() == '{}\n'
    assert 'Événements valides par format : 4' in capsys.readouterr().out
