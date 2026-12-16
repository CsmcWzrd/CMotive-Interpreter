#!/usr/bin/env python3
"""Inventory unchanged supplied examples with --check; never execute a program.

Every CMOT/CMTV/HMOT/HMTV member below examples/ is checked, including headers
and package helpers. The only source adaptation is the mandatory interpreter
envelope. This inventory is diagnostic evidence, not a release pass receipt.
"""
import argparse
import collections
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import tempfile
import time
import zipfile

from evidence_helpers import run_command
from tools.release_gate import source_fingerprint

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / 'vendor/cmotive-frontend-0.3.0-source.zip'
PREFIX = 'cmotive-0.3.0-selfhost/'
EXTENSIONS = {'.CMOT', '.CMTV', '.HMOT', '.HMTV'}
BEGIN = b'#####CMotive\n'
END = b'#####CMotive-End\n'
ACCEPTED = 'ACCEPTED_CHECK_ONLY'
NATIVE = 'INTENTIONAL_NATIVE_BOUNDARY'
INCLUDE_POLICY = 'INTENTIONAL_INCLUDE_POLICY'
FIXTURE = 'SOURCE_INVALID_OR_MISSING_FIXTURE'
GAP = 'UNSUPPORTED_GRAMMAR_OR_API'
SEMANTIC = 'STRICTER_SEMANTIC_VALIDATION'
UNKNOWN = 'UNKNOWN_FAILURE'

