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
bin/CMotive examples/classes.exz
bin/CMotive examples/linked.exz
bin/CMotive examples/sample-example.exz
bin/CMotive examples/sys-library-demo.exz
bin/CMotive examples/stl-library-demo.exz
bin/CMotive examples/formatted-output.exz
