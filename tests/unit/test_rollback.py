"""Exercice isolé avec deux versions Git et de vrais sous-processus Bash."""
import subprocess
import sys

import pytest

from ci import auto_deploy as cd


def release(state, version):
    path = state / version
    path.mkdir()
    cd.git('init', '-q', str(path))
    (path / 'ci').mkdir()
    (path / 'ci/staging.sh').write_text("""set -eu
test "$1" = deploy
test "$(git rev-parse HEAD)" = "$2"
echo "$2" >> ../../calls
if [[ -n "$LOGANALYZER_PENDING" ]]; then
    test ! -e ../../early || exit 2
    echo "$2" > "$LOGANALYZER_PENDING"
    test ! -e ../../fail || exit 3
else
    test "$LOGANALYZER_RESTORE" = 1
    test ! -e ../../broken || exit 4
fi
echo "$2" > ../../running
""")
    cd.git('-C', str(path), 'add', 'ci')
    cd.git('-C', str(path), '-c', 'user.name=CI', '-c', 'user.email=ci@example.org', 'commit', '-qm', version)
    sha = cd.git('-C', str(path), 'rev-parse', 'HEAD')
    path.rename(state / 'releases' / sha)
    return sha


@pytest.fixture
def staging(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path))
    state = tmp_path / '.local/state/loganalyzer/cd'
    (state / 'releases').mkdir(parents=True)
    old, new = release(state, 'old'), release(state, 'new')
    (state / 'current').write_text(old)
    monkeypatch.setattr(cd, 'latest', lambda: new)
    monkeypatch.setattr(cd, 'approved', lambda sha: True)
    return state, old, new


def test_rollback(staging, capsys):
    state, old, new = staging
    (state / 'fail').touch()
    with pytest.raises(subprocess.CalledProcessError):
        cd.deploy(state)
    assert 'Rollback réussi' in capsys.readouterr().out
    assert (state / 'running').read_text().strip() == old
    assert (state / 'current').read_text() == old
    assert (state / 'attempted').read_text().strip() == new
    with pytest.raises(RuntimeError):
        cd.deploy(state)
    assert (state / 'calls').read_text().splitlines() == [new, old]
    (state / 'fail').unlink()
    cd.deploy(state, retry=True)
    assert (state / 'current').read_text().strip() == new
    assert not (state / 'pending').exists()


def test_double_failure(staging, monkeypatch):
    state, old, new = staging
    (state / 'fail').touch()
    (state / 'broken').touch()
    with pytest.raises(subprocess.CalledProcessError):
        cd.deploy(state)
    with pytest.raises(RuntimeError, match='incomplet'):
        cd.deploy(state, retry=True)
    (state / 'broken').unlink()
    monkeypatch.setattr(sys, 'argv', ['auto_deploy.py', '--restore'])
    cd.main()
    assert (state / 'running').read_text().strip() == old
    assert (state / 'calls').read_text().splitlines() == [new, old, old]
    with pytest.raises(RuntimeError, match='Aucun rollback'):
        cd.main()


def test_before_change(staging):
    state, old, new = staging
    (state / 'early').touch()
    with pytest.raises(subprocess.CalledProcessError):
        cd.deploy(state)
    assert (state / 'calls').read_text().splitlines() == [new]
    assert (state / 'current').read_text() == old


def test_interruption(staging):
    state, old, new = staging
    pending = state / 'pending'
    pending.write_text(new)
    with pytest.raises(RuntimeError):
        cd.deploy(state, check=True)
    cd.deploy(state)
    pending.write_text(old)
    cd.deploy(state)
    assert (state / 'calls').read_text().splitlines() == [old]
    (state / 'current').unlink()
    pending.write_text(new)
    with pytest.raises(RuntimeError):
        cd.deploy(state)


def test_first_failure(staging):
    state, old, new = staging
    (state / 'current').unlink()
    (state / 'fail').touch()
    with pytest.raises(subprocess.CalledProcessError):
        cd.deploy(state)
    assert not (state / 'pending').exists()
    assert (state / 'calls').read_text().splitlines() == [new]


@pytest.mark.parametrize('bad', ['../outside', 'f' * 40])
def test_invalid_backup(staging, bad):
    state, _, _ = staging
    (state / 'current').write_text(bad)
    with pytest.raises(ValueError):
        cd.deploy(state)
    assert not (state / 'calls').exists()
