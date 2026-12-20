"""Vérifier la destination du programme de mapping sans lancer Docker."""
import importlib.util
from pathlib import Path
import sys
from unittest.mock import Mock

import pytest


ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def installer():
    spec = importlib.util.spec_from_file_location(
        "tested_mapping_destination",
        ROOT / "checks/install_staging_nlp_mapping.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("environment", ["staging", "production"])
@pytest.mark.parametrize("apply", [False, True])
def test_container_and_cluster_match_destination(
    installer, monkeypatch, environment, apply,
):
    arguments = ["installer", "--environment", environment]
    if apply:
        arguments.append("--apply")
    monkeypatch.setattr(sys, "argv", arguments)
    runner = Mock()
    monkeypatch.setattr(installer.subprocess, "run", runner)

    installer.main()

    options = runner.call_args
    command = options.args[0]
    assert command == [
        "docker", "exec", "-i",
        f"loganalyzer-{environment}-nlp_worker-1", "python", "-",
    ]
    code = options.kwargs["input"]
    assert f"expected_cluster = 'loganalyzer-{environment}'\n" in code
    assert f"apply = {apply!r}\n" in code
    assert 'if call("/").get("cluster_name") != expected_cluster:' in code
    assert options.kwargs["check"] is True
    compile(code, "<mapping-test>", "exec")


def test_default_destination_remains_staging(installer, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["installer"])
    runner = Mock()
    monkeypatch.setattr(installer.subprocess, "run", runner)
    installer.main()
    assert "loganalyzer-staging-nlp_worker-1" in runner.call_args.args[0]
    assert "apply = False\n" in runner.call_args.kwargs["input"]


def test_unknown_destination_does_not_launch_docker(installer, monkeypatch):
    monkeypatch.setattr(sys, "argv", [
        "installer", "--environment", "other",
    ])
    runner = Mock()
    monkeypatch.setattr(installer.subprocess, "run", runner)
    with pytest.raises(SystemExit):
        installer.main()
    runner.assert_not_called()
