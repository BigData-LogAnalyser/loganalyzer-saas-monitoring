import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

from ci import auto_deploy as cd

SHA = 'a' * 40


def test_github(monkeypatch):
    run = dict(head_sha=SHA, head_branch='main', event='push', conclusion='success', id=10,
               status='completed', path='.github/workflows/ci.yml')
    jobs = [dict(head_sha=SHA, name=name, conclusion='success') for name in cd.REQUIRED]
    monkeypatch.setattr(cd, 'api', lambda path: {'jobs': jobs, 'workflow_runs': [run]})
    assert cd.approved(SHA)
    assert not cd.approved('b' * 40)
    jobs[0]['conclusion'] = 'skipped'
    assert not cd.approved(SHA)
    jobs[0]['conclusion'] = 'success'
    run['event'] = 'pull_request'
    assert not cd.approved(SHA)
    monkeypatch.setattr(cd, 'api', lambda path: {'workflow_runs': []})
    assert not cd.approved(SHA)


def test_checkout(tmp_path, monkeypatch):
    def fake_git(*args):
        if args[0] == 'clone':
            Path(args[-1]).mkdir()
            return ''
        return next(results)

    results = iter([SHA + ' refs/heads/main', 'bad refs/heads/main', SHA, SHA, '', SHA, 'M file', 'bad', 'bad'])
    monkeypatch.setattr(cd, 'git', fake_git)
    assert cd.latest() == SHA
    with pytest.raises(ValueError):
        cd.latest()
    cd.checkout(tmp_path, SHA)
    with pytest.raises(ValueError):
        cd.checkout(tmp_path, SHA)
    with pytest.raises(ValueError):
        cd.checkout(tmp_path, SHA)
    with pytest.raises(ValueError):
        cd.checkout(tmp_path, 'b' * 40)
    assert not (tmp_path / 'releases' / ('b' * 40)).exists()


def test_deploy(tmp_path, monkeypatch):
    monkeypatch.setattr(cd, 'latest', lambda: SHA)
    monkeypatch.setattr(cd, 'checkout', lambda state, sha: tmp_path)
    monkeypatch.setattr(cd, 'approved', lambda sha: False)
    command = Mock(side_effect=subprocess.CalledProcessError(1, 'deploy'))
    monkeypatch.setattr(cd.subprocess, 'run', command)
    cd.deploy(tmp_path)
    monkeypatch.setattr(cd, 'approved', lambda sha: True)
    cd.deploy(tmp_path, check=True)
    command.assert_not_called()
    with pytest.raises(subprocess.CalledProcessError):
        cd.deploy(tmp_path)
    assert not (tmp_path / 'current').exists()
    with pytest.raises(RuntimeError):
        cd.deploy(tmp_path)
    command.side_effect = None
    cd.deploy(tmp_path, retry=True)
    cd.deploy(tmp_path)
    assert command.call_count == 2
    assert (tmp_path / 'current').read_text().strip() == SHA


def test_changed_main(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setattr(sys, 'argv', ['auto_deploy.py'])
    monkeypatch.setattr(cd, 'latest', Mock(side_effect=[SHA, 'b' * 40]))
    monkeypatch.setattr(cd, 'checkout', Mock(return_value=tmp_path))
    monkeypatch.setattr(cd, 'approved', lambda sha: True)
    command = Mock()
    monkeypatch.setattr(cd.subprocess, 'run', command)
    cd.main()
    command.assert_not_called()


@pytest.mark.parametrize('error,success_on,count,expected', [
    ('TLS handshake timeout', 3, 3, 0),
    ('i/o timeout', 4, 3, 1),
    ('unauthorized', 2, 1, 1),
    ('manifest unknown', 2, 1, 1),
])
def test_pull(tmp_path, error, success_on, count, expected):
    trace = tmp_path / 'calls'
    docker = tmp_path / 'docker'
    docker.write_text(f'#!/bin/bash\necho pull >> "{trace}"\necho "{error}" >&2\n'
                      f'test "$(wc -l < "{trace}")" -eq {success_on}\n')
    docker.chmod(0o700)
    sleep = tmp_path / 'sleep'
    sleep.write_text(f'#!/bin/bash\necho "$1" >> "{tmp_path}/wait"\n')
    sleep.chmod(0o700)
    result = subprocess.run(['bash', 'ci/pull-retry.sh', 'docker', 'pull', 'logstash'],
                            env=dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}"))
    assert result.returncode == expected
    assert len(trace.read_text().splitlines()) == count
    if count == 3:
        assert (tmp_path / 'wait').read_text().splitlines() == ['10', '30']
