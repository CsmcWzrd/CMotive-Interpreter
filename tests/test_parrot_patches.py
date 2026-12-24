#!/usr/bin/env python3
"""Pinned, offline Parrot patch application and rejection regression. BSL-1.0."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]


class ParrotPatches(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="cmotive-patches-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        (self.root / "tools").mkdir()
        (self.root / "vendor").mkdir()
        self.source = self.root / "parrot-master"
        self.source.mkdir()
        self.manifest = json.loads((ROOT / "vendor/parrot-runtime-patches.json").read_text())
        self.targets = [target for patch in self.manifest["patches"] for target in patch["files"]]
        for name in ["parrot-runtime-patches.json"] + [p["file"] for p in self.manifest["patches"]]:
            shutil.copy2(ROOT / "vendor" / name, self.root / "vendor" / name)
        shutil.copy2(ROOT / "tools/apply_parrot_patches.pl", self.root / "tools/apply_parrot_patches.pl")
        self.archive = self.root / "vendor" / self.manifest["base_archive"]
        try:
            os.link(ROOT / "vendor" / self.manifest["base_archive"], self.archive)
        except OSError:
            shutil.copy2(ROOT / "vendor" / self.manifest["base_archive"], self.archive)
        with zipfile.ZipFile(self.archive) as archive:
            for target in self.targets:
                path = self.source / target["path"]
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(archive.read("parrot-master/" + target["path"]))

    def hashes(self):
        return {row["path"]: hashlib.sha256((self.source / row["path"]).read_bytes()).hexdigest()
                for row in self.targets if (self.source / row["path"]).is_file()}

    def apply(self, expected=0):
        result = subprocess.run(["perl", str(self.root / "tools/apply_parrot_patches.pl"), str(self.source)],
                                text=True, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return result

    def rejected_without_writes(self):
        before = self.hashes()
        result = self.apply(4)
        self.assertEqual(self.hashes(), before)
        return result

    def apply_historical_prefix(self, count):
        # Reconstruct a known historical manifest and its exact static pin
        # only inside this disposable fixture, then restore today's inputs.
        known = {
            5: "13f0d537481bbcf58268a6ea9a7178ad0a07a4a97aed3f56268d0978b509837c",
            6: "cc29840d901b5ec0f8b8a6e12215155274d9dbb17ca45a07e589f08120fabe03",
            7: "48ac863674c9c2bffaeb9206c4ff84afca53c8eb85d991ef6aa9f012af0c9c51",
            8: "d0a72848b42985ab0598396585157af3272100b248661242b7eb842fa880ffe7",
            9: "958fc1bdcacfe46cc266c3dc505583f8bb10f81aec43b870de50e7013a360018",
        }
        manifest_path = self.root / "vendor/parrot-runtime-patches.json"
        installer_path = self.root / "tools/apply_parrot_patches.pl"
        full_manifest = manifest_path.read_bytes()
        full_installer = installer_path.read_bytes()
        historical = dict(self.manifest, patches=self.manifest["patches"][:count])
        historical_bytes = (json.dumps(historical, indent=2) + "\n").encode()
        self.assertEqual(hashlib.sha256(historical_bytes).hexdigest(), known[count])
        current_pin = ("my $MANIFEST_SHA256 = '" + hashlib.sha256(full_manifest).hexdigest() + "';").encode()
        previous_pin = ("my $MANIFEST_SHA256 = '" + known[count] + "';").encode()
        self.assertEqual(full_installer.count(current_pin), 1)
        try:
            manifest_path.write_bytes(historical_bytes)
            installer_path.write_bytes(full_installer.replace(current_pin, previous_pin))
            self.apply()
        finally:
            manifest_path.write_bytes(full_manifest)
            installer_path.write_bytes(full_installer)

    def test_native_compiler_arch_probe_parser(self):
        self.apply()
        # This fixture retains patched source targets rather than all upstream
        # config modules. A minimal non-executing base class lets Perl load the
        # actual patched parser; compiler execution is a separate native test.
        code = r"""
