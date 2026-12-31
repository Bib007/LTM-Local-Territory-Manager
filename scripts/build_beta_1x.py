#!/usr/bin/env python3
"""Prepare a separate Home Assistant 1.x beta repository; does not publish."""
import argparse
import hashlib
from pathlib import Path
import re

import build_beta


def entries():
    version = build_beta.release.version()
    if not re.fullmatch(r'1\.\d+\.\d+-beta\.\d+', version):
        raise ValueError('The 1.x beta channel requires a numbered 1.x beta version')
    files = build_beta.entries()

    def replace(path, old, new):
        raw, mode = files[path]
        files[path] = (build_beta.changed(raw, old, new), mode)

    config = 'distrikt/config.yaml'
    replace(config, 'name: Local Territory Manager Beta\n', 'name: Local Territory Manager 1.x Beta\n')
    replace(config, 'slug: distrikt_beta\n', 'slug: distrikt_beta_1x\n')
    replace(config, '8788', '8789')
    build_beta.replace_translation_port(files, '8788', '8789')
    run = 'distrikt/run.sh'
    replace(run, '--port 8788', '--port 8789')
    replace(run, '/data/distrikt-beta', '/data/distrikt-beta-1x')
    # Cookies are scoped by host, not port; a separate name prevents beta logins
    # on the same Home Assistant host from overwriting one another.
    replace('distrikt/app/access.py', 'distrikt_beta_session', 'distrikt_beta_1x_session')
    replace('distrikt/app/profile_routes.py', "'ltm_profiles_beta'", "'ltm_profiles_beta_1x'")
    replace('repository.yaml', 'Local Territory Manager - Beta', 'Local Territory Manager - 1.x Beta')
    replace('repository.yaml', '#beta\n', '#beta-1x\n')
    guide = ('# Local Territory Manager 1.x Beta\n\n'
             'Separate 1.x beta channel. Uses port 8789, independent data and login. '
             'It can run beside stable and the 2.0 beta. Use fictional data for testing.\n')
    changelogs = '\n[English changelog](CHANGELOG.md) · [Dansk ændringslog](CHANGELOG.da.md)\n'
    files['distrikt/README.md'] = ((guide + changelogs).encode(), 0o644)
    files['distrikt/DOCS.md'] = ((guide + changelogs).encode(), 0o644)
    files['README.md'] = ((guide + changelogs.replace('](CHANGELOG', '](distrikt/CHANGELOG')).encode(), 0o644)
    files.pop('SHA256SUMS.txt', None)
    manifest = ''.join(hashlib.sha256(raw).hexdigest() + '  ' + name + '\n'
                       for name, (raw, _) in sorted(files.items()))
    files['SHA256SUMS.txt'] = (manifest.encode(), 0o644)
    return files


def build(output):
    files = entries()
    if output.exists() and any(output.iterdir()):
        raise ValueError('Choose an empty output directory')
    output.mkdir(parents=True, exist_ok=True)
    for name, (raw, mode) in files.items():
        path = output / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        path.chmod(mode)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    build(parser.parse_args().output)
