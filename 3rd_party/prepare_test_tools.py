#!/usr/bin/env python3
"""Install exact, independent Python loopback peers; never a runtime dependency.

The locked wheel profile is Linux x86-64 / CPython 3.12. Downloads are explicit;
the default consumes verified cached wheels without network access.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import urllib.parse

BASE = Path(__file__).resolve().parent


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fetch', action='store_true', help='allow the exact locked HTTPS downloads')
    parser.add_argument('--fetch-only', action='store_true', help='cache and verify wheels without installing')
    args = parser.parse_args()
    if platform.system() != 'Linux' or platform.machine().lower() not in {'x86_64', 'amd64'} or sys.version_info[:2] != (3, 12):
        raise SystemExit('The retained test-peer wheel profile requires Linux x86-64 and CPython 3.12.')
    lock = json.loads((BASE/'test-tools-lock.json').read_text())
    cache = BASE/'test-downloads'; cache.mkdir(exist_ok=True)
    archives = []
    for entry in lock['packages']:
        url = urllib.parse.urlsplit(entry['url'])
        name = Path(url.path).name
        if url.scheme != 'https' or url.hostname != 'files.pythonhosted.org' or not name.endswith('.whl') or '\\' in name:
            raise SystemExit('Unexpected locked test-peer URL')
        target = cache/name
        if not target.is_file():
            if not (args.fetch or args.fetch_only):
                raise SystemExit('Missing cached test peer: '+name+'; use --fetch to retrieve the pinned wheel')
            temporary = target.with_suffix(target.suffix+'.partial')
            subprocess.run(['curl','--fail-with-body','--location','--proto','=https','--proto-redir','=https',
                            '--connect-timeout','15','--max-time','240','--output',str(temporary),entry['url']], check=True)
            if sha(temporary) != entry['sha256']:
                raise SystemExit('Downloaded test-peer digest differs: '+name)
            temporary.replace(target)
        if sha(target) != entry['sha256']:
            raise SystemExit('Cached test-peer digest differs: '+name)
        archives.append(target)
    if args.fetch_only:
        print(str(len(archives))+' exact test-peer wheels cached and verified')
        return 0
    destination = BASE/'test-tools'
    if destination.exists():
        raise SystemExit('test-tools already exists; keep the qualified directory or move it aside before reinstalling')
    stage = Path(tempfile.mkdtemp(prefix='test-tools-stage-', dir=BASE))
    try:
        subprocess.run([sys.executable,'-m','pip','install','--no-index','--no-deps','--no-compile',
                        '--disable-pip-version-check','--target',str(stage),*map(str,archives)], check=True)
        os.replace(stage,destination)
    finally:
        if stage.exists(): shutil.rmtree(stage)
    print('Installed exact independent loopback peers in '+str(destination))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
