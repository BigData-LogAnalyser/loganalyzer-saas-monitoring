"""Exercice Docker isolé, à lancer depuis la racine du dépôt."""
import subprocess as sp
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
from ci import auto_deploy as cd  # noqa: E402

script = """set -eu
if [ -n "$LOGANALYZER_PENDING" ]; then
    echo "$2" > "$LOGANALYZER_PENDING"
fi
echo "$2" >> ../../calls
if [ -f ../../cid ]; then
    docker rm -f "$(cat ../../cid)"
    rm ../../cid
fi
image=$(cat image)
echo "Démarrage de $image"
if [ -f panne ]; then
    panne='print("Panne volontaire V2"); raise SystemExit(42)'
    docker run --rm --network none --pull never --entrypoint python "$image" -c "$panne"
    exit 99
fi
docker run -d --network none --pull never --cidfile ../../cid --entrypoint python "$image" -m http.server 8080
"""


def run(*args):
    return sp.check_output(args, text=True).strip()


def release(root, version, image):
    path = root / version
    (path / 'ci').mkdir(parents=True)
    (path / 'ci/staging.sh').write_text(script)
    (path / 'image').write_text(image)
    if version == 'V2':
        (path / 'panne').touch()

    def git(*args):
        return run('git', '-C', str(path), *args)

    git('init', '-q')
    git('add', '.')
    git('-c', 'user.name=Test', '-c', 'user.email=test@example.org', 'commit', '-qm', version)
    sha = git('rev-parse', 'HEAD')
    path.rename(root / 'releases' / sha)
    return sha


def verify(root, expected):
    cid = (root / 'cid').read_text().strip()
    if run('docker', 'inspect', '-f', '{{.Image}}', cid) != expected:
        raise RuntimeError('Image inattendue')
    run('docker', 'exec', cid, 'python', '-c',
        'import urllib.request,time; time.sleep(1); urllib.request.urlopen("http://127.0.0.1:8080/",timeout=5)')
    print('V1 répond en HTTP', cid[:12], flush=True)
    return cid


def exercise(root):
    (root / 'releases').mkdir()
    images = ['ghcr.io/bigdata-loganalyser/loganalyzer-webapp:' + run('git', 'rev-parse', ref)
              for ref in ('08cc06a', '4b8488a')]
    ids = [run('docker', 'image', 'inspect', '-f', '{{.Id}}', image) for image in images]
    old, new = [release(root, v, i) for v, i in zip(('V1', 'V2'), images)]
    cd.approved = lambda sha: sha in (old, new)
    cd.latest = lambda: old
    cd.deploy(root)
    first = verify(root, ids[0])
    cd.latest = lambda: new
    try:
        cd.deploy(root)
    except sp.CalledProcessError as error:
        if error.returncode != 42:
            raise
    else:
        raise RuntimeError('Panne non détectée')
    if verify(root, ids[0]) == first:
        raise RuntimeError('V1 non recréée')
    try:
        cd.deploy(root)
    except RuntimeError as error:
        if '--retry' not in str(error):
            raise
    else:
        raise RuntimeError('V2 non bloquée')
    if ((root / 'current').read_text().strip() != old or (root / 'attempted').read_text().strip() != new
            or (root / 'calls').read_text().splitlines() != [old, new, old]
            or any((root / f).exists() for f in ('pending', 'rollback-failed'))):
        raise RuntimeError('État incohérent')
    print('OK : V1 restaurée, HTTP disponible, nouvelle tentative V2 bloquée.')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        try:
            exercise(root)
        finally:
            if (root / 'cid').exists():
                run('docker', 'rm', '-f', (root / 'cid').read_text().strip())
