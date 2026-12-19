"""Tester le déploiement NLP avec Docker entièrement simulé."""
import importlib.util
from pathlib import Path
import subprocess
import sys
from unittest.mock import Mock

import pytest


ROOT = Path(__file__).resolve().parents[2]
NEW = "a" * 40
OLD = "b" * 40


@pytest.fixture
def deployer(monkeypatch, tmp_path):
    path = ROOT / "ci/staging_nlp.py"
    spec = importlib.util.spec_from_file_location("tested_staging_nlp", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "RUNTIME", tmp_path)
    monkeypatch.delenv("LOGANALYZER_RESTORE", raising=False)
    (tmp_path / "compose.env").write_text(
        "NLP_RUNTIME_IMAGE='old-image'\nNLP_AUTO_SERVICE='nlp-staging-pilot'\n",
        encoding="utf-8",
    )
    return module


def metadata(revision, running=True, restarts=0):
    return {
        "Id": "sha256:test-image",
        "Config": {"Labels": {"org.opencontainers.image.revision": revision}},
        "State": {"Running": running, "StartedAt": "2026-12-19T00:00:00Z"},
        "RestartCount": restarts,
    }


def test_preparation_preserves_other_settings(deployer, monkeypatch):
    runner = Mock()
    monkeypatch.setattr(deployer.subprocess, "run", runner)
    monkeypatch.setattr(deployer, "inspect", lambda name: metadata(NEW))
    env_file, original, updated, command = deployer.prepare(NEW)
    assert env_file.read_text() == original
    assert "NLP_RUNTIME_IMAGE='sha256:test-image'" in updated
    assert "NLP_AUTO_SERVICE='nlp-staging-pilot'" in updated
    assert "loganalyzer-staging" in command
    assert runner.call_count == 1
    assert "pull" in runner.call_args.args[0]


def test_wrong_image_revision_prevents_changes(deployer, monkeypatch):
    env_file = deployer.RUNTIME / "compose.env"
    original = env_file.read_bytes()
    monkeypatch.setattr(deployer.subprocess, "run", Mock())
    monkeypatch.setattr(deployer, "inspect", lambda name: metadata(OLD))
    with pytest.raises(RuntimeError, match="Révision"):
        deployer.prepare(NEW)
    assert env_file.read_bytes() == original


def test_restore_uses_local_image_without_download(deployer, monkeypatch):
    monkeypatch.setenv("LOGANALYZER_RESTORE", "1")
    runner = Mock()
    monkeypatch.setattr(deployer.subprocess, "run", runner)
    monkeypatch.setattr(deployer, "inspect", lambda name: metadata(OLD))
    deployer.prepare(OLD)
    runner.assert_not_called()


def test_missing_configuration_blocks_preparation(deployer):
    (deployer.RUNTIME / "compose.env").unlink()
    with pytest.raises(RuntimeError, match="Configuration NLP"):
        deployer.prepare(NEW)


@pytest.mark.parametrize("failure", [None, "startup", "mapping"])
def test_deployment_and_verified_rollback(deployer, monkeypatch, failure):
    env_file = deployer.RUNTIME / "compose.env"
    original = env_file.read_text()
    updated = original.replace("old-image", "new-image")
    command = ["docker", "compose", "-p", "loganalyzer-staging"]
    prepared = env_file, original, updated, command
    monkeypatch.setattr(deployer, "inspect", lambda name: metadata(OLD))
    calls = []

    def run(arguments, **kwargs):
        calls.append(arguments)
        if failure == "mapping" and arguments[0] == "python3":
            raise subprocess.CalledProcessError(1, arguments)

    ready = Mock()
    if failure == "startup":
        ready.side_effect = [RuntimeError("Démarrage échoué"), None]
    monkeypatch.setattr(deployer.subprocess, "run", run)
    monkeypatch.setattr(deployer, "wait_ready", ready)

    if failure:
        with pytest.raises((RuntimeError, subprocess.CalledProcessError)):
            deployer.deploy(NEW, prepared)
        assert env_file.read_text() == original
        assert ready.call_args.args == (OLD,)
        assert sum("up" in arguments for arguments in calls) == 2
    else:
        deployer.deploy(NEW, prepared)
        assert env_file.read_text() == updated
        ready.assert_called_once_with(NEW)
        assert any(arguments[0] == "python3" and "--apply" in arguments for arguments in calls)

    backups = list(deployer.RUNTIME.glob("compose.env.before-auto-*"))
    assert len(backups) == 1
    assert backups[0].read_text() == original


@pytest.mark.parametrize("running,restarts,revision", [
    (False, 0, NEW),
    (True, 1, NEW),
    (True, 0, OLD),
])
def test_unhealthy_or_wrong_worker_is_rejected(
    deployer, monkeypatch, running, restarts, revision,
):
    monkeypatch.setattr(
        deployer, "inspect",
        lambda name: metadata(revision, running, restarts),
    )
    with pytest.raises(RuntimeError):
        deployer.wait_ready(NEW)


def test_ready_worker_is_accepted(deployer, monkeypatch):
    monkeypatch.setattr(deployer, "inspect", lambda name: metadata(NEW))
    monkeypatch.setattr(
        deployer.subprocess, "check_output",
        lambda *args, **kwargs: "Programme NLP prêt",
    )
    deployer.wait_ready(NEW)


def test_invalid_revision_is_rejected_before_preparation(deployer, monkeypatch):
    prepare = Mock()
    monkeypatch.setattr(deployer, "prepare", prepare)
    monkeypatch.setattr(sys, "argv", ["staging_nlp.py", "deploy", "invalid"])
    with pytest.raises(SystemExit):
        deployer.main()
    prepare.assert_not_called()