# Only reviewed, source-specific diagnoses belong here. Generic syntax errors
# remain unknown until their original source is examined; no body is rewritten.
SELFHOST = PREFIX + 'src/frontend/selfhost/CMotiveFrontend.CMOT'
REVIEWED = {
    'examples/015_signed_integer_types.CMOT': (GAP, "invalid integer '640000LL'",
        'Original line 10 uses the LL integer suffix; native expression lowering preserves the C literal.',
        'implemented_native_lowering', [949]),
    'examples/016_unsigned_integer_types.CMOT': (GAP, "invalid integer '32U'",
        'Original lines 10 and 11 use U and ULL integer suffixes; native expression lowering preserves the C literals.',
        'implemented_native_lowering', [949]),
    'examples/017_floating_types.CMOT': (GAP, "invalid number '1.25F'",
        'Original line 8 uses the F floating suffix; native expression lowering preserves the C literal.',
        'implemented_native_lowering', [949]),
    'examples/024_volatile_type.CMOT': (GAP, 'unsupported type qualifier Volatile',
        'Volatile local qualifier at original line 8 is rejected. The selfhost stripped it rather than implementing volatile storage semantics.',
        'accepted_but_ignored_by_selfhost', [635, 1057, 1143]),
    'examples/025_dynamic_type.CMOT': (GAP, "unknown type 'Dynamic'",
        'Original line 8 uses Dynamic as an opaque nullable value type; the selfhost mapped it to void*.',
        'implemented_native_lowering', [681, 1184]),
    'examples/026_struct_keyword_type.CMOT': (GAP, "unknown type 'Dynamic'",
        'Despite its filename, original line 8 uses the same Dynamic = Null alias as example 025; it does not declare a Struct.',
        'implemented_native_lowering', [681, 1184]),
    'examples/030_extern_function_decorator.CMOT': (NATIVE, "unsupported declaration 'Extern'",
        'Extern is an explicit interpreter native boundary. This particular example decorates an ordinary function body; old selfhost discarded the decorator, so the example does not demonstrate foreign linkage.',
        'accepted_but_ignored_by_selfhost', [354, 542]),
    'examples/046_right_rotate.CMOT': (GAP, "invalid integer '8ULL'",
        'Rejected on the ULL literal at original line 8 before checking the rotate expression; this is not evidence of a missing rotate operator.',
        'implemented_native_lowering', [796, 949]),
    'examples/047_left_rotate.CMOT': (GAP, "invalid integer '8ULL'",
        'Rejected on the ULL literal at original line 8 before checking the rotate expression; this is not evidence of a missing rotate operator.',
        'implemented_native_lowering', [796, 949]),
    'examples/079_overridable_function_decorator.CMOT': (GAP, 'Overridable requires a class method',
        'Overridable decorates a free function at original line 3. The selfhost discarded that top-level decorator; virtual dispatch was not involved.',
        'accepted_but_ignored_by_selfhost', [542]),
    'examples/089_multiple_inheritance_metadata.CMOT': (GAP, "expected '{', found 'MultiBaseB'",
        'The second base at original line 23 is rejected. The selfhost retained only the first base and skipped the remaining inheritance text; this example does not establish multiple-inheritance semantics.',
        'accepted_but_ignored_by_selfhost', [426, 427, 428]),
    'examples/091_pure_virtual_method.CMOT': (SEMANTIC, "cannot construct abstract class 'InterfaceItem'",
        'Original line 20 constructs InterfaceItem despite its pure method at line 11. Current abstract-construction validation rejects it; the selfhost emitted construction without enforcing abstractness and the example never calls the pure method.',
        'old_validation_gap', [862, 1167, 1908]),
    'examples/092_nested_class.CMOT': (GAP, 'expected identifier',
        'Nested Class at original line 8 is rejected. The selfhost recursively parsed and emitted nested declarations into its flat class table; this example only constructs the outer class and does not prove nested lexical scoping.',
        'implemented_flat_nested_declaration', [430, 446, 1752]),
    'examples/094_new_delete_generic.CMOT': (GAP, 'expected identifier',
        'Untyped New() at original line 8 is rejected; the old expression lowering emitted CMotive_New(1).',
        'implemented_native_lowering', [838, 840]),
    'examples/096_bit_member.CMOT': (GAP, "expected ';', found '{'",
        'Bit-member brace declaration at original line 8 is rejected. The selfhost skipped the brace contents and kept the ordinary Uchar field; this example does not read any named bit member.',
        'accepted_but_ignored_by_selfhost', [475, 476, 479, 484]),
    'examples/097_out_of_class_method.CMOT': (GAP, 'unsupported character 0x24',
        'The $Class out-of-class method form at original line 12 is rejected. The selfhost parsed it and attached the function to the named class.',
        'implemented_native_lowering', [543]),
    'examples/103_template_function_scaffold.CMOT': (GAP, 'Template argument requires a type name',
        'Original lines 3 to 7 are a bare Template placeholder block without a function declaration. The selfhost skipped it; the example does not instantiate or call a function template.',
        'accepted_but_ignored_by_selfhost', [500, 518, 521]),
    'examples/104_blend_declaration.CMOT': (GAP, "unsupported declaration 'Blend'",
        'The Blend declaration at original line 3 is rejected. The selfhost skipped Blend bodies; this example never uses a Blend value.',
        'accepted_but_ignored_by_selfhost', [542]),
    'examples/107_try_catch_typed.CMOT': (GAP, "expected ':', found ')'",
        'Type-only Catch(Error) at original line 13 is rejected. The selfhost skipped the catch specification and emitted an untyped handler; Error is undeclared and this example never throws.',
        'accepted_but_ignored_by_selfhost', [1323, 1337]),
    'examples/112_include_hmot_header.CMOT': (INCLUDE_POLICY, "invalid interpreter include '../headers/ExamplePoint.HMOT'",
        'Parent-traversal include at original line 2 is prohibited by src/source.c safe_include. The supplied ExamplePoint header exists and its marked standalone check is accepted.',
        'intentional_interpreter_path_policy', []),
    'examples/113_include_hmtv_header.CMOT': (INCLUDE_POLICY, "invalid interpreter include '../headers/ExampleTiny.HMTV'",
        'Parent-traversal include at original line 2 is prohibited by src/source.c safe_include. The supplied ExampleTiny header exists and its marked standalone check is accepted.',
        'intentional_interpreter_path_policy', []),
    'examples/114_include_template_header.CMOT': (INCLUDE_POLICY, "invalid interpreter include '../headers/ExampleTemplate.HMOT'",
        'Parent-traversal include at original line 2 is prohibited by src/source.c safe_include. The supplied ExampleTemplate header exists and its marked standalone check is accepted.',
        'intentional_interpreter_path_policy', []),
    'examples/115_package_plugin_nested_name.CMOT': (FIXTURE, "Plugin 'Examples/Nested/Name' not found",
        'Plugin Examples::Nested::Name at original line 3 has no resolvable module file in the supplied example layout or interpreted standard-library roots. The declaration of the current package does not supply a plugin fixture.',
        'unresolved_supplied_fixture', []),
    'examples/packages/plugins/example_plugin.CMOT': (FIXTURE, "Plugin 'Examples/Core' not found",
        'Plugin Examples::Core at original line 2 has no resolvable matching module path. A differently located packages/core/core_package.CMOT exists and passes its standalone library check; no alias or source rewrite is fabricated.',
        'unresolved_supplied_fixture', []),
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def atomic_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent,
                                     prefix=path.name + '.', delete=False) as stream:
        temporary = Path(stream.name)
        json.dump(data, stream, indent=2)
        stream.write('\n')
        stream.flush()
        os.fsync(stream.fileno())
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def envelope(raw):
    # Preserve every original byte, including trailing blank lines and CRLF.
    # The additional LF is a delimiter only when the original has none.
    return BEGIN + raw + (b'' if raw.endswith(b'\n') else b'\n') + END


