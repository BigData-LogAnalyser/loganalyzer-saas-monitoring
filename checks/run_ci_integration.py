#!/usr/bin/env python3
"""Lancer puis supprimer uniquement une stack d'intégration à nom aléatoire."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[1]
SERVICES = {'redis', 'mongodb', 'elasticsearch', 'logstash', 'webapp', 'tracker', 'integration'}
VOLUMES = {'test_mongo_data', 'test_es_data', 'test_logstash_data', 'test_uploads'}


def validate_config(model, project, reports):
    """Refuser toute exposition ou tout stockage partagé avec une autre stack."""
    if not re.fullmatch(r'loganalyzer-ci-[0-9a-f]{12}', project):
        raise ValueError('Nom de projet CI incorrect.')
    if model.get('name') != project or set(model.get('services', {})) != SERVICES:
        raise ValueError('Périmètre de services inattendu.')
    if set(model.get('volumes', {})) != VOLUMES:
        raise ValueError('Périmètre de volumes inattendu.')
    for key, value in model['volumes'].items():
        if value.get('external') or value.get('name') != project + '_' + key:
            raise ValueError('Volume non isolé : ' + key)
    for key, value in model.get('networks', {}).items():
        if value.get('external') or value.get('name') != project + '_' + key:
            raise ValueError('Réseau non isolé : ' + key)
    for name, service in model['services'].items():
        if service.get('ports') or service.get('container_name') or service.get('network_mode'):
            raise ValueError('Exposition ou nom partagé interdit : ' + name)
        if service.get('image') and service.get('build'):
            raise ValueError('Tag de build partagé interdit : ' + name)
        for mount in service.get('volumes', []):
            if mount['type'] == 'volume' and mount['source'] not in VOLUMES:
                raise ValueError('Volume de service non isolé.')
            if mount['type'] == 'bind' and not mount.get('read_only', False):
                if name != 'integration' or Path(mount['source']).resolve() != reports.resolve():
                    raise ValueError('Montage hôte accessible en écriture hors rapports.')


def main():
    if not shutil.which('docker'):
        raise SystemExit('Docker et Docker Compose doivent être disponibles sur cette machine.')
    run_id = uuid4().hex
    project = 'loganalyzer-ci-' + run_id[:12]
    reports = ROOT / 'reports' / ('integration-' + run_id)
    reports.mkdir(parents=True, exist_ok=False)
    env = {key: value for key, value in os.environ.items() if not key.startswith('COMPOSE_')}
    env.update(CI_RUN_ID=run_id, CI_UID=str(os.getuid()), CI_GID=str(os.getgid()), CI_REPORT_DIR=str(reports))
    command = ['docker', 'compose', '--env-file', str(ROOT / 'ci/integration.env'),
               '-f', str(ROOT / 'compose.ci.yml'), '-p', project]
    manifest = {'project': project, 'run_id': run_id, 'result': 'IN_PROGRESS'}
    started = False
    code = 1
    print('Projet temporaire :', project, flush=True)
    print('Rapports conservés :', reports, flush=True)
    try:
        subprocess.run(command + ['version'], cwd=ROOT, env=env, timeout=20, check=True)
        rendered = subprocess.check_output(command + ['config', '--format', 'json'],
                                           cwd=ROOT, env=env, timeout=30, text=True)
        model = json.loads(rendered)
        validate_config(model, project, reports)
        (reports / 'compose.json').write_text(rendered, encoding='utf-8')
        manifest['commit'] = subprocess.check_output(
            ['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
        manifest['worktree_dirty'] = bool(subprocess.check_output(
            ['git', 'status', '--porcelain'], cwd=ROOT, text=True).strip())
        # Après cette validation, toute opération Docker vise uniquement ce projet.
        started = True
        # Isoler les erreurs réseau sans jamais rejouer un test en échec.
        pull = command + ['pull', '--policy', 'missing', 'elasticsearch', 'mongodb', 'redis', 'logstash']
        subprocess.run(['bash', 'ci/pull-retry.sh', *pull], cwd=ROOT, env=env, timeout=600, check=True)
        steps = [
            (['build', 'webapp', 'tracker', 'integration'], 900),
            (['up', '-d', '--wait', '--wait-timeout', '300',
              'elasticsearch', 'mongodb', 'redis', 'logstash'], 360),
            (['run', '--rm', '--no-deps', 'integration', 'python', 'ci/bootstrap_integration.py'], 90),
            (['up', '-d', '--wait', '--wait-timeout', '180', 'webapp', 'tracker'], 240),
            (['run', '--rm', '--no-deps', 'integration'], 600),
        ]
        for arguments, timeout in steps:
            print('+ docker compose', ' '.join(arguments), flush=True)
            subprocess.run(command + arguments, cwd=ROOT, env=env, timeout=timeout, check=True)
        code = 0
    except subprocess.CalledProcessError as error:
        code = error.returncode or 1
        manifest['error'] = str(error)
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        manifest['error'] = str(error)
    except KeyboardInterrupt:
        code = 130
        manifest['error'] = 'Interruption utilisateur.'
    finally:
        if started:
            with (reports / 'services.log').open('w', encoding='utf-8') as output:
                try:
                    subprocess.run(command + ['logs', '--no-color', '--timestamps'], cwd=ROOT, env=env,
                                   stdout=output, stderr=subprocess.STDOUT, timeout=45, check=False)
                except (OSError, subprocess.TimeoutExpired) as error:
                    output.write(str(error))
            try:
                cleanup = subprocess.run(command + ['down', '--volumes', '--remove-orphans', '--timeout', '20'],
                                         cwd=ROOT, env=env, timeout=120, check=False)
                manifest['cleanup_succeeded'] = cleanup.returncode == 0
            except (OSError, subprocess.TimeoutExpired) as error:
                manifest['cleanup_succeeded'] = False
                manifest['cleanup_error'] = str(error)
            if not manifest['cleanup_succeeded']:
                code = code or 1
                print('Nettoyage incomplet : consulter le bilan, projet concerné :', project, file=sys.stderr)
        manifest['result'] = 'PASS' if code == 0 else 'FAIL'
        manifest['exit_code'] = code
        (reports / 'run.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
        print('Bilan :', reports / 'run.json', flush=True)
    return code


if __name__ == '__main__':
    raise SystemExit(main())
