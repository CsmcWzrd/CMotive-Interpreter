#!/usr/bin/env python3
"""Fetch, verify and compile the optional private Apache qualification SDK.

The web handler never downloads dependencies. Run from a source distribution
after its ordinary private PCRE2 provider has been built. This initial server
build and process adapter are Linux/glibc; other hosts remain unqualified.
"""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import platform
import shlex
import shutil
import subprocess
import tarfile
import time
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / '3rd_party/apache'
PREFIX = BASE / 'install'
LOCK = ROOT / 'apache/dependencies.lock.json'


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--jobs', type=int, default=2)
    parser.add_argument('--offline', action='store_true')
    parser.add_argument('--skip-module', action='store_true')
    parser.add_argument('--from-component', choices=('expat', 'apr', 'apr-util', 'httpd', 'module'), default='expat',
                        help='Resume after a recorded build failure; earlier installed components are reused, not rebuilt')
    args = parser.parse_args()
    if platform.system() != 'Linux' or platform.libc_ver()[0] != 'glibc':
        raise SystemExit('This Apache module SDK currently requires Linux/glibc.')
    if not 1 <= args.jobs <= 16:
        raise SystemExit('--jobs must be between 1 and 16')
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    logs = ROOT / 'evidence/phase2/apache' / ('build-' + stamp)
    logs.mkdir(parents=True)
    report = {'format': 1, 'status': 'RUNNING', 'started_utc': stamp,
              'root': str(ROOT), 'prefix': str(PREFIX), 'commands': [],
              'source_lock_sha256': digest(LOCK), 'dependencies': [],
              'from_component': args.from_component,
              'system': platform.platform(), 'production_ready': False}
    receipt = logs / 'receipt.json'

    def save():
        receipt.write_text(json.dumps(report, indent=2) + '\n')

    def run(label, command, cwd, env=None, timeout=600):
        record = {'label': label, 'argv': list(map(str, command)), 'cwd': str(cwd),
                  'timeout_seconds': timeout}
        report['commands'].append(record)
        output = logs / (label + '.log')
        record['log'] = output.relative_to(ROOT).as_posix()
        save()
        started = time.monotonic()
        print(label, flush=True)
        with output.open('wb') as stream:
            try:
                completed = subprocess.run(command, cwd=cwd, env=env, stdout=stream,
                                           stderr=subprocess.STDOUT, timeout=timeout)
                record['exit_code'] = completed.returncode
            except subprocess.TimeoutExpired:
                record['timeout'] = True
                raise
            finally:
                record['seconds'] = time.monotonic() - started
        record['log_sha256'] = digest(output)
        save()
        if completed.returncode:
            raise RuntimeError(f'{label} failed; see {output}')
        return output

    try:
        for directory in ('downloads', 'sources', 'build', 'licenses'):
            (BASE / directory).mkdir(parents=True, exist_ok=True)
        PREFIX.mkdir(exist_ok=True)
        config = json.loads(LOCK.read_text())
        sources = {}
        for item in config['dependencies']:
            archive = BASE / 'downloads' / item['archive']
            if not archive.is_file():
                if args.offline:
                    raise RuntimeError('Missing pinned archive in offline mode: ' + str(archive))
                temporary = archive.with_suffix(archive.suffix + '.part')
                try:
                    with urllib.request.urlopen(item['url'], timeout=60) as response:
                        with temporary.open('wb') as out:
                            total = 0
                            while True:
                                block = response.read(1024 * 1024)
                                if not block:
                                    break
                                total += len(block)
                                if total > 32 * 1024 * 1024:
                                    raise RuntimeError('Source archive exceeds acquisition limit')
                                out.write(block)
                    if digest(temporary) != item['sha256']:
                        raise RuntimeError('Pinned archive hash mismatch: ' + item['archive'])
                    temporary.replace(archive)
                finally:
                    temporary.unlink(missing_ok=True)
            if digest(archive) != item['sha256']:
                raise RuntimeError('Pinned archive hash mismatch: ' + item['archive'])
            source = BASE / 'sources' / item['source_directory']
            if not source.exists():
                with tarfile.open(archive) as tar:
                    tar.extractall(BASE / 'sources', filter='data')
            if not (source / 'configure').is_file():
                raise RuntimeError('Expected release configure script missing: ' + str(source))
            sources[item['name']] = source
            for name in ('LICENSE', 'NOTICE', 'COPYING'):
                if (source / name).is_file():
                    shutil.copy2(source / name, BASE / 'licenses' / (item['name'] + '-' + name))
            report['dependencies'].append({**item, 'bytes': archive.stat().st_size,
                                           'verified_sha256': digest(archive)})
        private = ROOT / '3rd_party/install'
        pc = private / 'lib/pkgconfig/libpcre2-8.pc'
        if not pc.is_file() or not (private / 'include/pcre2.h').is_file():
            raise RuntimeError('Build the pinned private PCRE2 provider first')
        env = dict(os.environ)
        env['PKG_CONFIG_PATH'] = os.pathsep.join([str(private/'lib/pkgconfig'),
                                                str(PREFIX/'lib/pkgconfig')])
        env['LD_LIBRARY_PATH'] = os.pathsep.join([str(PREFIX/'lib'), str(private/'lib')])
        env['CFLAGS'] = '-O2 -g -fstack-protector-strong'
        env['LDFLAGS'] = '-Wl,-z,relro,-z,now -Wl,-rpath,' + str(PREFIX/'lib') + ' -Wl,-rpath,' + str(private/'lib')
        pcre_version = subprocess.check_output(['pkg-config', '--modversion', 'libpcre2-8'], env=env, text=True).strip()
        if pcre_version != config['pcre2']['version']:
            raise RuntimeError('Private PCRE2 version does not match the lock')
        wrapper = BASE / 'build/pcre2-config'
        wrapper.write_text('#!/bin/sh\nset -eu\nexport PKG_CONFIG_PATH=' +
                           shlex.quote(str(private/'lib/pkgconfig')) + '\n' +
                           'case "$1" in\n --version) exec pkg-config --modversion libpcre2-8;;\n' +
                           ' --cflags) exec pkg-config --cflags libpcre2-8;;\n' +
                           ' --libs8|--libs) exec pkg-config --libs libpcre2-8;;\n' +
                           ' --prefix) exec pkg-config --variable=prefix libpcre2-8;;\n' +
                           ' *) exit 2;;\nesac\n')
        wrapper.chmod(0o755)
        options = {
            'expat': ['--enable-shared', '--disable-static', '--without-xmlwf',
                      '--without-examples', '--without-tests', '--without-docbook'],
            'apr': ['--enable-shared', '--disable-static'],
            'apr-util': ['--with-apr=' + str(PREFIX/'bin/apr-1-config'),
                         '--with-expat=' + str(PREFIX), '--without-crypto',
                         '--without-ldap', '--without-pgsql', '--without-mysql',
                         '--without-sqlite3', '--without-sqlite2', '--without-odbc',
                         '--without-berkeley-db', '--with-dbm=sdbm',
                         '--enable-shared', '--disable-static'],
            'httpd': ['--with-apr=' + str(PREFIX/'bin/apr-1-config'),
                      '--with-apr-util=' + str(PREFIX/'bin/apu-1-config'),
                      '--with-pcre=' + str(wrapper), '--with-mpm=event',
                      '--enable-mpms-shared=event worker', '--enable-so',
                      '--enable-modules=none', '--enable-authz-core=shared',
                      '--enable-unixd=shared', '--enable-mime=shared',
                      '--enable-dir=shared', '--disable-ssl', '--disable-http2',
                      '--disable-cgi', '--disable-cgid']
        }
        components = ('expat', 'apr', 'apr-util', 'httpd', 'module')
        first = components.index(args.from_component)
        if first:
            report['reused_installed_files'] = {
                p.relative_to(PREFIX).as_posix(): digest(p)
                for p in PREFIX.rglob('*') if p.is_file()
            }
        for name in components[first:4]:
            directory = BASE / 'build' / name
            directory.mkdir(exist_ok=True)
            run(name+'-configure', [str(sources[name]/'configure'),
                                    '--prefix=' + str(PREFIX), *options[name]], directory, env, 180)
            run(name+'-make', ['make', '-j'+str(args.jobs)], directory, env, 600)
            run(name+'-install', ['make', 'install'], directory, env, 180)
        if not args.skip_module:
            run('module-build', ['make', '-B', '-C', str(ROOT/'apache'),
                                'APXS='+str(PREFIX/'bin/apxs')], ROOT, env, 120)
            shutil.copy2(ROOT/'apache/mod_cmotive.so', PREFIX/'modules/mod_cmotive.so')
        # The server distribution carries the exact private PCRE2 DSO that it
        # links. APR, APR-util and Expat were built above from pinned sources.
        for library in (private/'lib').glob('libpcre2-8.so*'):
            if library.is_file():
                shutil.copy2(library, PREFIX/'lib'/library.name)
        # Release archives contain regular files. Keep every SONAME alias
        # while refusing links whose bytes would come from outside this SDK.
        report['materialized_aliases'] = {}
        resolved_prefix = PREFIX.resolve()
        for alias in list(PREFIX.rglob('*')):
            if not alias.is_symlink():
                continue
            resolved = alias.resolve(strict=True)
            if not resolved.is_relative_to(resolved_prefix) or not resolved.is_file():
                raise RuntimeError('Apache SDK contains an external or non-file alias: ' + str(alias))
            report['materialized_aliases'][alias.relative_to(PREFIX).as_posix()] = resolved.relative_to(PREFIX).as_posix()
            temporary = alias.with_name(alias.name + '.materialized')
            try:
                shutil.copy2(resolved, temporary)
                temporary.replace(alias)
            finally:
                temporary.unlink(missing_ok=True)
        tools_lock = json.loads((ROOT/'3rd_party/lock.json').read_text())
        pinned = next(item for item in tools_lock['build_tools']
                      if item['filename'].startswith('patchelf-'))
        wheel = ROOT/'3rd_party/downloads'/pinned['filename']
        if digest(wheel) != pinned['sha256']:
            raise RuntimeError('Pinned patchelf wheel digest mismatch')
        with zipfile.ZipFile(wheel) as package:
            member = next(name for name in package.namelist()
                          if name.endswith('.data/scripts/patchelf'))
            patcher = BASE/'build/patchelf'
            patcher.write_bytes(package.read(member))
            patcher.chmod(0o755)
        report['patchelf_sha256'] = digest(patcher)
        relocated = set()
        for binary in PREFIX.rglob('*'):
            if not binary.is_file() or binary.resolve() in relocated:
                continue
            with binary.open('rb') as stream:
                if stream.read(4) != b'\x7fELF':
                    continue
            relocated.add(binary.resolve())
            relative = binary.relative_to(PREFIX)
            rpath = '$ORIGIN' if relative.parts[0] == 'lib' else '$ORIGIN/../lib'
            run('relocate-'+str(len(relocated)), [str(patcher), '--set-rpath', rpath, str(binary)], ROOT, env, 15)
        if not args.skip_module:
            shutil.copy2(PREFIX/'modules/mod_cmotive.so', ROOT/'apache/mod_cmotive.so')
        runtime_env = dict(os.environ)
        runtime_env.pop('LD_LIBRARY_PATH', None)
        runtime_env.pop('LD_PRELOAD', None)
        run('httpd-version', [str(PREFIX/'bin/httpd'), '-V'], ROOT, runtime_env, 15)
        run('httpd-dynamic-linkage', ['ldd', str(PREFIX/'bin/httpd')], ROOT, runtime_env, 15)
        report['runtime_relocation'] = 'ELF RUNPATH uses only ORIGIN-relative library paths; apxs remains a build-prefix-specific developer tool'
        installed = [p for p in PREFIX.rglob('*') if p.is_file()]
        report['installed_files'] = {p.relative_to(PREFIX).as_posix(): digest(p) for p in installed}
        report['status'] = 'PASS'
    except Exception as error:
        report['status'] = 'FAILED'
        report['error'] = str(error)
        raise
    finally:
        report['finished_utc'] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        save()
        print(str(receipt), flush=True)


if __name__ == '__main__':
    main()