def source_code(raw):
    """Remove comments and quoted literals for source-shape hints only."""
    text = raw.decode('utf-8', errors='replace')
    pattern = r'//[^\r\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\''
    return re.sub(pattern, lambda match: '\n' * match.group().count('\n') + ' ', text)


def identity(compiler, include_root):
    headers = sorted(path for path in include_root.rglob('*')
                     if path.is_file() and path.suffix.upper() in EXTENSIONS)
    header_hashes = {path.relative_to(include_root).as_posix(): sha(path.read_bytes())
                     for path in headers}
    return {
        'compiler_sha256': sha(compiler.read_bytes()),
        'baseline_zip_sha256': sha(VENDOR.read_bytes()),
        'runner_sha256': sha(Path(__file__).read_bytes()),
        'source_fingerprint': source_fingerprint(),
        'interpreted_header_sha256': header_hashes,
    }


def classify(relative, code, outcome):
    diagnostic = outcome['stderr'] + '\n' + outcome['stdout']
    if outcome['timeout'] or outcome['exit'] < 0:
        return UNKNOWN, 'Compiler timeout or abnormal process termination; requires investigation.'
    if outcome['exit'] == 0:
        return ACCEPTED, 'Accepted by --check; no bytecode assembly or program execution was attempted.'
    review = REVIEWED.get(relative)
    if review and review[1] in diagnostic:
        return review[0], review[2]
    if re.search(r'\b(?:NativeInclude|Extern|Asm)\b', code) and re.search(
            r"(?:unsupported|native|unknown).*(?:NativeInclude|Extern|Asm)|(?:NativeInclude|Extern|Asm).*(?:unsupported|native)", diagnostic):
        return NATIVE, 'Rejected at an explicit native declaration boundary.'
    if re.search(r'cannot (?:find|resolve|open)|not found|No such file|unresolved Plugin', diagnostic, re.I):
        return FIXTURE, 'A required source/header/plugin fixture was not resolvable in the supplied layout and configured include roots.'
    if re.search(r'not implemented|unsupported (?:declaration|statement|type qualifier)|multiple inheritance|non-public inheritance', diagnostic):
        return GAP, 'Compiler explicitly rejects this source construct; see the first diagnostic.'
    return UNKNOWN, 'First rejection needs source-level review before assigning a cause.'


