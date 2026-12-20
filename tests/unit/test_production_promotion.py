"""Exécuter la promotion Bash dans un environnement simulé."""
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[2]
NEW = "a" * 40
OLD = "b" * 40


def executable(path, content):
    path.write_text(content, encoding="utf-8")
    path.chmod(0o755)


@pytest.fixture
def promotion(tmp_path):
    home = tmp_path / "home"
    repo = tmp_path / "repo"
    tools = tmp_path / "tools"
    tools.mkdir()
    (repo / "ci").mkdir(parents=True)
    shutil.copy2(ROOT / "ci/production.sh", repo / "ci/production.sh")

    # Le contrôle du worker staging est simulé ici ;
    # ses contrôles réels sont couverts par les tests du worker.
    (repo / "ci/__init__.py").write_text("")
    (repo / "ci/staging_nlp.py").write_text(
        'import os\n'
        'def inspect(name):\n'
        '    return {"Image": "sha256:" + os.environ["TEST_NEW"]}\n'
        'def wait_ready(revision):\n'
        '    assert revision == os.environ["TEST_NEW"]\n'
    )

    base = home / ".local/state/loganalyzer"
    stage = base / "cd"
    prod = base / "production"
    stage.mkdir(parents=True)
    (stage / "current").write_text(NEW)
    prod.mkdir()
    (prod / "current").write_text(OLD)
    log = tmp_path / "calls.log"

    stack = '''#!/usr/bin/env bash
set -eu
printf 'stack %s %s\\n' "$2" "$3" >> "$TEST_LOG"
if [[ $2 == deploy && $3 == "$TEST_NEW" && ${TEST_FAIL_NEW:-0} == 1 ]]; then
  exit 1
fi
if [[ $2 == deploy && $3 == "$TEST_OLD" && ${TEST_FAIL_OLD:-0} == 1 ]]; then
  exit 1
fi
'''
    for release in [
        stage / "releases" / NEW,
        prod / "releases" / NEW,
        prod / "releases" / OLD,
    ]:
        (release / ".git").mkdir(parents=True)
        (release / "ci").mkdir()
        (release / "compose.production.yml").write_text("services: {}\n")
        executable(release / "ci/stack.sh", stack)
        for directory in ["pipeline", "live", "scripts"]:
            (release / "logstash" / directory).mkdir(parents=True)
        for name in [
            "pipelines.yml", "pipeline/test.conf", "live/test.conf",
            "scripts/test.rb",
        ]:
            (release / "logstash" / name).write_text("test\n")

    python_header = "#!" + sys.executable + "\n"
    executable(tools / "git", python_header + '''
import pathlib
import sys
args = sys.argv[1:]
if len(args) >= 3 and args[0] == "-C":
    if args[2] == "rev-parse":
        print(pathlib.Path(args[1]).name)
    elif args[2] != "status":
        raise SystemExit("Unexpected git command")
else:
    raise SystemExit("Unexpected git command")
''')
    executable(tools / "docker", python_header + '''
import json
import os
import sys
args = sys.argv[1:]
with open(os.environ["TEST_LOG"], "a") as log:
    log.write("docker " + " ".join(args) + "\\n")
if args[:2] == ["image", "inspect"]:
    if "-f" in args:
        print("sha256:" + os.environ["TEST_NEW"])
    else:
        print(json.dumps([{"Id": "sha256:" + os.environ["TEST_NEW"]}]))
elif args and args[0] == "inspect":
    if "{{.State.Health.Status}}" in args:
        print("healthy")
    elif "{{.Image}}" in args:
        print("sha256:" + os.environ["TEST_NEW"])
    else:
        raise SystemExit("Unexpected inspect")
elif args[:2] == ["container", "ls"]:
    print("loganalyzer-production-nlp_worker-1")
elif args[:2] == ["rm", "-f"]:
    assert args[2:] == ["loganalyzer-production-nlp_worker-1"]
else:
    raise SystemExit("Unexpected docker command")
''')
    executable(tools / "curl", '#!/bin/sh\nprintf \'{"status":"ok"}\\n\'\n')
    executable(
        tools / "awk",
        '#!/bin/sh\nprintf "%s\\n" "${TEST_MEMORY:-20480}"\n',
    )

    env = dict(
        os.environ,
        HOME=str(home),
        PATH=str(tools) + os.pathsep + os.environ["PATH"],
        PYTHONPATH=str(repo),
        TEST_LOG=str(log),
        TEST_NEW=NEW,
        TEST_OLD=OLD,
        TEST_FAIL_NEW="0",
        TEST_FAIL_OLD="0",
        TEST_MEMORY="20480",
    )

    def run():
        return subprocess.run(
            ["bash", str(repo / "ci/production.sh"), "deploy", NEW],
            cwd=repo, env=env, capture_output=True, text=True, timeout=20,
        )

    return run, env, prod, log


@pytest.mark.parametrize("old_has_nlp", [False, True])
@pytest.mark.parametrize("outcome", ["success", "restored", "rollback_failed"])
def test_global_promotion_paths(promotion, old_has_nlp, outcome):
    run, env, prod, log = promotion
    if old_has_nlp:
        (prod / "releases" / OLD / "ci/production_nlp.py").write_text("# present\n")
    if outcome != "success":
        env["TEST_FAIL_NEW"] = "1"
    if outcome == "rollback_failed":
        env["TEST_FAIL_OLD"] = "1"

    result = run()
    calls = log.read_text()

    assert f"stack verify {OLD}" in calls
    assert f"stack deploy {NEW}" in calls

    if outcome == "success":
        assert result.returncode == 0, result.stdout + result.stderr
        assert (prod / "current").read_text().strip() == NEW
        assert not (prod / "pending").exists()
        assert not (prod / "rollback-failed").exists()
        assert f"stack deploy {OLD}" not in calls
    else:
        assert result.returncode != 0
        assert (prod / "current").read_text().strip() == OLD
        assert f"stack deploy {OLD}" in calls
        assert (prod / "failed").read_text().strip() == NEW
        removed = "docker rm -f loganalyzer-production-nlp_worker-1" in calls
        assert removed is (not old_has_nlp)
        if outcome == "restored":
            assert not (prod / "pending").exists()
            assert not (prod / "rollback-failed").exists()
            assert "Version précédente restaurée" in result.stderr
        else:
            assert (prod / "pending").read_text().strip() == OLD
            assert (prod / "rollback-failed").exists()
            assert "Restauration échouée" in result.stderr


def test_insufficient_memory_prevents_service_changes(promotion):
    run, env, prod, log = promotion
    env["TEST_MEMORY"] = "7000"
    result = run()
    assert result.returncode != 0
    assert "12 Gio" in result.stderr
    assert "stack deploy" not in log.read_text()
    assert (prod / "current").read_text().strip() == OLD
    assert not (prod / "pending").exists()
