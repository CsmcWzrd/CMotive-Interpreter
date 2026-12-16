# Iteration 08: HTTP/2 fixture closure diagnosis and correction

## Finding

The loopback HTTP/2 test peer returned immediately after submitting its response
with END_STREAM. Returning entered the enclosing TLS socket's context cleanup,
before the peer continued receiving client settings acknowledgements or normal
connection shutdown. This fixture lifecycle created an intermittent transport
failure; it was not a failure to negotiate HTTP/2.

The original aggregate failure is preserved in `original-transfer-failure.log`
and `original-observed-failure.json`. Its assertion returned before reporting
whether Get or the protocol check failed. The independent recovery diagnostic
kept the exact compiler, VM, runtime libraries, client adapter and original
fixture, and added client/error and server-event observations.

The unchanged peer failed on diagnostic execution 2:

| Observation | Recorded value |
| --- | --- |
| Client Get result | -56 |
| Client ErrorCode | 56 |
| Client ErrorText | Failure when receiving data from the peer |
| Client negotiated HTTP / status / retained body | 0 / 0 / 0 |
| Server ALPN / TLS | h2 / TLSv1.3 |
| Server request | GET, https, loopback authority, path /h2, stream 1 |
| Request completion | StreamEnded observed |
| Response submitted | HTTP status 200, content length 7, exact h2-body bytes with END_STREAM |
| Settings acknowledgement before handler return | Not observed |
| Fixture exception | None |

The client therefore failed during transport completion. Server-side ALPN and
request events already established HTTP/2. The exact TCP reset versus TLS EOF
mechanism was not separately captured; the trace does not claim packet-level
proof of a particular shutdown alert.

## Bounded causal comparison

Two unchanged-handler executions produced one success and one failure. The
diagnostic stopped the original-handler sequence after that failure. A recovery
copy then continued the existing HTTP/2 receive/acknowledgement loop after the
response, under an eight-second deadline and a 64-KiB input/control limit.

All six drain-copy executions succeeded using the **same compiled diagnostic
EXZ and the same frozen binaries**. Each returned Get 0, ErrorCode 0, status 200,
HTTP version 2 and the exact seven-byte body. Each server trace subsequently
observed SettingsAcknowledged and a NO_ERROR ConnectionTerminated event. The
recorded input hashes remained unchanged throughout the comparison.

This identifies premature fixture closure as the causal issue for the reproduced
failure. The comparison is diagnostic evidence, not a retry rule for accepting
a failed qualification. No external endpoint was contacted, no arbitrary sleep
was added, and the original failed result remains retained.

## Applied fixture-only correction

Only `tests/network_fixtures.py` and `tests/test_network_transfer.py` changed.
The final fixture continues receiving/acknowledging control frames after its
response, rejects pre-response EOF, invalid stream completion, nonzero GOAWAY,
protocol errors and exhausted bounds, and stops HTTP/2 processing after GOAWAY
puts the h2 state machine into CLOSED.

Independent protocol review added a stricter TLS finish to the final patch:
ragged EOF suppression is disabled, and normal EOF/GOAWAY is followed by bounded
TLS unwrap before closing. The final test requires a clean close_notify finish.
The earlier diagnostic drain copy did not itself establish close_notify; the
post-fix complete suite validates that additional final behavior.

The client assertion keeps result 0, error 0, HTTP/2, status 200 and exact body
requirements. On failure only, it prints the result, error code/text, status,
negotiated version and body size. Version/status failures have distinct exit
codes. The server assertions require ALPN h2, the exact request, matching
RequestReceived/StreamEnded events, the settings acknowledgement and clean TLS
completion. There is no retry, sleep or tolerated TLS-failure escape.

## Executed post-fix result

The complete transfer suite ran **once** after the reviewed correction:
**48 methods passed, zero skips**, in 21.618 seconds of unittest time.
The captured command took 22.761834 seconds including process/receipt overhead.
`transfer-suite.log` is the exact raw output, and
`transfer-suite-result.json` records its command, real exit, hash and identities.

Source and runtime identities stayed unchanged. The implementation fingerprint
is `98a6647dfeb06336483407203172a99eee3038c787c0e49b55a15f1f4921f29a`.
The corrected test fingerprint is
`eae378863f73398234392d1aea0550bb9091af1e3e45b48a02c3fbb661e54571`.
This focused result does not replace the subsequent full aggregate/native
qualification at the new test fingerprint.

## Retained materials

| Path | Contents |
| --- | --- |
| `diagnostic/report.json` | Frozen inputs, exact commands, client details, bounded execution totals and unchanged-input result. |
| `diagnostic/client.CMOT`, `diagnostic/client.exz` | The marked diagnostic source and exact compiled executable used for both variants. |
| `diagnostic/diagnose.py` | Historical comparison harness, copied unchanged from recovery; its hash is recorded in the diagnostic report. |
| `diagnostic/baseline/` | Exact fixture and transfer-test source snapshots from the failing run. |
| `diagnostic/*.server-events.json` | Timestamped ALPN, TLS, HTTP/2 events and transmitted/received bytes for each execution. |
| `diagnostic/*.stdout.log`, `diagnostic/*.stderr.log` | Exact compiler and client outputs. |
| `minimal-fixture-fix.patch`, `changed-file-identities.json` | The bounded two-file correction and its before/after hashes. |
| `fixed/` | Exact corrected fixture/test snapshots corresponding to the full passing transfer run. |
| `transfer-suite.log`, `transfer-suite-result.json` | One full post-fix execution and its retained result. |
| `run_transfer_suite.py` | Focused complete-transfer-suite retention command, separate from aggregate qualification. |
| `SHA256SUMS.json` | Hash inventory of this packet, excluding that inventory file itself. |

The historical comparison harness imports the live fixture path it recorded
at execution time. Its baseline snapshots and events are the evidence of the
old behavior; rerunning it against a subsequently corrected live fixture is
not a replay of the original baseline. Generated local certificates and private
keys were temporary test material and are not included in this packet.
