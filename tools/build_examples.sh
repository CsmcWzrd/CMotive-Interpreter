#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$root"
bin/CMotiveBCC examples/classes.CMOT -o examples/classes.exz
bin/CMotiveBCC examples/math.HMTV --library -o examples/math.exz
bin/CMotiveBCC examples/linked.CMTV --link examples/math.exz -o examples/linked.exz
bin/CMotiveBCC examples/sample-example.CMOT --link stdlib/CMotiveAndObjective.exz -o examples/sample-example.exz
bin/CMotiveBCC examples/sys-library-demo.CMOT --link stdlib/Sys.exz -o examples/sys-library-demo.exz
bin/CMotiveBCC examples/stl-library-demo.CMOT --link stdlib/SysSTL.exz -o examples/stl-library-demo.exz
bin/CMotiveBCC examples/formatted-output.CMOT --link stdlib/Sys.exz -o examples/formatted-output.exz
bin/CMotiveBCC examples/apache-echo.CMOT --link stdlib/Sys.exz -o examples/apache-echo.exz
bin/CMotive examples/classes.exz
bin/CMotive examples/linked.exz
bin/CMotive examples/sample-example.exz
bin/CMotive examples/sys-library-demo.exz
bin/CMotive examples/stl-library-demo.exz
bin/CMotive examples/formatted-output.exz
bin/CMotive examples/apache-echo.exz < /dev/null
if [ "${CMOTIVE_NETWORK:-1}" != 0 ]; then
    bin/CMotiveBCC examples/phase2-backend-demo.CMOT --link stdlib/Sys.exz -o examples/phase2-backend-demo.exz
    bin/CMotive examples/phase2-backend-demo.exz
fi

# The numbered corpus is a regression suite with both runnable examples and
# intentional compiler rejections. Retain per-run outputs outside examples/.
python3 tests/run_numbered_examples.py \
    --examples examples/numbered --headers examples/numbered/headers \
    --stdlib-include stdlib/include --bin bin \
    --out build/numbered-example-receipts --unique-output
