# Unicode qualification failure: staged correction

Both reported failures have concrete causes. This directory preserves the
original source/logs, proposes two narrowly scoped source changes outside the
canonical project, and retains focused validation. No canonical file was changed
by this diagnostic task. This evidence does not replace full qualification.

## Native group observation

`tests/test_unicode.c` already calls `run_group("utf8_validation", ...)` in its
normal mode. Both retained native component stdout logs contain
`Unicode group utf8_validation: 37 checks passed`, all 11 expected groups and a
total of 12,427 checks. The Python parser used `[a-z_]+`, which excludes `8` and
therefore silently omitted that line from its parsed rows.

The candidate changes only the group-name expression to `[a-z0-9_]+`. The
11-element `NORMAL_GROUPS` tuple, exact group-order assertion, positive check
counts, summed total, data-version line and exact output-line count remain
unchanged. `tests/test_unicode.c` is unchanged. `parser-controls.json` records
the replay of both retained stdout logs: the old parser finds 10 groups; the
candidate finds all 11 and their original 12,427 checks. Missing, misspelled,
zero-count and duplicate UTF-8 group mutations are rejected.

## Null locale behavior

The native adapter's `cmu_locale_argument` maps a null locale to `CMU_LOCALE`
(-11005). `cmu_result` also updates the host error to `EINVAL`. The public Unicode
documentation promises this returned error and unchanged destination bytes;
an unavailable provider must still report a host error.

The compiler emits `offset(pointer, 0)` before forwarding ordinary managed
string/buffer arguments to the host bridge. A null locale therefore fails in
that preflight before it can reach the Unicode adapter. The current bridge also
requires a bounded managed array for a string. The cast of the input buffer is
not the cause of this specific failure.

A wrapper that directly returned -11005 would lose the host LastError update
and would skip provider availability and input-validation precedence. Instead,
each of `LowerSize`, `Lower`, `UpperSize` and `Upper` normalizes only a null
locale to the bounded string `_`, then invokes its unchanged intrinsic. `_` is
unconditionally rejected by the adapter's existing language-tag character
policy before ICU casing. The native error path remains responsible for the
result and LastError. Empty string remains explicit root, and the caller's null
pointer variable is unchanged. No compiler, host bridge, provider, intrinsic
descriptor or C test is modified by this Unicode candidate.

## Focused execution

After root confirmed that the canonical aggregate and native qualification runs
were stopped, `run_focused.py` built a separate staged `Sys.exz` and executed:

- The original `test_mode_flags_and_null_locale_reject`, without changing its
  body or assertions.
- The additive `test_null_locale_preserves_host_error_in_header_and_library`.
  This exercises all four locale operations with literal and typed nulls,
  empty and nonempty counted input, unchanged destination bytes, LastError
  equality with an independently rejected locale, success clearing LastError,
  input-error precedence and unchanged caller pointer state. It runs once with
  headers and once against the freshly built staged interpreted library.

Both tests passed. All 11 recorded child commands exited zero. The total focused
run took 6.484252076 seconds; the two tests took 4.418 seconds. Original 90-second
compiler and 60-second VM deadlines were preserved. Only fixture cleanup was
replaced by explicit retention. Inputs, generated sources, compiled archives,
raw command stdout/stderr, exact argv/environment/deadlines and hashes remain
available. Canonical input identities were checked before and after execution.

Native component suites were not reexecuted; their retained stdout was parsed
for the specific observation defect. The full current-product suite must run
again after coordinated integration, standard-library rebuild and source freeze.

## Candidate and evidence identities

| File | SHA-256 |
| --- | --- |
| `unicode-candidate.patch` | `4c2ba4d14fed3b0db10439c27a838412001bcc486c681376b32c52b485c8ae25` |
| `candidate/stdlib/include/Sys/Unicode.HMOT` | `20f63a1da5cf3abd8c678603e3c2f805b70b46b54db212c6f7542d3a2dbe286a` |
| `candidate/tests/test_unicode.py` | `7893e1c7c11f8fd60b1ad2bad155e7ec44b21be22e7661025785152a70d2502c` |
| `run_focused.py` | `e888c539b5260b1cc4dae232afd79be7b8ee46cd38aa358eb54f54081ba3a2a4` |
| `focused-result.json` | `fe284bee1c05f02b63a347118ba9a76d10fec8772fb476ddd33ef976db9abb3c` |
| `parser-controls.json` | `74b985576ae7f80ff817d483329aa6e4e9bc36a1158d4a0ca8f6483ff9023687` |
| `candidate/stdlib/Sys.exz` | `7c3c31b0876ba10d32bf48034c7e8b0e7ae991dcfb4873ce63a2914b1530b23f` |

The additive regression brings the Python Unicode class from 21 to 22 test
methods. It does not add or remove a required suite or native command, and it
does not change the normal native group's names or 12,427-check count.
