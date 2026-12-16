#!/bin/sh
# Offline Linux build from the exact supplied source archives.
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$root"
expected=ed78ba952fcb80611c46eb83974ac4a37c7be415818344dd6dac2a43761aaa8f
actual=$(sha256sum vendor/parrot-source-8.2.0.zip)
actual=${actual%% *}
if [ "$actual" != "$expected" ]; then
    echo 'The supplied Parrot source archive checksum does not match.' >&2
    exit 1
fi
if [ ! -f vendor/parrot-master/Configure.pl ]; then
    unzip -q vendor/parrot-source-8.2.0.zip -d vendor
fi
sh tools/build_parrot.sh "$root/vendor/parrot-master"
python3 3rd_party/build.py
make PARROT_SRC="$root/vendor/parrot-master" -j"${CMOTIVE_BUILD_JOBS:-4}"
make PARROT_SRC="$root/vendor/parrot-master" stdlib
echo 'Built CMotive and CMotiveBCC with bytecode command images and three interpreted standard-library archives.'
