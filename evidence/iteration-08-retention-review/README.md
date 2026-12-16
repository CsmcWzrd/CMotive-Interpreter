# Retention tooling review

These are isolated controls for the evidence archive helper. They do not
qualify the compiler, interpreter, dependency APIs, or a production release.
No release gate or canonical source/test/build script was changed by this
review. The helper and root retention README are outside those fingerprints.

The actual generated dependency file aliases were read from the initial
source-build workspace. Twenty-one control groups cover valid aliases,
confined traversal, rejected paths/objects, cycle/depth, mutation detection and
optional native installation work-tree selection. Raw output and exact helper
identity are recorded in controls.log and controls.json.

The diff compares the helper with the retained 0.8.0 development checkpoint.
It adds confined parent-relative file aliases and optional native installation
evidence closure while keeping release validation unchanged.

For a local replay, run the controls script from the restored project root. It
finds a completed generated dependency source tree in the initial build
workspace or a retained clean build. Set CMOTIVE_RETENTION_REVIEW_ROOT and
CMOTIVE_RETENTION_ALIAS_ROOT explicitly if those locations differ. The latter
names the directory containing sources/. Tests require the generated aliases;
they do not silently skip that check if only unbuilt source archives exist.

Any size-projection files in this directory describe estimates based on
already built comparable artifacts. They are not measurements of a final
qualification ZIP or a claim that the pending fresh builds passed.

## Exact ordinary SDK recovery follow-up

The helper now retains the entire canonical vendor/parrot-master configured
SDK. Its runtime library must match the deployed library and the current
gate runtime identity. Configuration, Makefile and executable identities are
recorded in the archive manifest. Full inventory checks protect every SDK file.

Only the three affected inventory/SDK identity groups were rerun for this
addition; sdk-controls.log and sdk-controls.json contain that execution.
The initial 21-group script is retained as test_retention_controls_initial.py
to preserve the source identity associated with controls.json.
