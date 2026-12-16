# Native task feasibility audit and proposed validation

**Status: source audit and proposed proof harness only.** This document does not
implement simultaneous CMotive callbacks, execute a new native-thread experiment,
or provide a qualification receipt. It was prepared while the 0.7 canonical
qualification was running; no product, test, tool or build input was changed for
this audit. The production decision remains the generated
[readiness report](../PRODUCTION-READINESS.json). Work packet F1 in
[PRODUCTION-FOLLOWUP.md](PRODUCTION-FOLLOWUP.md) remains open.

## Decision for the next packet

The pinned Parrot runtime contains a relevant mechanism: native worker threads
with separate interpreter state, local copies of callable Subs, foreign-object
Proxy PMCs, and writer Tasks routed to an object's owner. That is a credible
starting point for a bounded investigation. It does **not** provide a proved,
drop-in shared mutable heap for the current CMotive callbacks. In particular,
Proxy writes are rejected, foreign references are not marked by the receiving
collector, suspended continuations can enter an inappropriate Sub-cloning path,
and the inspected worker loop has no orderly stop/join path.
[thread.c](../vendor/parrot-master/src/thread.c),
[Proxy PMC](../vendor/parrot-master/src/pmc/proxy.pmc),
[Task PMC](../vendor/parrot-master/src/pmc/task.pmc),
[interpreter teardown](../vendor/parrot-master/src/interp/api.c).

**Proceed with a separate F1 proof packet, beginning with worker lifetime and
owner-routed references. Keep CMotive's cooperative implementation unchanged
until that packet proves the required ownership and shutdown protocol.** Merely
replacing `schedule_local` with `schedule` would change more than scheduling: the
existing callback writes its state, task-local structures and ordinary objects
directly, and the host gateway is bound to the owning thread/interpreter.
[compiler task helpers](../src/compiler.c),
[host bridge](../src/host_bridge.c),
[managed locks](../stdlib/include/Sys/Locks.HMOT).

The supplied mechanism can represent a foreign reference without copying the
referent's value. Whether it can safely preserve **all** required CMotive aliases,
mutations, lifetimes and error behavior across simultaneous callbacks remains
unproved. Owner routing plus explicit root leases is a proposed design, not an
already supported CMotive execution profile. Copied inputs in isolated
interpreters or native workers performing only blocking OS work would be useful
separate features; neither closes F1's shared-reference callback requirement.

## Evidence and scope

