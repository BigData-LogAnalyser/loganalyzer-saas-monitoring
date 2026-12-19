"""Aligner le worker NLP sur la révision du déploiement staging."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import time


ROOT = Path(__file__).resolve().parents[1]
RUNTIME = Path.home() / ".local/state/loganalyzer/ml/runtime-staging-worker"
CONTAINER = "loganalyzer-staging-nlp_worker-1"


def inspect(name):
    return json.loads(subprocess.check_output(
        ["docker", "inspect", name], text=True,
    ))[0]


def prepare(revision):
    env_file = RUNTIME / "compose.env"
    if not env_file.is_file():
        raise RuntimeError("Configuration NLP staging absente : préparer les modèles et compose.env.")

    original = env_file.read_text(encoding="utf-8")
    lines = original.splitlines()
    if sum(line.startswith("NLP_RUNTIME_IMAGE=") for line in lines) != 1:
        raise RuntimeError("Configuration de l’image NLP ambiguë.")

    image = "ghcr.io/bigdata-loganalyser/loganalyzer-nlp:" + revision
    if os.environ.get("LOGANALYZER_RESTORE") != "1":
        subprocess.run([
            "bash", str(ROOT / "ci/pull-retry.sh"),
            "docker", "pull", image,
        ], check=True)

    metadata = inspect(image)
    actual = metadata["Config"].get("Labels", {}).get(
        "org.opencontainers.image.revision"
    )
    if actual != revision:
        raise RuntimeError("Révision de l’image NLP incorrecte.")

    updated = "\n".join(
        "NLP_RUNTIME_IMAGE='" + metadata["Id"] + "'"
        if line.startswith("NLP_RUNTIME_IMAGE=") else line
        for line in lines
    ) + "\n"

    command = [
        "docker", "compose", "--project-directory", str(ROOT),
        "--env-file", str(env_file),
        "-p", "loganalyzer-staging",
        "-f", str(ROOT / "compose.staging-nlp.yml"),
    ]
    return env_file, original, updated, command


def wait_ready(revision):
    deadline = time.monotonic() + 180
    while True:
        current = inspect(CONTAINER)
        if not current["State"]["Running"] or current["RestartCount"]:
            raise RuntimeError("Le worker NLP ne reste pas démarré.")
        actual = current["Config"].get("Labels", {}).get(
            "org.opencontainers.image.revision"
        )
        if actual != revision:
            raise RuntimeError("Le worker utilise une autre révision.")
        logs = subprocess.check_output([
            "docker", "logs", "--since", current["State"]["StartedAt"],
            CONTAINER,
        ], text=True, stderr=subprocess.STDOUT)
        if "Programme NLP prêt" in logs:
            return
        if time.monotonic() >= deadline:
            raise RuntimeError("Worker NLP pas prêt après 180 secondes.")
        time.sleep(2)


def deploy(revision, prepared):
    env_file, original, updated, command = prepared
    previous = inspect(CONTAINER)
    previous_revision = previous["Config"].get("Labels", {}).get(
        "org.opencontainers.image.revision"
    )
    if not isinstance(previous_revision, str) or not re.fullmatch(
        r"[0-9a-f]{40}", previous_revision
    ):
        raise RuntimeError("Révision précédente du worker introuvable.")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup = RUNTIME / ("compose.env.before-auto-" + stamp)
    backup.write_text(original, encoding="utf-8")
    backup.chmod(0o600)

    try:
        env_file.write_text(updated, encoding="utf-8")
        subprocess.run(command + ["config", "--quiet"], check=True)
        subprocess.run(
            command + ["up", "-d", "--no-deps", "nlp_worker"], check=True,
        )
        wait_ready(revision)
        subprocess.run([
            "python3", str(ROOT / "checks/install_staging_nlp_mapping.py"),
            "--apply",
        ], check=True)
    except Exception:
        env_file.write_text(original, encoding="utf-8")
        subprocess.run(
            command + ["up", "-d", "--no-deps", "nlp_worker"], check=True,
        )
        wait_ready(previous_revision)
        print("Version précédente du worker restaurée et prête.", flush=True)
        raise

    print("Worker NLP prêt sur " + revision, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["preflight", "deploy"])
    parser.add_argument("revision")
    args = parser.parse_args()
    if not re.fullmatch(r"[0-9a-f]{40}", args.revision):
        parser.error("Révision incorrecte.")

    prepared = prepare(args.revision)
    if args.action == "preflight":
        print("Image et configuration NLP staging disponibles.", flush=True)
    else:
        deploy(args.revision, prepared)


if __name__ == "__main__":
    main()
