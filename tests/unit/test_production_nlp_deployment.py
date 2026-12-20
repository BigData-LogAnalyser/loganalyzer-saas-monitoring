"""Tester le déploiement NLP production sans lancer de conteneur."""
import hashlib
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest


ROOT = Path(__file__).resolve().parents[2]
NEW = "a" * 40
OLD = "b" * 40


@pytest.fixture
def deployer(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location(
        "tested_production_nlp", ROOT / "ci/production_nlp.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "BASE", tmp_path)
    monkeypatch.setattr(module, "ASSETS", tmp_path / "assets")
    monkeypatch.setattr(module, "RUNTIME", tmp_path / "runtime")
    monkeypatch.setattr(module, "ROOT", tmp_path / "checkout")
    return module


@pytest.mark.parametrize("existing", [False, True])
@pytest.mark.parametrize("failure", [None, "mapping", "startup"])
def test_deployment_and_recovery(deployer, monkeypatch, existing, failure):
    runtime = deployer.RUNTIME
    runtime.mkdir()
    env_file = runtime / "compose.env"
    original = "NLP_RUNTIME_IMAGE='previous-image'\n"
    if existing:
        env_file.write_text(original, encoding="utf-8")

    previous = {"Config": {"Labels": {
        "org.opencontainers.image.revision": OLD,
    }}}
    if existing:
        lookup = Mock(return_value=previous)
    elif failure == "startup":
        lookup = Mock(side_effect=[None, {"Config": {}}])
    else:
        lookup = Mock(return_value=None)
    monkeypatch.setattr(deployer, "previous_container", lookup)
    monkeypatch.setattr(deployer, "authorize", Mock())

    events = []

    def run(command, **kwargs):
        events.append(command)
        return SimpleNamespace(stdout="diagnostic stdout", stderr="diagnostic stderr")

    def install(image):
        events.append(["mapping", image])
        if failure == "mapping":
            raise RuntimeError("Mapping échoué")

    ready = Mock()
    if failure == "startup":
        ready.side_effect = [RuntimeError("Démarrage échoué"), None]
    monkeypatch.setattr(deployer.subprocess, "run", run)
    monkeypatch.setattr(deployer, "install_mapping", install)
    monkeypatch.setattr(deployer, "wait_ready", ready)

    if failure:
        with pytest.raises(RuntimeError, match="échoué"):
            deployer.deploy(NEW, "sha256:new-image")
        logs = list(runtime.glob("failure-*.log"))
        assert len(logs) == 1
        assert "diagnostic stdout" in logs[0].read_text()
        if existing:
            assert env_file.read_text() == original
            assert ready.call_args.args == (OLD,)
            assert not any(command[:3] == ["docker", "rm", "-f"] for command in events)
        else:
            assert not env_file.exists()
            removed = any(
                command == ["docker", "rm", "-f", deployer.CONTAINER]
                for command in events
            )
            assert removed is (failure == "startup")
    else:
        deployer.deploy(NEW, "sha256:new-image")
        assert "NLP_RUNTIME_IMAGE='sha256:new-image'" in env_file.read_text()
        ready.assert_called_once_with(NEW)
        mapping_position = next(
            i for i, command in enumerate(events) if command[0] == "mapping"
        )
        startup_position = next(
            i for i, command in enumerate(events) if "up" in command
        )
        assert mapping_position < startup_position

    backups = list(runtime.glob("compose.env.before-*"))
    assert len(backups) == int(existing)
    if existing:
        assert backups[0].read_text() == original


def test_direct_deployment_without_promotion_is_refused(deployer):
    with pytest.raises(RuntimeError, match="promotion manuelle"):
        deployer.authorize(NEW)


def test_unrestorable_previous_worker_blocks_changes(deployer, monkeypatch):
    deployer.RUNTIME.mkdir()
    monkeypatch.setattr(deployer, "authorize", Mock())
    monkeypatch.setattr(deployer, "previous_container", lambda: {
        "Config": {"Labels": {"org.opencontainers.image.revision": OLD}},
    })
    runner = Mock()
    monkeypatch.setattr(deployer.subprocess, "run", runner)
    with pytest.raises(RuntimeError, match="non restaurable"):
        deployer.deploy(NEW, "sha256:new-image")
    runner.assert_not_called()
    assert not (deployer.RUNTIME / "compose.env").exists()


def test_failed_rollback_remains_an_error(deployer, monkeypatch):
    deployer.RUNTIME.mkdir()
    (deployer.RUNTIME / "compose.env").write_text("previous\n")
    monkeypatch.setattr(deployer, "authorize", Mock())
    monkeypatch.setattr(deployer, "previous_container", lambda: {
        "Config": {"Labels": {"org.opencontainers.image.revision": OLD}},
    })
    monkeypatch.setattr(deployer, "install_mapping", Mock())
    monkeypatch.setattr(
        deployer.subprocess, "run",
        Mock(return_value=SimpleNamespace(stdout="", stderr="")),
    )
    ready = Mock(side_effect=[
        RuntimeError("Nouveau worker échoué"),
        RuntimeError("Restauration échouée"),
    ])
    monkeypatch.setattr(deployer, "wait_ready", ready)
    with pytest.raises(RuntimeError, match="Restauration échouée"):
        deployer.deploy(NEW, "sha256:new-image")
    assert ready.call_args.args == (OLD,)


def test_modified_asset_is_refused(deployer):
    deployer.ASSETS.mkdir()
    asset = deployer.ASSETS / "model.bin"
    original = b"original model"
    asset.write_bytes(original)
    manifest = {
        "files_sha256": {"model.bin": hashlib.sha256(original).hexdigest()},
    }
    (deployer.ASSETS / "deployment-assets-manifest.json").write_text(
        json.dumps(manifest), encoding="utf-8",
    )
    deployer.verify_assets()
    asset.write_bytes(b"modified model")
    with pytest.raises(RuntimeError, match="modifié"):
        deployer.verify_assets()


@pytest.mark.parametrize("restore", [False, True])
def test_prepare_verifies_image_and_controls_download(
    deployer, monkeypatch, restore,
):
    monkeypatch.setattr(deployer, "verify_assets", Mock())
    if restore:
        monkeypatch.setenv("LOGANALYZER_RESTORE", "1")
    else:
        monkeypatch.delenv("LOGANALYZER_RESTORE", raising=False)
    runner = Mock()
    monkeypatch.setattr(deployer.subprocess, "run", runner)
    inspector = Mock(return_value={
        "Id": "sha256:verified",
        "Config": {"Labels": {"org.opencontainers.image.revision": NEW}},
    })
    monkeypatch.setattr(deployer, "inspect", inspector)

    assert deployer.prepare(NEW) == "sha256:verified"
    inspector.assert_called_once_with(
        "ghcr.io/bigdata-loganalyser/loganalyzer-nlp:" + NEW
    )
    if restore:
        runner.assert_not_called()
    else:
        command = runner.call_args.args[0]
        assert command[-3:] == [
            "docker", "pull",
            "ghcr.io/bigdata-loganalyser/loganalyzer-nlp:" + NEW,
        ]


def test_prepare_rejects_wrong_image_revision(deployer, monkeypatch):
    monkeypatch.setattr(deployer, "verify_assets", Mock())
    monkeypatch.setenv("LOGANALYZER_RESTORE", "1")
    monkeypatch.setattr(deployer, "inspect", lambda name: {
        "Id": "sha256:wrong",
        "Config": {"Labels": {"org.opencontainers.image.revision": OLD}},
    })
    with pytest.raises(RuntimeError, match="Révision"):
        deployer.prepare(NEW)


@pytest.mark.parametrize("present", [False, True])
def test_previous_container_lookup(deployer, monkeypatch, present):
    names = deployer.CONTAINER + "\n" if present else "another-container\n"
    runner = Mock(return_value=SimpleNamespace(stdout=names))
    inspector = Mock(return_value={"Image": "previous-image"})
    monkeypatch.setattr(deployer.subprocess, "run", runner)
    monkeypatch.setattr(deployer, "inspect", inspector)

    result = deployer.previous_container()
    if present:
        assert result == {"Image": "previous-image"}
        inspector.assert_called_once_with(deployer.CONTAINER)
    else:
        assert result is None
        inspector.assert_not_called()


def test_inspect_decodes_docker_metadata(deployer, monkeypatch):
    reader = Mock(return_value='[{"Id": "container-id"}]')
    monkeypatch.setattr(deployer.subprocess, "check_output", reader)
    assert deployer.inspect("example") == {"Id": "container-id"}
    assert reader.call_args.args[0] == ["docker", "inspect", "example"]


def test_mapping_runs_before_worker_in_a_separate_container(
    deployer, monkeypatch,
):
    directory = deployer.ROOT / "elasticsearch/mappings"
    directory.mkdir(parents=True)
    (directory / "nlp-v1.json").write_text(json.dumps({
        "properties": {
            "policy_id": {"type": "keyword"},
            "source_sha256": {"type": "keyword"},
        },
    }))
    runner = Mock()
    monkeypatch.setattr(deployer.subprocess, "run", runner)

    deployer.install_mapping("sha256:verified")

    command = runner.call_args.args[0]
    assert command[:4] == ["docker", "run", "--rm", "-i"]
    assert command[-2:] == ["sha256:verified", "-"]
    assert command[command.index("--network") + 1] == deployer.NETWORK
    assert "--read-only" in command
    assert f"type=bind,source={deployer.RUNTIME},target=/state" in command
    code = runner.call_args.kwargs["input"]
    assert "expected_cluster = 'loganalyzer-production'" in code
    assert "apply = True" in code
    compile(code, "<production-mapping>", "exec")


def test_incomplete_mapping_does_not_launch_container(deployer, monkeypatch):
    directory = deployer.ROOT / "elasticsearch/mappings"
    directory.mkdir(parents=True)
    (directory / "nlp-v1.json").write_text('{"properties": {}}')
    runner = Mock()
    monkeypatch.setattr(deployer.subprocess, "run", runner)
    with pytest.raises(RuntimeError, match="Mapping NLP incomplet"):
        deployer.install_mapping("sha256:verified")
    runner.assert_not_called()


def test_readiness_is_checked_again_after_initial_cycles(deployer, monkeypatch):
    ready = Mock()
    pause = Mock()
    monkeypatch.setattr(deployer.staging_nlp, "CONTAINER", "temporary-test-value")
    monkeypatch.setattr(deployer.staging_nlp, "wait_ready", ready)
    monkeypatch.setattr(deployer.time, "sleep", pause)

    deployer.wait_ready(NEW)

    assert ready.call_count == 2
    assert all(call.args == (NEW,) for call in ready.call_args_list)
    pause.assert_called_once_with(6)
    assert deployer.staging_nlp.CONTAINER == deployer.CONTAINER


@pytest.mark.parametrize("action", ["preflight", "deploy"])
def test_command_dispatch(deployer, monkeypatch, action):
    import sys

    monkeypatch.setattr(sys, "argv", ["production_nlp.py", action, NEW])
    authorize = Mock()
    prepare = Mock(return_value="sha256:verified")
    deploy = Mock()
    monkeypatch.setattr(deployer, "authorize", authorize)
    monkeypatch.setattr(deployer, "prepare", prepare)
    monkeypatch.setattr(deployer, "deploy", deploy)

    deployer.main()

    prepare.assert_called_once_with(NEW)
    if action == "deploy":
        authorize.assert_called_once_with(NEW)
        deploy.assert_called_once_with(NEW, "sha256:verified")
    else:
        authorize.assert_not_called()
        deploy.assert_not_called()


def test_invalid_revision_never_prepares_image(deployer, monkeypatch):
    import sys

    monkeypatch.setattr(sys, "argv", [
        "production_nlp.py", "deploy", "invalid",
    ])
    prepare = Mock()
    monkeypatch.setattr(deployer, "prepare", prepare)
    with pytest.raises(SystemExit):
        deployer.main()
    prepare.assert_not_called()
