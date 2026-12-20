"""Préparer et déployer le worker NLP dans la promotion manuelle de production."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ci import staging_nlp  # noqa: E402
from checks import install_staging_nlp_mapping as mapping_installer  # noqa: E402

BASE = Path.home() / ".local/state/loganalyzer/production"
ASSETS = BASE / "nlp-assets/balanced-v1"
RUNTIME = BASE / "nlp-runtime"
CONTAINER = "loganalyzer-production-nlp_worker-1"
NETWORK = "loganalyzer-production_loganalyzer_net"


def inspect(name):
    return json.loads(subprocess.check_output(
        ["docker", "inspect", name], text=True,
    ))[0]


def previous_container():
    result = subprocess.run(
        ["docker", "container", "ls", "-a", "--format", "{{.Names}}"],
        capture_output=True, text=True, check=True,
    )
    return inspect(CONTAINER) if CONTAINER in result.stdout.splitlines() else None


def authorize(revision):
    """Exiger la copie et le verrou utilisés par la promotion de production."""
    lock = BASE / "deploy.lock"
    descriptor = Path("/proc/self/fd/8")
    if (
        ROOT.resolve() != (BASE / "releases" / revision).resolve()
        or not lock.exists()
        or not descriptor.exists()
        or not descriptor.samefile(lock)
        or not (BASE / "pending").is_file()
        or (BASE / "pending").read_text().strip() != revision
    ):
        raise RuntimeError("Utiliser la promotion manuelle ci/production.sh.")


def verify_assets():
    if ASSETS.is_symlink() or RUNTIME.is_symlink():
        raise RuntimeError("Dossier NLP symbolique refusé.")
    manifest = json.loads(
        (ASSETS / "deployment-assets-manifest.json").read_text(encoding="utf-8")
    )
    files = manifest.get("files_sha256")
    if not isinstance(files, dict) or not files:
        raise RuntimeError("Inventaire des modèles absent.")
    for relative, expected in files.items():
        path = ASSETS / relative
        if not path.resolve().is_relative_to(ASSETS.resolve()):
            raise RuntimeError("Chemin de modèle hors du dossier autorisé.")
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        if digest.hexdigest() != expected:
            raise RuntimeError("Fichier de modèle modifié : " + relative)


def prepare(revision):
    verify_assets()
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
    return metadata["Id"]


def compose():
    return [
        "docker", "compose", "--project-directory", str(ROOT),
        "--env-file", str(RUNTIME / "compose.env"),
        "-p", "loganalyzer-production",
        "-f", str(ROOT / "compose.production-nlp.yml"),
    ]


def install_mapping(image):
    mapping = json.loads(
        (ROOT / "elasticsearch/mappings/nlp-v1.json").read_text(encoding="utf-8")
    )
    if not {"policy_id", "source_sha256"} <= mapping.get("properties", {}).keys():
        raise RuntimeError("Mapping NLP incomplet.")
    code = (
        "expected_cluster = 'loganalyzer-production'\n"
        + "mapping = " + repr(mapping) + "\n"
        + "apply = True\n"
        + mapping_installer.REMOTE
    )
    subprocess.run([
        "docker", "run", "--rm", "-i", "--network", NETWORK,
        "--user", f"{os.getuid()}:{os.getgid()}",
        "--read-only", "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges:true",
        "--mount", f"type=bind,source={RUNTIME},target=/state",
        "--entrypoint", "python", image, "-",
    ], input=code, text=True, check=True)


def wait_ready(revision):
    staging_nlp.CONTAINER = CONTAINER
    staging_nlp.wait_ready(revision)
    # Vérifier également que le worker survit à ses premiers passages.
    time.sleep(6)
    staging_nlp.wait_ready(revision)


def deploy(revision, image):
    authorize(revision)
    previous = previous_container()
    env_file = RUNTIME / "compose.env"
    original = env_file.read_text(encoding="utf-8") if env_file.exists() else None
    previous_revision = None
    if previous:
        previous_revision = previous["Config"].get("Labels", {}).get(
            "org.opencontainers.image.revision"
        )
        if original is None or not re.fullmatch(
            r"[0-9a-f]{40}", previous_revision or ""
        ):
            raise RuntimeError("Configuration précédente non restaurable.")

    RUNTIME.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    if original is not None:
        backup = RUNTIME / ("compose.env.before-" + stamp)
        backup.write_text(original, encoding="utf-8")
        backup.chmod(0o600)

    settings = {
        "NLP_RUNTIME_IMAGE": image,
        "NLP_UID": str(os.getuid()),
        "NLP_GID": str(os.getgid()),
        "NLP_MODEL_DIR": str(ASSETS),
        "NLP_RUN_DIR_HOST": str(RUNTIME),
        "NLP_PRODUCTION_NETWORK": NETWORK,
    }
    if any("'" in value or "\n" in value for value in settings.values()):
        raise RuntimeError("Valeur de configuration non prise en charge.")
    updated = "".join(f"{key}='{value}'\n" for key, value in settings.items())

    try:
        env_file.write_text(updated, encoding="utf-8")
        env_file.chmod(0o600)
        subprocess.run(compose() + ["config", "--quiet"], check=True)
        install_mapping(image)
        subprocess.run(
            compose() + ["up", "-d", "--no-deps", "nlp_worker"], check=True,
        )
        wait_ready(revision)
    except Exception:
        logs = subprocess.run(
            ["docker", "logs", "--tail", "200", CONTAINER],
            capture_output=True, text=True,
        )
        (RUNTIME / ("failure-" + stamp + ".log")).write_text(
            logs.stdout + logs.stderr, encoding="utf-8",
        )
        if previous:
            env_file.write_text(original, encoding="utf-8")
            subprocess.run(
                compose() + ["up", "-d", "--no-deps", "nlp_worker"], check=True,
            )
            wait_ready(previous_revision)
            print("Ancien worker NLP restauré et vérifié.", flush=True)
        else:
            # Premier démarrage : retirer uniquement notre nouveau worker.
            if previous_container() is not None:
                subprocess.run(["docker", "rm", "-f", CONTAINER], check=True)
            if original is None:
                env_file.unlink(missing_ok=True)
            else:
                env_file.write_text(original, encoding="utf-8")
            print("Premier démarrage annulé ; état et diagnostic conservés.", flush=True)
        raise
    print("Worker NLP production prêt sur " + revision, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["preflight", "deploy"])
    parser.add_argument("revision")
    args = parser.parse_args()
    if not re.fullmatch(r"[0-9a-f]{40}", args.revision):
        parser.error("Révision incorrecte.")
    if args.action == "deploy":
        authorize(args.revision)
    image = prepare(args.revision)
    if args.action == "deploy":
        deploy(args.revision, image)
    else:
        print("Image et fichiers du modèle production vérifiés.")


if __name__ == "__main__":
    main()