BEGIN {
    package Parrot::Configure::Step; sub fixture { 1 }
    $INC{'Parrot/Configure/Step.pm'} = 1;
}
require shift @ARGV;
my $output = do { local $/; <STDIN> };
my $result = auto::arch::_cmotive_parse_compiler_arch($output);
print defined($result) ? $result : 'unsupported';
"""
        path = self.source / "config/auto/arch.pm"
        for target, width in (("i386",4),("amd64",8),("arm",4),("aarch64",8),("unsupported",8)):
            for newline in ("\n","\r\n"):
                fixture = f"__CMOTIVE_CPU_ARCH__ => '{target}',{newline}__CMOTIVE_POINTER_BYTES__ => {width},{newline}"
                result = subprocess.run(["perl", "-e", code, str(path)], input=fixture, text=True, capture_output=True, timeout=30)
                self.assertEqual((result.returncode,result.stdout),(0,target),result.stderr)
        for fixture in (
                "__CMOTIVE_CPU_ARCH__ => 'aarch64',\n__CMOTIVE_POINTER_BYTES__ => 4,\n",
                "__CMOTIVE_CPU_ARCH__ => 'arm',\n",
                "__CMOTIVE_CPU_ARCH__ => 'amd64',\n__CMOTIVE_CPU_ARCH__ => 'aarch64',\n__CMOTIVE_POINTER_BYTES__ => 8,\n",
                "__CMOTIVE_CPU_ARCH__ => 'arm64ec',\n__CMOTIVE_POINTER_BYTES__ => 8,\n"):
            result = subprocess.run(["perl","-e",code,str(path)],input=fixture,text=True,capture_output=True,timeout=30)
            self.assertNotEqual(result.returncode,0,fixture)

    def test_pristine_application_and_idempotence(self):
        original_zip = hashlib.sha256(self.archive.read_bytes()).hexdigest()
        self.apply()
        self.assertEqual(self.hashes(), {row["path"]: row["patched_sha256"] for row in self.targets})
        before = self.hashes()
        result = self.apply()
        self.assertIn("Already applied", result.stdout)
        self.assertEqual(self.hashes(), before)
        self.assertEqual(hashlib.sha256(self.archive.read_bytes()).hexdigest(), original_zip)

    def test_modified_manifest_is_rejected(self):
        path = self.root / "vendor/parrot-runtime-patches.json"
        path.write_bytes(path.read_bytes() + b" ")
        self.assertIn("manifest", self.rejected_without_writes().stderr)

    def test_modified_patch_is_rejected_before_any_source_write(self):
        path = self.root / "vendor" / self.manifest["patches"][-1]["file"]
        path.write_bytes(path.read_bytes() + b" ")
        self.assertIn("modified patch", self.rejected_without_writes().stderr)

    def test_modified_original_archive_is_rejected(self):
        self.archive.unlink()  # Do not mutate a possible read-only hard link to the original.
        self.archive.write_bytes(b"not the supplied archive")
        self.assertIn("archive digest", self.rejected_without_writes().stderr)

    def test_unknown_late_source_is_rejected_before_any_write(self):
        path = self.source / self.targets[-1]["path"]
        path.write_bytes(path.read_bytes() + b"\n/* local alteration */\n")
        self.assertIn("unknown source", self.rejected_without_writes().stderr)

    def test_partial_patch_is_rejected(self):
        self.apply()
        row = self.manifest["patches"][0]["files"][0]
        with zipfile.ZipFile(self.archive) as archive:
            (self.source / row["path"]).write_bytes(archive.read("parrot-master/" + row["path"]))
        self.assertIn("partially applied", self.rejected_without_writes().stderr)

    def test_missing_target_is_rejected_before_any_write(self):
        (self.source / self.targets[-1]["path"]).unlink()
        self.assertIn("missing regular", self.rejected_without_writes().stderr)

    def test_completed_prefix_is_accepted(self):
        self.apply()
        with zipfile.ZipFile(self.archive) as archive:
            for patch in self.manifest["patches"][2:]:
                for row in patch["files"]:
                    (self.source / row["path"]).write_bytes(archive.read("parrot-master/" + row["path"]))
        self.apply()
        self.assertEqual(self.hashes(), {row["path"]: row["patched_sha256"] for row in self.targets})

    def test_read_only_sdk_verification_requires_final_sources(self):
        command = ["perl", str(self.root / "tools/apply_parrot_patches.pl"), "--verify", str(self.source)]
        before = self.hashes()
        result = subprocess.run(command, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 4)
        self.assertIn("still requires", result.stderr)
        self.assertEqual(self.hashes(), before)
        self.apply()
        before = self.hashes()
        result = subprocess.run(command, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.hashes(), before)

    def test_partially_applied_final_chained_patch_is_rejected(self):
        self.apply()
        patch = next(p for p in self.manifest["patches"]
                     if p["file"] == "cmotive-parrot-integer-arithmetic.patch")
        row = patch["files"][0]
        with zipfile.ZipFile(self.archive) as archive:
            (self.source / row["path"]).write_bytes(archive.read("parrot-master/" + row["path"]))
        self.assertIn("partially applied", self.rejected_without_writes().stderr)

    def test_completed_five_patch_prefix_requires_alarm_patch_and_upgrades(self):
        self.apply_historical_prefix(5)
        patch = self.manifest["patches"][5]
        self.assertEqual(patch["file"], "cmotive-parrot-alarm-synchronization.patch")
        self.assertEqual(len(patch["files"]), 1)
        before = self.hashes()
        command = ["perl", str(self.root / "tools/apply_parrot_patches.pl"), "--verify", str(self.source)]
        result = subprocess.run(command, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 4)
        self.assertIn("still requires", result.stderr)
        self.assertEqual(self.hashes(), before)
        self.apply()
        self.assertEqual(self.hashes(), {target["path"]: target["patched_sha256"] for target in self.targets})

    def test_completed_six_patch_prefix_upgrades_all_three_remaining_patches(self):
        self.apply_historical_prefix(6)
        patch = self.manifest["patches"][6]
        self.assertEqual(patch["file"], "cmotive-parrot-empty-string-export.patch")
        self.assertEqual([row["path"] for row in patch["files"]], ["src/string/api.c"])
        before = self.hashes()
        command = ["perl", str(self.root / "tools/apply_parrot_patches.pl"), "--verify", str(self.source)]
        result = subprocess.run(command, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 4)
        self.assertIn("still requires", result.stderr)
        self.assertEqual(self.hashes(), before)
        self.apply()
        after = self.hashes()
        self.assertEqual({name for name in before if before[name] != after[name]},
                         {"src/string/api.c", "src/packfile/api.c", "config/auto/arch.pm", "config/auto/gcc/test_c.in", "compilers/imcc/cfg.c", "compilers/imcc/reg_alloc.c"})
        self.assertEqual(after, {target["path"]: target["patched_sha256"] for target in self.targets})

    def test_completed_seven_patch_prefix_upgrades_debug_growth_and_arch_probe(self):
        self.apply_historical_prefix(7)
        patch = self.manifest["patches"][7]
        self.assertEqual(patch["file"], "cmotive-parrot-debug-growth.patch")
        self.assertEqual([row["path"] for row in patch["files"]], ["src/packfile/api.c"])
        before = self.hashes()
        command = ["perl", str(self.root / "tools/apply_parrot_patches.pl"), "--verify", str(self.source)]
        result = subprocess.run(command, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 4)
        self.assertIn("still requires", result.stderr)
        self.assertEqual(self.hashes(), before)
        self.apply()
        after = self.hashes()
        self.assertEqual({name for name in before if before[name] != after[name]}, {"src/packfile/api.c", "config/auto/arch.pm", "config/auto/gcc/test_c.in", "compilers/imcc/cfg.c", "compilers/imcc/reg_alloc.c"})
        self.assertEqual(after, {target["path"]: target["patched_sha256"] for target in self.targets})

    def test_completed_eight_patch_prefix_requires_arch_and_imcc_targets(self):
        self.apply_historical_prefix(8)
        before = self.hashes()
        command = ["perl", str(self.root / "tools/apply_parrot_patches.pl"), "--verify", str(self.source)]
        result = subprocess.run(command, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 4)
        self.assertIn("still requires", result.stderr)
        self.assertEqual(self.hashes(), before)
        self.apply()
        after = self.hashes()
        self.assertEqual({name for name in before if before[name] != after[name]},
                         {"config/auto/arch.pm", "config/auto/gcc/test_c.in", "compilers/imcc/cfg.c", "compilers/imcc/reg_alloc.c"})
        self.assertEqual(after, {target["path"]:target["patched_sha256"] for target in self.targets})

    def test_completed_nine_patch_prefix_requires_imcc_indexes(self):
        self.apply_historical_prefix(9)
        before = self.hashes()
        command = ["perl", str(self.root / "tools/apply_parrot_patches.pl"), "--verify", str(self.source)]
        result = subprocess.run(command, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 4)
        self.assertIn("still requires", result.stderr)
        self.assertEqual(self.hashes(), before)
        self.apply()
        after = self.hashes()
        self.assertEqual({name for name in before if before[name] != after[name]},
                         {"compilers/imcc/cfg.c", "compilers/imcc/reg_alloc.c"})
        self.assertEqual(after, {target["path"]: target["patched_sha256"] for target in self.targets})
        self.assertEqual(subprocess.run(command, capture_output=True, text=True, timeout=30).returncode, 0)

    def test_partly_applied_index_patch_rejects_without_writes(self):
        self.apply()
        with zipfile.ZipFile(self.archive) as archive:
            (self.source / "compilers/imcc/cfg.c").write_bytes(
                archive.read("parrot-master/compilers/imcc/cfg.c"))
        self.assertIn("partially applied", self.rejected_without_writes().stderr)

    def test_symlink_target_is_rejected(self):
        row = self.targets[0]
        path = self.source / row["path"]
        outside = self.root / "outside.c"
        path.rename(outside)
        try:
            path.symlink_to(outside)
        except OSError as error:
            self.skipTest("host cannot create test symlink: " + str(error))
        before = outside.read_bytes()
        self.assertIn("symbolic link", self.rejected_without_writes().stderr)
        self.assertEqual(outside.read_bytes(), before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
