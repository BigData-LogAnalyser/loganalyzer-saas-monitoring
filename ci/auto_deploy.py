"""Déployer depuis Ubuntu la dernière version validée de main."""
import argparse
import fcntl
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from urllib.request import urlopen

REPO = 'BigData-LogAnalyser/loganalyzer-saas-monitoring'
URL = f'https://github.com/{REPO}.git'
REQUIRED = {'Validation CI', 'Publication dans GHCR', 'Vérification des images GHCR'}


def api(path):
    with urlopen(f'https://api.github.com/repos/{REPO}/actions/{path}', timeout=25) as response:
        return json.load(response)


def approved(sha):
    runs = api('workflows/ci.yml/runs?branch=main&event=push&per_page=1')['workflow_runs']
    if not runs:
        return False
    run = runs[0]
    expected = dict(head_sha=sha, head_branch='main', event='push', conclusion='success',
                    status='completed', path='.github/workflows/ci.yml')
    if any(run.get(k) != v for k, v in expected.items()):
        return False
    jobs = api(f"runs/{int(run['id'])}/jobs?filter=latest&per_page=100")['jobs']
    passed = {job['name'] for job in jobs if job['head_sha'] == sha and job['conclusion'] == 'success'}
    return REQUIRED <= passed


def git(*args):
    return subprocess.check_output(['git', *args], text=True, timeout=120).strip()


def latest():
    sha, ref = git('ls-remote', '--exit-code', URL, 'refs/heads/main').split()
    if ref != 'refs/heads/main' or not re.fullmatch('[0-9a-f]{40}', sha):
        raise ValueError('Révision de main invalide')
    return sha


def checkout(state, sha):
    # Un chemin par version garde intacts les fichiers montés dans Logstash.
    path = state / 'releases' / sha
    if not path.exists():
        path.parent.mkdir(exist_ok=True)
        with TemporaryDirectory(dir=path.parent) as temp:
            candidate = Path(temp) / 'main'
            git('clone', '--depth=1', '--branch=main', URL, str(candidate))
            if git('-C', str(candidate), 'rev-parse', 'HEAD') != sha:
                raise ValueError('main a changé pendant le téléchargement')
            candidate.rename(path)
    if git('-C', str(path), 'rev-parse', 'HEAD') != sha:
        raise ValueError('La copie locale ne correspond plus à main')
    if git('-C', str(path), 'status', '--porcelain', '--ignored'):
        raise ValueError('Copie de déploiement modifiée')
    return path


def deploy(state, check=False, retry=False):
    sha = latest()
    current = state / 'current'
    attempted = state / 'attempted'
    if current.exists() and current.read_text().strip() == sha:
        print('Version déjà déployée', sha)
        return
    if not approved(sha):
        print('En attente de la CI et de GHCR', sha)
        return
    print('Version validée', sha, flush=True)
    if check:
        return
    if not retry and attempted.exists() and attempted.read_text().strip() == sha:
        raise RuntimeError('Tentative précédente inachevée. Vérifier les journaux avant --retry.')
    path = checkout(state, sha)
    if latest() != sha:
        print('main a changé, attente du prochain contrôle')
        return
    attempted.write_text(sha + '\n')
    subprocess.run(['bash', 'ci/staging.sh', 'deploy', sha], cwd=path, check=True)
    attempted.replace(current)
    print('Déploiement réussi', sha)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--check', action='store_true', help='Vérifier sans déployer')
    group.add_argument('--retry', action='store_true', help='Réessayer après diagnostic')
    args = parser.parse_args()
    state = Path.home() / '.local/state/loganalyzer/cd'
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (state / 'deploy.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        deploy(state, args.check, args.retry)


if __name__ == '__main__':
    main()