def check_one(compiler, include_root, directory, relative, raw, manifest, timeout):
    path = directory / relative
    code = source_code(raw)
    library = not bool(re.search(r'\bmain\b', code))
    include_paths = [include_root, path.parent, directory / 'examples/headers',
                     directory / 'examples', directory]
    args = [str(compiler), str(path), '--check']
    if library:
        args.append('--library')
    for include in dict.fromkeys(include_paths):
        args.extend(['-I', str(include)])
    began = time.monotonic()
    result = run_command(args, cwd=directory, stdin=subprocess.DEVNULL,
                         capture_output=True, text=True, timeout=timeout)
    def normalize(text):
        return text.replace(str(directory), '<marked-original>').replace(str(ROOT), '<project>')
    outcome = {'exit': result.returncode, 'timeout': result.timed_out,
               'stdout': normalize(result.stdout), 'stderr': normalize(result.stderr),
               'elapsed_seconds': round(time.monotonic() - began, 3)}
    status, reason = classify(relative, code, outcome)
    row = {
        'source': relative, 'archive_member': PREFIX + relative,
        'source_sha256': sha(raw), 'source_bytes': len(raw),
        'marked_source_sha256': sha(path.read_bytes()),
        'body_preserved_exactly': path.read_bytes()[len(BEGIN):len(BEGIN) + len(raw)] == raw,
        'extension': path.suffix.upper(),
        'mode': 'library' if library else 'executable',
        'mode_basis': 'Original body contains a main identifier outside strings/comments.' if not library else
                      'Original body contains no main identifier outside strings/comments.',
        'status': status, 'reason': reason,
        'command': [normalize(arg) for arg in args], 'check': outcome,
        'executed': False,
    }
    review = REVIEWED.get(relative)
    if status != ACCEPTED and review and review[1] in outcome['stderr'] + '\n' + outcome['stdout']:
        row['original_support_assessment'] = review[3]
        if review[4]:
            row['original_implementation_evidence'] = {'archive_member': SELFHOST, 'lines': review[4]}
        if status == INCLUDE_POLICY:
            row['interpreter_policy_evidence'] = {'source': 'src/source.c', 'function': 'safe_include', 'lines': [85, 91]}
    entry = manifest.get(relative.removeprefix('examples/'))
    if entry:
        row['original_manifest'] = entry
    return row