The starting requirements and retained failure were read before the runtime
source: [F1](PRODUCTION-FOLLOWUP.md#f1--simultaneous-native-tasks-without-unsafe-vm-reentry),
[native runtime qualification](NATIVE-RUNTIME-QUALIFICATION.md), and
[parrot-task-proof.json](../evidence/parrot-task-proof.json). That historical
receipt records a sanitizer failure in `Parrot_thread_create_local_sub`, through
`Parrot_thread_create_local_task`, `Parrot_thread_schedule_task`,
`Parrot_cx_schedule_task`, and `Parrot_Task_invoke`. It is evidence of that failed
execution, not a new run or a verdict on every possible native task path.

The source identifies itself as
[Parrot 8.2.0](../vendor/parrot-master/VERSION). The checked
[runtime patch manifest](../vendor/parrot-runtime-patches.json) contains eight
patches and pins the base archive SHA-256
`ed78ba952fcb80611c46eb83974ac4a37c7be415818344dd6dac2a43761aaa8f`.
The existing patches include scheduler annotation/correctness changes and the
alarm synchronization fix; they are not an implementation of the protocol
proposed here. The default configured collector is GMS, selected in
[config/auto/gc.pm](../vendor/parrot-master/config/auto/gc.pm); any later harness
must record the collector and thread configuration it actually executes.

The following SHA-256 values were read from the audited files. They identify
the inspected source, not executed binaries or a future patched candidate.

| Source | SHA-256 |
| --- | --- |
| `vendor/parrot-runtime-patches.json` | `d0a72848b42985ab0598396585157af3272100b248661242b7eb842fa880ffe7` |
| `vendor/parrot-master/src/thread.c` | `f90c119f18d2feb37c0c66fefc306a66222e247dbbc764ce994ed02aaa067ecd` |
| `vendor/parrot-master/src/scheduler.c` | `186316be42ee88ede21afd4a8baad8fb3532a78b8bd309a6379eb6b44ff1f1d7` |
| `vendor/parrot-master/src/pmc/task.pmc` | `70933f47e08ff391ddd17860cbf13586b8720f2db000ac48d880cf8cb36470de` |
| `vendor/parrot-master/src/pmc/proxy.pmc` | `243267bf3dd45263041cce29d9255ce1a70318e98c1b0ccd203cfa8e2e5592b8` |
| `vendor/parrot-master/lib/Parrot/Pmc2c/PMC/Proxy.pm` | `c80344586bd5b3b22dfb2ca19e27995a0464c112bdebedc92d3dd3b0ea43ef89` |
| `vendor/parrot-master/src/pmc/parrotinterpreter.pmc` | `2f7341b282d66ac35b9e83fba69eb183974f7cefbb2eac906adcbc435664a6dc` |
| `vendor/parrot-master/src/interp/api.c` | `bcd5b7f1b6725248ee379ff8ce5ef09eec617cc195a58ae077e30282b1cdf102` |
| `vendor/parrot-master/src/gc/gc_gms.c` | `d0193606e17b306442761122f839709cf6d1d83a67657aaf66cff9b9c3a1c429` |

## What the supplied runtime actually offers

[PDD 25](../vendor/parrot-master/docs/pdds/pdd25_concurrency.pod) describes several
concurrency models, including historical and prospective ones. Its section on
the current hybrid model describes read-only proxies and prioritized writer
tasks. Treat those statements as design context; the following conclusions use
the implementation and do not assume every model described in the PDD exists.

| Mechanism | Observed implementation | Consequence for F1 |
| --- | --- | --- |
| Native dispatch | `Parrot_cx_schedule_task` selects or creates a worker when `PARROT_HAS_THREADS` is enabled. `Parrot_thread_create` clones interpreter state; `Parrot_thread_run` starts a joinable native thread. | There is a real native dispatch route to investigate. Build configuration and distinct native execution still require measurement. |
| Interpreter-local dispatch | `schedule_local` calls `Parrot_cx_schedule_immediate`; `pass` preempts back into that scheduler. | This is the currently used CMotive path. Interleaving here is not evidence of simultaneous workers. |
| Callable transfer | `Parrot_thread_create_local_task` calls `Parrot_thread_create_local_sub` for non-Proxy code; the latter accesses `Parrot_Sub_attributes` and proxies selected namespace/context references. | A fresh compatible Sub and a suspended Continuation must not be treated as interchangeable. |
| Shared inputs | Task `data` and `shared` entries are mapped through `Parrot_thread_maybe_create_proxy`; a reference returning to its owner may be unwrapped. | Reference representation exists, but ownership, aliases and transitive lifetime require explicit proof. |
| Shared writes | Generated Proxy write VTABLEs call `cant_do_write_method`. `ParrotInterpreter.schedule_proxied(task, proxy)` queues a task on the proxy's owner. | Existing direct writes cannot become parallel unchanged. A writer protocol or a different qualified shared representation is necessary. |
| Scheduler queue | Scheduler push/unshift/shift/count use `task_queue_lock`. Cross-interpreter scheduling also blocks destination GC marking during construction. | These locks cover particular operations; they do not establish safety for all foreign reads, task state, pool management or teardown. |

Source: [scheduler.c](../vendor/parrot-master/src/scheduler.c),
[thread.c](../vendor/parrot-master/src/thread.c),
[core opcodes](../vendor/parrot-master/src/ops/core.ops),
[experimental task opcodes](../vendor/parrot-master/src/ops/experimental.ops),
[Proxy generator](../vendor/parrot-master/lib/Parrot/Pmc2c/PMC/Proxy.pm),
[ParrotInterpreter PMC](../vendor/parrot-master/src/pmc/parrotinterpreter.pmc),
[Scheduler PMC](../vendor/parrot-master/src/pmc/scheduler.pmc).

The supplied [moretasks example](../vendor/parrot-master/examples/threads/moretasks.pir)
uses `schedule_proxied` to send `push_result` to the results object's owner. This
shows the intended writer pattern. It is an example with its own polling and
lifetime assumptions, not a substitute for a bounded CMotive embedding proof.
The supplied [thread stress test](../vendor/parrot-master/t/stress/threads.t)
retains a GC/interpreter ownership TODO under `THREAD_DEBUG`, and
[task.t](../vendor/parrot-master/t/pmc/task.t) skips reliable kill verification.
Those limitations must remain visible when selecting upstream tests.

## Ownership and correctness gaps

### 1. Shared references have owner-specific roots

`Proxy.mark` deliberately marks neither the target nor its interpreter.
`Task.mark` marks its own code, data, mailbox, waiters and shared array, but not
its foreign partner. `Parrot_thread_create_local_task` keeps the originating
Task in its scheduler's `foreign_tasks`; Scheduler marking visits that list.
The main and worker scheduling loops remove a foreign Task after observing its
completion flag. Thus the intended roots follow the origin Task and its shared
values, not the receiver's Proxy alone.
[Proxy](../vendor/parrot-master/src/pmc/proxy.pmc),
[Task](../vendor/parrot-master/src/pmc/task.pmc),
[Scheduler](../vendor/parrot-master/src/pmc/scheduler.pmc),
[task transfer](../vendor/parrot-master/src/thread.c),
[scheduler cleanup](../vendor/parrot-master/src/scheduler.c).

This is insufficient evidence for a reference that escapes its originating
Task: a nested worker may retain an alias after its parent finishes, a result
may reference a worker-created object, or an owner may replace/delete a nested
element while a receiver retains it. The macro in
[thread.h](../vendor/parrot-master/include/parrot/thread.h) may return an existing
Proxy when forwarding to a third interpreter. These are explicit questions
about the lifetime of both the wrapper and its referent. A receiver's local
root is not automatically an owner root, and retaining the top-level original
container does not necessarily retain a removed child.

The proposed protocol therefore requires an owner-side root lease for every
exported identity that can outlive a transfer. Only the owning interpreter may
register or unregister its managed root. The existing
[`Parrot_api_pmc_keep_alive`](../vendor/parrot-master/src/embed/pmc.c) provides a
root registry operation; it does not make that API callable from an arbitrary
foreign thread or make the referenced object concurrently mutable.

### 2. Read-only proxies do not establish synchronized mutable reads

The [Proxy generator](../vendor/parrot-master/lib/Parrot/Pmc2c/PMC/Proxy.pm)
forwards reads to the target. For PMC-valued results it blocks the receiving
collector while wrapping the result. Scalar and `STRING*` results take simpler
forwarding paths. Those generated paths do not acquire a general owner-object
read/write lock. For example, [String.get_string](../vendor/parrot-master/src/pmc/string.pmc)
returns its stored string reference. A simultaneous owner update or string
collection is therefore an ownership/synchronization obligation to establish,
not something the word “read-only” proves safe.

GMS has per-interpreter locks, write barriers and separate locked mark-block
counters, but these are collector mechanisms, not a demonstrated language-level
happens-before contract for every read. The proof must cover the precise
collector operations and object shapes in use, with full-runtime TSan and
ASan/UBSan. The initial candidate should route **mutable reads and writes** to
the owner, or use an independently proved synchronized access path. Merely
serializing writers while foreign readers inspect mutable Hash/array storage
does not complete that proof.
[GMS collector](../vendor/parrot-master/src/gc/gc_gms.c),
[root tracing](../vendor/parrot-master/src/gc/mark_sweep.c).

### 3. Proxy reference identity needs normalization

`Parrot_thread_create_proxy` creates a new wrapper for an ordinary non-Sub
target; the inspected path has no wrapper interning table. The default
`is_same` compares addresses, and the generated Proxy `is_same` forwards its
other operand unchanged. Consequently, two separately created proxies for the
same target are not proved to satisfy CMotive pointer equality. This is a
source-derived compatibility concern, not a newly executed failure.
[thread.c](../vendor/parrot-master/src/thread.c),
[default.is_same](../vendor/parrot-master/src/pmc/default.pmc),
[issame opcode](../vendor/parrot-master/src/ops/cmp.ops),
[Proxy generator](../vendor/parrot-master/lib/Parrot/Pmc2c/PMC/Proxy.pm).

CMotive's generated `_ptreq` uses `issame` both for values and the underlying
`__data` arrays. A future representation must use one canonical exported
identity, including owner and generation, plus the existing pointer offset.
The same element reached through two fields, a copied pointer, an array view
and a returned result must compare consistently. A released identity must not
be confused with a newly allocated object at the same native address.
[pointer helpers](../src/compiler.c).

### 4. Continuations need fixed interpreter ownership

`Parrot_cx_stop_task` replaces a Task's code with a Continuation. The `wait`
opcode stores the stopped caller as a waiter; Task completion can send waiters
through `Parrot_cx_schedule_task`. That route may transfer the task and reach
`Parrot_thread_create_local_sub`, which accesses Sub-specific fields without a
Continuation-specific transfer protocol. This source path is consistent with
the retained sanitizer trace. The exact failing case must remain a negative
baseline until a narrowly justified repair is proved.
[stop/schedule](../vendor/parrot-master/src/scheduler.c),
[wait](../vendor/parrot-master/src/ops/experimental.ops),
[completion](../vendor/parrot-master/src/pmc/task.pmc),
[cloning](../vendor/parrot-master/src/thread.c),
[historical failure](../evidence/parrot-task-proof.json).

Proposed rule: only fresh, validated callback Subs cross into a worker. Once
started, that task's continuation, exception handler chain and task-local
storage remain on that interpreter. Completion and owner requests wake the
original scheduler; they never migrate its waiting continuation. A local
poll/yield loop is an initial investigation technique, not a final fairness or
blocking-input guarantee. The scheduler also limits normal preemption to an
enabled outer runloop, so nested NCI/public-API calls cannot be assumed to
suspend and resume like ordinary PIR code.
[scheduler preemption](../vendor/parrot-master/src/scheduler.c).

### 5. The native worker pool needs an explicit shutdown protocol

`Parrot_thread_outer_runloop` waits for notifications inside an unconditional
loop. `Parrot_thread_run` creates a joinable OS thread. In the inspected paths,
`Parrot_interp_really_destroy` stops and joins the alarm thread through
`Parrot_alarm_destroy`, then proceeds with interpreter cleanup; it does not
signal, join or destroy these task workers. Its introductory comment claims to
wait for threads, but the executable body does not establish that protocol.
`Scheduler.destroy` is empty, and Task `kill` only sets a task flag.
[worker loop](../vendor/parrot-master/src/thread.c),
[interpreter destruction](../vendor/parrot-master/src/interp/api.c),
[alarm destruction](../vendor/parrot-master/src/alarm.c),
[Scheduler](../vendor/parrot-master/src/pmc/scheduler.pmc),
[Task](../vendor/parrot-master/src/pmc/task.pmc).

This is a release-blocking source finding for a reusable native-task embedding.
A process exit that happens to stop workers is not a clean interpreter
lifetime. The proposed order is: refuse new work; drain accepted tasks and
owner requests; finish task-local cleanup; acknowledge exported reference
release; wake and stop idle worker loops; join every native worker; destroy
worker-owned VM/host state; release shared code and owner roots; destroy the
master. The exact ordering of worker VM destruction versus shared vtables,
namespaces and code must be designed against
[`Parrot_interp_clone`](../vendor/parrot-master/src/interp/api.c), which shares
vtables/code and proxies several master structures. Calling the current master
destroy routine on each clone without that analysis is not a valid solution.

Terminal exit 70 needs a distinct coordinated termination state so ordinary
Join error delivery cannot swallow it. A blocked worker requires a specified
interruptible operation or an honest failure to shut down; asynchronous native
thread cancellation and freeing its VM are not a safe cleanup policy.
[CMotive task/error helpers](../src/compiler.c),
[lifetime regressions](../tests/test_class_value_arrays.py).

### 6. Pool management and completion synchronization need direct proof

The global `threads_array`, free-slot scan and insertion in
[thread.c](../vendor/parrot-master/src/thread.c) have no enclosing pool mutex in
the inspected functions. `Task.init` increments the scheduler's task ID, and
foreign task construction, partner completion, waiters, mailbox delivery and
scheduler wake flags use different lock scopes. These are concrete audit
targets for nested task creation and simultaneous completion; this document
does not claim a new measured race in each path. Queue locking alone cannot be
used as their race-freedom receipt.
[Task](../vendor/parrot-master/src/pmc/task.pmc),
[scheduler](../vendor/parrot-master/src/scheduler.c),
[receive/wait](../vendor/parrot-master/src/ops/experimental.ops).

Use OS-native thread identities in the overlap proof. The inspected thread
creation initializes `thread_data->tid` to zero, and
[`ParrotInterpreter.get_integer`](../vendor/parrot-master/src/pmc/parrotinterpreter.pmc)
returns that field. Neither that value nor different task IDs establish
different native execution threads. Avoid casting `pthread_t` to a guessed
integer representation; a POSIX harness can compare retained IDs with
`pthread_equal`, then assign its own report labels.

### 7. The current CMotive gateway and locks have one-owner assumptions

The gateway obtains `CmHostBridge *active` from native thread-local storage.
Opening a bridge installs one interpreter, owner PMC, host service context and
allocation-root set. Opaque host handles and exact extended values are checked
against that owner. Cloning a Parrot interpreter does not by itself establish a
worker's bridge binding or transfer those managed resources. Registering roots
and calling the master bridge from the worker would violate the ownership rule.
[host bridge](../src/host_bridge.c),
[runtime setup/teardown](../src/parrot_bridge.c).

Likewise, [Locks.HMOT](../stdlib/include/Sys/Locks.HMOT) represents lock state as
managed objects and waits by yielding the owning scheduler. Those tests prove
the cooperative contract; the implementation is not a native mutual exclusion
protocol for simultaneous foreign access. A parallel implementation must define
lock ownership by logical task identity, preserve recursion/condition/RW-lock
rules, and avoid blocking the interpreter that must service an owner request.
Using an existing native mutex around the entire VM would serialize callbacks
and would not satisfy the overlap requirement.

## Proposed ownership contract

The first experiment should keep a fixed owner for each published object and
for the entire imported code/module lifetime. Exporting a reference does not
move its object or continuation. Publication and release are explicit
acknowledged operations. The following is a **proposed** contract to prove.

| Resource | Owner and permitted access | Completion/release rule |
| --- | --- | --- |
| Interpreter/runloop | One designated native thread after startup; other threads post through a reviewed queue. | Stop, join and prove no remaining callbacks before destruction. |
| Callback continuation and task locals | Executing worker; never transferred after start. | Ordinary errors and destructors complete there; send a completion record to the coordinator. |
| Shared class, array, field or managed pointer | Stable object owner; a receiver gets a canonical identity/offset with an owner root lease. | Owner releases a lease only after the receiver and all descendants acknowledge release. Removing a child from a container does not revoke a live child lease. |
| Mutable object access | Owner executes checked reads and writes, or a separately proved synchronization mechanism protects the full operation. | Acknowledge writes before the originating task observes completion; define read visibility and source order. |
| Shared identity | Owner ID, monotonic object generation, object ID and pointer offset; no equality based on Proxy addresses alone. | Reuse must not make a stale token identify a new object. |
| Return value or exception payload | Origin interpreter until exported and acknowledged; receiver never follows a raw foreign PMC. | Preserve aliasing for managed results; ordinary exception and terminal exit have distinct delivery states. |
| Host handle and exact `Ldouble` object | Existing owner bridge unless a new explicit transfer/remote-operation contract is implemented. | Reject unauthorized foreign use; release through the owner after outstanding operations finish. |
| Code, constants and namespaces | Master remains live while any worker can execute or resolve them. | Release only after all worker execution and VM cleanup that depends on them is complete. |
| Native observation/synchronization data | Test-owned C storage containing IDs/counters, not unrooted managed pointers. | Mutex/condition/atomic rules are independent of VM scheduling; all observers have returned before free. |

Start with owner-routed **one-object** operations. Multi-object expressions,
critical sections and nested method calls then require an explicit ordering
contract. A callback holding a logical lock must not wait for work that can only
run on an interpreter blocked on that same lock. Owner request processing must
continue during Join, idle waits and permitted blocking services. Establish
these properties before claiming that transparent managed operations preserve
the existing language contract.

## Proposed bounded proof harness

This harness is **not created or executed by this audit**. Implement it only
after the current qualification freeze ends, in an isolated candidate checkout
and runtime build directory. Use fresh PIR/PBC callbacks and the pinned
Parrot-supported Task/Proxy/`schedule_proxied` route first. Test-only C
observers may be invoked by the executing VM through NCI; they must not reenter
another interpreter or dereference foreign PMCs.

Record runtime source/patch digests, exact executable and dynamic library paths,
collector/thread configuration, compiler flags, detector controls, command,
exit status, timeout status and raw output for each case. The existing
[native artifact resolver](../tests/native_tools.py) and
[native evidence machinery](../tools/native_evidence.py) provide the project's
identity-binding conventions. A timeout, environment failure or detector startup
failure remains a separate outcome, never a successful assertion.

| Phase | Concrete scenario and oracle | Required outcome before advancing |
| --- | --- | --- |
| F1-P0: retained baseline | Preserve the historical wait/Continuation failure and establish exact ordinary/instrumented candidate identities. Re-execute the minimal case only in the later isolated packet with a watchdog. | The failure remains visible; no unrelated production artifact is rebuilt or overwritten. |
| F1-P1: native worker lifetime | Start two fresh finite Task Subs through the native scheduler. Observe entry/completion, idle workers, interpreter teardown, and repeated create/run/destroy cycles in one process. | Every accepted worker has a real stop/join/cleanup result. Process termination or a timeout cannot count as successful teardown. If the unmodified runtime cannot do this, retain the failing baseline and develop a narrowly scoped runtime lifetime patch before semantic integration. |
| F1-P2: simultaneous progress | Two callbacks rendezvous at test-owned native entry observers. Each records its native identity and remains entered until both arrive; a watchdog aborts the test if the second cannot arrive. Between rendezvous phases both callbacks execute local managed work without source-level Yield. | Distinct native identities, an observed overlap count of at least two, correct managed-work results, and return through the correct interpreter. Printed interleaving or elapsed-time speedup alone fails this oracle. |
| F1-P3: owner-routed shared state | Both callbacks refer to one owner array/object. Each submits bounded update Tasks using `schedule_proxied`; the owner checks an exact sequence/count and acknowledges each request. Include simultaneous reads only through the proposed synchronized route. | Exact final values and acknowledgement order; no direct foreign write; a direct-write control still rejects through Proxy. Copying two independent objects cannot satisfy the oracle. |
| F1-P4: identities and leases | Reach one element through duplicate pointers, nested fields and array views; return a reference; pass it to a child task; let the originating task finish; remove the original container edge. | Equal identities remain equal and updates are visible through every alias. Live leases retain removed children; expired/deleted references fail deterministically; no address-reuse confusion. |
| F1-P5: collection pressure | Repeatedly allocate and collect on owner and workers during reads, writes, owner requests and completion; include strings, nested Hash/ResizablePMCArray values, pointer metadata and cyclic graphs. | Full-runtime ASan/UBSan and ownership assertions remain clean; roots are released after acknowledgements; GC stays enabled. Forced retention forever is not a successful lifecycle result. |
| F1-P6: scheduling/lifecycle | Nested starts exceed the worker count; parent completes before child; repeated Join/Detach/self-join; ordinary callback errors; task-local construction/destruction; main drain; terminal exit 70. | Required existing source semantics, bounded progress, exactly-once completion/cleanup and no continuation migration. Port the existing positive and negative lifecycle oracles before enabling CMotive callbacks. |
| F1-P7: gateway and synchronization | Worker bridge setup, owner-only handles, exact extended values, formatted output, blocking services, logical lock ownership, condition waits and lock destruction with waiters. | Correct interpreter/bridge pairing, no foreign raw-PMC access, no owner starvation or lock/RPC cycle, correct service ownership and cleanup. |
| F1-P8: detector and repeated-use qualification | Execute ordinary, full-runtime ASan/UBSan, TSan and leak runs with clean and intentionally failing independent detector controls; repeat VM lifetimes and worker counts. | Detectors actually run and identify their controls; no suppression of newly found runtime faults. Blocked leak checks stay blocked. Per-platform qualification is still required. |

The rendezvous observer should use bounded condition waits, never an unbounded
barrier that can hang the qualification process. Its native counters and
sequence log must be synchronized independently of Parrot. Keep overlap
measurement separate from owner-routing tests: first establish that two VM
callbacks are active on different native threads, then establish correct shared
managed behavior. Having two C observers run while all managed work still
executes on one interpreter is insufficient.

Keep the first runtime experiment deliberately small: two workers, one owner,
one scalar container, one nested reference and finite repeated lifetimes. Then
increase to several worker counts and nested tasks. The test is allowed to fail
and produce a useful diagnosis; it is not allowed to keep workers alive until
process exit and describe that as production-ready embedding.

Regression obligations for the later CMotive integration include
[Sys task/lock tests](../tests/test_sys_stdlib.py),
[class-value-array and shutdown tests](../tests/test_class_value_arrays.py),
[independent array models](../tests/test_array_value_models.py),
[format library tests](../tests/test_format_library.py), and
[formatted output tests](../tests/test_formatted_output.py). Existing successful
cooperative runs do not replace the new simultaneous-execution proof. Existing
cooperative-specific ordering assumptions must be reviewed explicitly; data
races must not be introduced merely to preserve an incidental output order.

## Actionable next packet and stopping decisions

**Next packet: F1-P0/P1 ownership and worker-lifetime proof.** Proposed files are
`tests/native_task_probe.c`, `tests/fixtures/native_task_probe.pir`, and a bounded
runner that writes a separate `evidence/native-task-probe.json` receipt. These
names are proposals; no such artifacts are asserted to exist. The harness may
use pinned internal SDK interfaces for observation only if that dependency is
declared. Production integration must have an explicit, reviewed runtime API;
it must not silently depend on unreviewed foreign structure access.

Before enabling more complex shared-reference work, answer these questions:

1. Can the selected runtime stop, join and reclaim every native worker without
   invalidating shared code, vtables, namespaces or the master's alarm state?
   If not, keep the original failure and submit the smallest runtime lifecycle
   design/patch with a repeated-embedding oracle.
2. Can a fresh Task Sub and all required callback metadata be transferred while
   keeping every resumed continuation on its original interpreter? Does
   `Current` retain the correct CMotive task identity after transfer?
3. Which exact owner roots keep a nested, returned or forwarded reference alive
   after its origin Task completes, and what event authorizes their release?
4. What synchronizes mutable foreign reads with owner writes and GC, including
   `STRING*` results and pointer/class lifetime properties? Is owner routing
   sufficient without deadlock or unacceptable semantic changes?
5. How will canonical identity survive repeated proxy construction and
   multi-hop transfer, and how will stale generations be rejected?
6. Are nested pool creation, task ID allocation, waiter/mailbox completion and
   wake flags race-free under the full instrumented runtime?
7. How are host bridge TLS, owner-tagged resources, task-local cleanup, ordinary
   exceptions and terminal exit delivered without foreign interpreter reentry?

A positive F1-P1/P2 result establishes bounded native-worker feasibility only.
It does not close original-language parity. A failed ownership, cleanup or
detector proof is a reason to keep the cooperative profile and report the
specific missing protocol, not to weaken the readiness gate. This audit adds
source evidence and a concrete next experiment; it makes no new production or
cross-platform qualification claim.
