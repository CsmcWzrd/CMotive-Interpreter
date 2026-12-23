#!/usr/bin/env perl
# Exact, offline application of the reviewed Parrot patches. BSL-1.0.
# Parrot source changes themselves retain their Artistic-2.0 license.
use strict;
use warnings;
use Cwd qw(abs_path);
use Digest::SHA qw(sha256_hex);
use File::Basename qw(dirname);
use File::Spec;
use File::Temp qw(tempfile);
use FindBin;
use JSON::PP qw(decode_json);

my $MANIFEST_SHA256 = '958fc1bdcacfe46cc266c3dc505583f8bb10f81aec43b870de50e7013a360018';
sub reject { die "CMotive Parrot patch validation: $_[0]\n"; }
sub read_bytes {
    my ($path) = @_;
    open my $file, '<:raw', $path or reject("cannot read $path: $!");
    local $/;
    my $data = <$file>;
    close $file or reject("cannot close $path: $!");
    return defined($data) ? $data : '';
}
sub file_hash {
    my ($path) = @_;
    open my $file, '<:raw', $path or reject("cannot read $path: $!");
    my $digest = Digest::SHA->new(256)->addfile($file)->hexdigest;
    close $file or reject("cannot close $path: $!");
    return $digest;
}
sub safe_relative {
    my ($path) = @_;
    reject('invalid relative path') unless defined($path) && $path =~ m{\A[A-Za-z0-9_./-]+\z};
    reject("unsafe relative path $path") if $path =~ m{\A/|//|/\z} || grep { $_ eq '.' || $_ eq '..' } split m{/}, $path;
    return $path;
}
sub source_path {
    my ($root, $relative) = @_;
    safe_relative($relative);
    my $path = $root;
    for my $part (split m{/}, $relative) {
        $path = File::Spec->catfile($path, $part);
        reject("symbolic link in patch target $relative") if -l $path;
    }
    reject("missing regular patch target $relative") unless -f $path;
    return $path;
}
sub lines { return $_[0] =~ /.*\n|.+\z/g; }

# This intentionally implements only the unified diff form emitted for the
# pinned, existing UTF-8/ASCII source files. No fuzzy context, offsets, new
# paths, binary patches, shell commands, or inferred target filenames exist.
sub patched_files {
    my ($patch, $expected, $original) = @_;
    my @patch_lines = lines($patch);
    my $cursor = 0;
    my %result;
    # A pinned patch may start with its human-readable provenance paragraph.
    ++$cursor while $cursor < @patch_lines && $patch_lines[$cursor] !~ m{\A--- a/};
    while ($cursor < @patch_lines) {
        my $old_header = $patch_lines[$cursor++];
        reject('unexpected patch header') unless $old_header =~ m{\A--- a/([^\t\r\n]+)(?:\t[^\r\n]*)?\r?\n\z};
        my $path = safe_relative($1);
        reject("unlisted or repeated patch target $path") unless exists($expected->{$path}) && !exists($result{$path});
        reject('missing new-file header') if $cursor == @patch_lines;
        my $new_header = $patch_lines[$cursor++];
        reject("mismatched patch target $path") unless $new_header =~ m{\A\+\+\+ b/([^\t\r\n]+)(?:\t[^\r\n]*)?\r?\n\z} && $1 eq $path;
        my @input = lines($original->{$path});
        my @output;
        my $input_at = 0;
        my $hunks = 0;
        while ($cursor < @patch_lines && $patch_lines[$cursor] =~ /^\@\@ /) {
            my $header = $patch_lines[$cursor++];
            reject("invalid hunk header in $path") unless $header =~ /\A\@\@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? \@\@[^\r\n]*\r?\n\z/;
            my ($old_start, $old_count, $new_start, $new_count) = ($1, defined($2) ? $2 : 1, $3, defined($4) ? $4 : 1);
            my $target = $old_start ? $old_start - 1 : 0;
            reject("overlapping/out-of-range hunk in $path") if $target < $input_at || $target > @input;
            push @output, @input[$input_at .. $target - 1] if $target > $input_at;
            $input_at = $target;
            reject("new-file hunk offset differs in $path") unless @output == ($new_start ? $new_start - 1 : 0);
            my ($removed, $added) = (0, 0);
            while ($removed < $old_count || $added < $new_count) {
                reject("truncated hunk in $path") if $cursor == @patch_lines;
                my $line = $patch_lines[$cursor++];
                my $kind = substr($line, 0, 1, '');
                reject("unsupported hunk record in $path") unless $kind eq ' ' || $kind eq '+' || $kind eq '-';
                if ($kind ne '+') {
                    reject("hunk context does not match $path") if $input_at == @input || $input[$input_at] ne $line;
                    ++$input_at;
                    ++$removed;
                }
                if ($kind ne '-') { push @output, $line; ++$added; }
                reject("hunk length differs in $path") if $removed > $old_count || $added > $new_count;
            }
            ++$hunks;
        }
        reject("no hunks in $path") unless $hunks;
        push @output, @input[$input_at .. $#input] if $input_at < @input;
        $result{$path} = join('', @output);
        reject("patched digest differs in $path") unless sha256_hex($result{$path}) eq $expected->{$path}{patched_sha256};
    }
    reject('patch target list differs from manifest') unless keys(%result) == keys(%$expected);
    return \%result;
}

sub run {
    my $verify_only = @ARGV && $ARGV[0] eq '--verify';
    shift @ARGV if $verify_only;
    reject('usage: perl tools/apply_parrot_patches.pl [--verify] /path/to/extracted/parrot-master') unless @ARGV == 1;
    my $root = abs_path($ARGV[0]);
    reject('source directory does not exist') unless defined($root) && -d $root;
    my $vendor = File::Spec->catdir($FindBin::Bin, '..', 'vendor');
    my $manifest_bytes = read_bytes(File::Spec->catfile($vendor, 'parrot-runtime-patches.json'));
    reject('missing or modified pinned patch manifest') unless sha256_hex($manifest_bytes) eq $MANIFEST_SHA256;
    my $manifest = decode_json($manifest_bytes);
    reject('unsupported patch manifest format') unless $manifest->{format} == 1;
    safe_relative($manifest->{base_archive});
    reject('original Parrot source archive digest differs') unless file_hash(File::Spec->catfile($vendor, $manifest->{base_archive})) eq $manifest->{base_sha256};
    # A later reviewed patch may deliberately change the same generated file.
    # Its original digest must equal the preceding patch's resulting digest.
    # Accept only exact states along this pinned chain, never a fuzzy mixture.
    my %chains;
    for my $entry (@{$manifest->{patches}}) {
        for my $target (@{$entry->{files}}) {
            my $relative = safe_relative($target->{path});
            if (!exists $chains{$relative}) {
                $chains{$relative} = [$target->{original_sha256}];
            } else {
                reject("broken source digest chain for $relative") unless $chains{$relative}[-1] eq $target->{original_sha256};
            }
            reject("empty source change for $relative") if $target->{original_sha256} eq $target->{patched_sha256};
            push @{$chains{$relative}}, $target->{patched_sha256};
            $target->{_stage} = $#{$chains{$relative}};
        }
    }
    my (%writes, %paths, %seen, @messages);
    for my $entry (@{$manifest->{patches}}) {
        safe_relative($entry->{file});
        my $patch = read_bytes(File::Spec->catfile($vendor, $entry->{file}));
        reject("missing or modified patch $entry->{file}") unless sha256_hex($patch) eq $entry->{sha256};
        my (%expected, %original);
        my ($old, $new) = (0, 0);
        for my $target (@{$entry->{files}}) {
            my $relative = safe_relative($target->{path});
            ++$seen{$relative};
            my $path = source_path($root, $relative);
            my $bytes = exists($writes{$relative}) ? $writes{$relative} : read_bytes($path);
            my $hash = sha256_hex($bytes);
            my $level = -1;
            for my $index (0 .. $#{$chains{$relative}}) {
                $level = $index if $chains{$relative}[$index] eq $hash;
            }
            if ($level == $target->{_stage} - 1) { ++$old; }
            elsif ($level >= $target->{_stage}) { ++$new; }
            else { reject("unknown source content or missing prerequisite at $relative; re-extract the supplied archive"); }
            $paths{$relative} = $path;
            $expected{$relative} = $target;
            $original{$relative} = $bytes;
        }
        reject("partially applied patch $entry->{file}; re-extract the supplied archive") if $old && $new;
        reject("empty target list for $entry->{file}") unless $old || $new;
        if ($old) {
            my $patched = patched_files($patch, \%expected, \%original);
            @writes{keys %$patched} = values %$patched;
            push @messages, "Applied $entry->{file}";
        } else { push @messages, "Already applied $entry->{file}"; }
    }
    # Validate every patch and every source before changing even the first file.
    reject('SDK source still requires pinned patches; apply them and rebuild the SDK before verification')
        if $verify_only && keys(%writes);
    my %temporary;
    eval {
        for my $relative (sort keys %writes) {
            my $path = $paths{$relative};
            my ($file, $temporary) = tempfile('.cmotive-patch-XXXXXXXX', DIR => dirname($path), UNLINK => 0);
            $temporary{$relative} = $temporary;
            binmode $file;
            print {$file} $writes{$relative} or reject("cannot write $relative: $!");
            close $file or reject("cannot close $relative: $!");
            chmod((stat($path))[2] & 07777, $temporary) or reject("cannot preserve mode on $relative: $!");
        }
        for my $relative (sort keys %writes) {
            rename $temporary{$relative}, $paths{$relative} or reject("cannot atomically replace $relative: $!");
            delete $temporary{$relative};
        }
        1;
    } or do {
        my $error = $@ || 'unknown write failure';
        unlink $_ for values %temporary;
        die $error;
    };
    print "$_\n" for @messages;
    print "Validated original archive and all ", scalar(keys %seen), " source targets.\n";
}

eval { run(); 1 } or do { print STDERR ($@ || "patch validation failed\n"); exit 4; };