def markdown(report):
    counts = report['summary']['by_status']
    rejected = [row for row in report['cases'] if row['status'] != ACCEPTED]
    suffix_count = sum(row['source'].split('/')[-1][:3] in {'015', '016', '017', '046', '047'} for row in rejected)
    dynamic_count = sum(row['source'].split('/')[-1][:3] in {'025', '026'} for row in rejected)
    ignored_count = sum(row.get('original_support_assessment') == 'accepted_but_ignored_by_selfhost' for row in rejected)
    lines = ['# Original example acceptance inventory', '',
             '**This is a check-only inventory, not an execution or full-language-parity result.**', '',
             f"The run checked all **{report['summary']['total_sources']}** supplied example source/header bodies. "
             f"**{counts.get(ACCEPTED, 0)}** were accepted by `--check`; "
             f"**{report['summary']['rejected_sources']}** were rejected. No example was executed.", '',
             '## Method and scope', '',
             '- Input: unchanged `vendor/cmotive-frontend-0.3.0-source.zip`, members under `cmotive-0.3.0-selfhost/examples/`.',
             '- Includes all case-insensitive `.CMOT`, `.CMTV`, `.HMOT`, and `.HMTV` extensions, including package helper sources and headers.',
             '- Every original body byte is preserved. Temporary copies receive only the required first/last interpreter marker lines and, where needed, a separator newline.',
             '- Standard packages resolve through `stdlib/include`. Local examples and headers are materialized in their original relative layout; `examples/headers` is an additional include root.',
             '- Inputs without a `main` identifier outside comments/strings use `--library`. Source bodies, function names, imports, and API calls are not repaired.',
             '- `--check` performs frontend/declaration/symbol checks and generates PIR internally; it stops before Parrot bytecode assembly, archive creation, and program execution.',
             '- Rejections record the first diagnostic. A category describes the observed rejection, not every possible defect and not proof of what the old native compiler correctly implemented.',
             '- `UNSUPPORTED_GRAMMAR_OR_API` remains a rejected source-support gap even when the old frontend only accepted and ignored the syntax. The per-case original-support assessment records that distinction.',
             '- Original manifest verification claims are retained only as historical metadata; they are not inherited as current passes.', '',
             '## Counts', '', '| Category | Sources |', '|---|---:|']
    for status in (ACCEPTED, NATIVE, INCLUDE_POLICY, FIXTURE, GAP, SEMANTIC, UNKNOWN):
        lines.append(f'| `{status}` | {counts.get(status, 0)} |')
    lines += ['', '| Extension | Sources |', '|---|---:|']
    lines += [f'| `{extension}` | {count} |' for extension, count in report['summary']['by_extension'].items()]
    lines += ['', '## Significant findings', '',
              f'- **{suffix_count} of 5** numeric-suffix examples remain rejected. They use `LL`, `U`, `ULL`, and `F`; a rejection at the suffix in a rotate example does not establish a missing rotate operator.',
              f'- **{dynamic_count} of 2** examples of the old nullable `Dynamic` alias remain rejected. Other original lowering paths reviewed are the `$Class` method form, untyped `New()`, and recursively parsed nested declarations. See their individual rows for the result of this run.',
              f'- **{ignored_count} rejected inputs** contain the exact syntax the selfhost accepted but ignored, as documented by per-case original implementation references. Those rejections remain visible source-support differences; they do not prove lost semantics.',
              '- The nested example only constructs its outer class, the bit-member example never accesses a named bit, the template scaffold declares no function, and the Catch(Error) example never throws. Their names and historical manifest claims should not be mistaken for stronger evidence.',
              '- The Extern example contains an ordinary function body; it is not proof of working foreign linkage even when a compiler accepts it.',
              f'- **{counts.get(INCLUDE_POLICY, 0)} inputs** are blocked by the parent-traversal include policy; their supplied header files are not missing. **{counts.get(FIXTURE, 0)} inputs** have unresolved plugin fixtures in the supplied layout.',
              f'- **{counts.get(SEMANTIC, 0)} input(s)** are rejected by stricter semantic validation. The reviewed pure-virtual example attempts to construct its own abstract class; this does not establish a missing pure-virtual feature.', '',
              'The per-input result and diagnostic are authoritative for this run. Acceptance still does not establish bytecode assembly or execution behavior.', '',
              '## Rejected inputs', '', '| Original source | Category | Diagnosis |', '|---|---|---|']
    for row in report['cases']:
        if row['status'] == ACCEPTED:
            continue
        reason = row['reason'].replace('|', '\\|').replace('\n', ' ')
        lines.append(f"| `{row['source']}` | `{row['status']}` | {reason} |")
    lines += ['', '## Accepted inputs', '',
              'Acceptance means only a successful current `--check` result. Runtime output, constructor/destructor behavior, and native compatibility are not established by this inventory.', '',
              '| Original source | Mode |', '|---|---|']
    lines += [f"| `{row['source']}` | {row['mode']} |" for row in report['cases'] if row['status'] == ACCEPTED]
    lines += ['', '## Reproduction and evidence', '', '```sh',
              'python3 tests/inventory_original_examples.py \\',
              f"  --compiler {report['compiler']} --jobs {report['jobs']} --timeout {report['timeout_seconds']}",
              '```', '', f"- Run status: `{report['status']}`.",
              f"- Input/binary identity stable during run: `{str(report['identity_unchanged']).lower()}`.",
              f"- Compiler SHA-256: `{report['identity_before']['compiler_sha256']}`.",
              f"- Original ZIP SHA-256: `{report['identity_before']['baseline_zip_sha256']}`.",
              f"- Elapsed time: {report['elapsed_seconds']} seconds.",
              '- Complete commands, source hashes, header identities, stdout/stderr, and per-input timings are recorded in `evidence/original-examples-inventory.json`.',
              '- `evidence/original-examples-inventory-first-check.json` preserves the unclassified first run (165 checks, 141 accepted, 24 rejected) before this source review.',
              '- `docs/ORIGINAL-LANGUAGE-BOUNDARIES.md` distinguishes real original implementation from accepted-but-ignored syntax and deliberate interpreter boundaries.', '']
    return '\n'.join(lines)


