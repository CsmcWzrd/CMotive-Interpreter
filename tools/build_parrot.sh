#!/bin/sh
# Build the supplied Parrot source for CMotive's native embedding adapter.
# No network access, Python, package manager, or preinstalled Parrot required.
set -eu
project_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
parrot_source=${1:-"$project_dir/vendor/parrot-master"}
build_jobs=${CMOTIVE_BUILD_JOBS:-4}
case "$build_jobs" in ''|*[!0-9]*) echo "Invalid CMOTIVE_BUILD_JOBS" >&2; exit 2;; esac
if [ ! -f "$parrot_source/Configure.pl" ] || [ ! -f "$parrot_source/LICENSE" ]; then
    echo "Usage: tools/build_parrot.sh /absolute/path/to/extracted/parrot-master" >&2
    exit 2
fi
parrot_source=$(CDPATH= cd -- "$parrot_source" && pwd)
# The original vendor ZIP remains untouched. Core Perl performs strict digest
# and unified-diff validation before it changes any reviewed source target.
perl "$project_dir/tools/apply_parrot_patches.pl" "$parrot_source"
mkdir -p "$project_dir/evidence" "$project_dir/lib" "$project_dir/licenses"
cd "$parrot_source"
perl Configure.pl --nomanicheck --without-gmp --without-libffi --without-icu \
    --without-gettext --without-opengl --without-readline --without-pcre \
    --without-zlib --prefix="$project_dir/vendor/parrot-install" \
    > "$project_dir/evidence/parrot-configure.log" 2>&1
make -j"$build_jobs" > "$project_dir/evidence/parrot-build.log" 2>&1
# Linux is the qualified build target for this checkpoint. Other host builds
# must preserve Parrot's native naming and be tested before release promotion.
if [ ! -f blib/lib/libparrot.so.8.2.0 ]; then
    echo "Parrot built, but this packaging script currently qualifies Linux only" >&2
    exit 3
fi
cp blib/lib/libparrot.so.8.2.0 "$project_dir/lib/libparrot.so.8.2.0.new"
mv -f "$project_dir/lib/libparrot.so.8.2.0.new" "$project_dir/lib/libparrot.so.8.2.0"
cp LICENSE "$project_dir/licenses/Parrot-Artistic-2.0.txt"
./parrot --version > "$project_dir/evidence/parrot-version.txt"
printf 'Parrot source: %s\nRuntime library: %s\n' \
    "$parrot_source" "$project_dir/lib/libparrot.so.8.2.0"
