"""Configure local demo reviewer credentials without printing their values."""
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(path):
    return dict(line.split('=', 1) for line in path.read_text().splitlines()
                if '=' in line and not line.lstrip().startswith('#')) if path.exists() else {}


def update(path, values):
    lines = path.read_text().splitlines() if path.exists() else []
    found = set()
    for i, line in enumerate(lines):
        key = line.split('=', 1)[0]
        if key in values:
            lines[i] = key + '=' + values[key]
            found.add(key)
    lines.extend(key + '=' + value for key, value in values.items() if key not in found)
    path.write_text('\n'.join(lines) + '\n')
    path.chmod(0o600)


if __name__ == '__main__':
    env = ROOT / '.env'
    if not env.exists():
        raise SystemExit('Create .env from .env.example and set PostgreSQL credentials first.')
    current = read(env)
    shared = {'CLAIMFORGE_ENABLE_DEMO_ROLES': '1'}
    for role in ('ANALYST', 'MANAGER', 'EDITOR'):
        key = 'CLAIMFORGE_DEMO_' + role
        shared[key] = current.get(key) or secrets.token_urlsafe(32)
    update(env, {**shared, 'CLAIMFORGE_DEMO_AUTOSTART':'true',
                 'CLAIMFORGE_DEMO_COUNT':'20', 'CLAIMFORGE_DEMO_SEED':'42'})
    update(ROOT / 'web' / '.env.local', shared)
    print('Local demo configured: 20 startup claims and independent analyst, manager, editor credentials.')
