"""Vérification hors ligne des deux modèles Compose et du refus de promotion."""
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def model(target, env):
    return json.loads(subprocess.check_output(
        ['bash', 'ci/stack.sh', target, 'model', 'HEAD'], env=env))


def check(config, target, web, kibana):
    project = 'loganalyzer-' + target
    require(config['name'] == project, 'Projet incorrect')
    for group in ('volumes', 'networks'):
        for key, value in config[group].items():
            require(value['name'] == project + '_' + key and not value.get('external'), key)
    services = config['services']
    ports = {(name, port['host_ip'], str(port['published'])) for name, service in services.items()
             for port in service.get('ports', [])}
    require(ports == {('webapp', '127.0.0.1', web), ('kibana', '127.0.0.1', kibana)}, 'Ports incorrects')
    for name in ('webapp', 'tracker'):
        require(services[name]['environment']['MONGODB_DATABASE'] == 'loganalyzer_' + target, name)
    require(services['elasticsearch']['environment']['cluster.name'] == project, 'Cluster incorrect')
    require(services['webapp']['environment']['KIBANA_PUBLIC_URL'] == 'http://localhost:' + kibana, 'URL Kibana')
    return services


def main():
    with TemporaryDirectory() as home:
        env = dict(os.environ, HOME=home, WEB_PORT='8001', MONGODB_DATABASE='dev')
        stage = check(model('staging', env), 'staging', '18000', '15602')
        prod = check(model('production', env), 'production', '28000', '25602')
        require(prod.keys() == stage.keys(), 'Services différents')
        for name, service in prod.items():
            require(service.get('restart', 'no') == 'no', name)
            require('build' not in service and service['image'] == stage[name]['image'], name)
        state = Path(home) / '.local/state/loganalyzer/cd'
        state.mkdir(parents=True)
        (state / 'current').write_text('a' * 40)
        result = subprocess.run(['bash', 'ci/production.sh', 'deploy', 'b' * 40],
                                env=env, capture_output=True, text=True)
        require(result.returncode and 'Confirmer le SHA' in result.stderr, 'Refus du mauvais SHA attendu')
        require(not (state.parent / 'production/pending').exists(), 'Promotion imprévue')
    print('OK : modèles isolés, images identiques, production manuelle et mauvais SHA refusé.')


if __name__ == '__main__':
    main()