def run(options):
    compiler = options.compiler.resolve()
    include_root = options.include_root.resolve()
    started = time.monotonic()
    report = {
        'inventory_schema': 1, 'status': 'RUNNING',
        'scope': 'All original example source/header bodies; check-only; no execution',
        'started_at_utc': utc_now(), 'compiler': os.path.relpath(compiler, ROOT),
        'canonical_compiler': compiler == (ROOT / 'bin/CMotiveBCC').resolve(),
        'jobs': options.jobs, 'timeout_seconds': options.timeout,
        'source_changes': ['mandatory interpreter marker envelope; separator newline only when needed'],
        'executed_examples': 0, 'claims_runtime_parity': False,
        'identity_unchanged': False, 'cases': [], 'errors': [],
    }
    atomic_json(options.report, report)
    try:
        report['identity_before'] = identity(compiler, include_root)
        with zipfile.ZipFile(VENDOR) as archive, tempfile.TemporaryDirectory(prefix='cmotive-examples-inventory-') as tmp:
            directory = Path(tmp)
            sources = {}
            for member in sorted(archive.namelist()):
                if not member.startswith(PREFIX + 'examples/') or member.endswith('/'):
                    continue
                relative = PurePosixPath(member[len(PREFIX):])
                if relative.is_absolute() or '..' in relative.parts or '\\' in member:
                    raise ValueError('unsafe original example archive member')
                raw = archive.read(member)
                path = directory.joinpath(*relative.parts)
                path.parent.mkdir(parents=True, exist_ok=True)
                if relative.suffix.upper() in EXTENSIONS:
                    sources[str(relative)] = raw
                    path.write_bytes(envelope(raw))
                else:
                    path.write_bytes(raw)
            manifest = {entry['file']: entry for entry in
                        (json.loads(line) for line in archive.read(PREFIX + 'examples/manifests/examples.jsonl').decode().splitlines() if line.strip())}
            report['expected_sources'] = len(sources)
            report['original_manifest_entries'] = len(manifest)
            with ThreadPoolExecutor(max_workers=options.jobs) as executor:
                futures = [executor.submit(check_one, compiler, include_root, directory,
                                           relative, raw, manifest, options.timeout)
                           for relative, raw in sorted(sources.items())]
                for future in as_completed(futures):
                    row = future.result()
                    report['cases'].append(row)
                    if row['status'] != ACCEPTED:
                        print(f"{row['source']}: {row['status']}: {row['check']['stderr'].strip()}", flush=True)
                    if len(report['cases']) % 20 == 0:
                        print(f"Checked {len(report['cases'])}/{len(sources)}", flush=True)
                        atomic_json(options.report, report)
            report['cases'].sort(key=lambda row: row['source'])
        counts = collections.Counter(row['status'] for row in report['cases'])
        report['summary'] = {
            'total_sources': len(report['cases']),
            'accepted_check_only': counts[ACCEPTED],
            'rejected_sources': len(report['cases']) - counts[ACCEPTED],
            'by_status': dict(sorted(counts.items())),
            'by_extension': dict(sorted(collections.Counter(row['extension'] for row in report['cases']).items())),
            'by_mode': dict(sorted(collections.Counter(row['mode'] for row in report['cases']).items())),
            'all_original_bodies_preserved': all(row['body_preserved_exactly'] for row in report['cases']),
            'rejected_by_original_support_assessment': dict(sorted(collections.Counter(
                row.get('original_support_assessment', 'unreviewed') for row in report['cases']
                if row['status'] != ACCEPTED).items())),
        }
        after = identity(compiler, include_root)
        report['identity_unchanged'] = after == report['identity_before']
        if not report['identity_unchanged']:
            report['identity_after'] = after
            report['errors'].append('Compiler, original ZIP, runner, implementation or interpreted headers changed during inventory.')
        if len(report['cases']) != report['expected_sources']:
            report['errors'].append('Inventory did not cover every original example source/header.')
        if not report['summary']['all_original_bodies_preserved']:
            report['errors'].append('An original source body was not preserved byte for byte.')
        report['status'] = 'COMPLETE' if not report['errors'] else 'INVALID_INVENTORY'
    except BaseException as error:
        report['status'] = 'INTERRUPTED_OR_FAILED'
        report['errors'].append(f'{type(error).__name__}: {error}')
        raise
    finally:
        report['elapsed_seconds'] = round(time.monotonic() - started, 3)
        report['finished_at_utc'] = utc_now()
        atomic_json(options.report, report)
    options.doc.parent.mkdir(parents=True, exist_ok=True)
    options.doc.write_text(markdown(report), encoding='utf-8')
    print(json.dumps(report['summary'], indent=2))
    return 0 if report['status'] == 'COMPLETE' else 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=ROOT / 'bin/CMotiveBCC')
    parser.add_argument('--include-root', type=Path, default=ROOT / 'stdlib/include')
    parser.add_argument('--report', type=Path, default=ROOT / 'evidence/original-examples-inventory.json')
    parser.add_argument('--doc', type=Path, default=ROOT / 'docs/ORIGINAL-EXAMPLE-INVENTORY.md')
    parser.add_argument('--jobs', type=int, default=4)
    parser.add_argument('--timeout', type=int, default=30)
    options = parser.parse_args()
    if options.jobs < 1 or options.jobs > 16 or options.timeout < 1:
        parser.error('--jobs must be 1..16 and --timeout must be positive')
    raise SystemExit(run(options))
