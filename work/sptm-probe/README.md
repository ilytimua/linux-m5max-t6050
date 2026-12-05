# T6050 SPTM SMP probe — unverified candidate

This is a **diagnostic BootKC candidate**, not an SPTM-capable Linux image.
It is intended to answer one narrow question: after iBoot loads SPTM and
m1n1 makes the boot-handoff call, can CPU1 be registered, released through
the six-core t6050 PMGR sequence, and reach the secondary entry code?

## Contents

- `m1n1-t6050-sptm-smp-probe.bootkc.macho` — m1n1 plus the embedded probe,
  packaged as a one-entry `MH_FILESET`/BootKC-shaped image.
- `m1n1-sptm-probe.patch` — source changes against the local m1n1-t6050 tree.
- `pack_bootkc.py` — local packager used for this candidate.
- `SHA256SUMS` — artifact checksum.

## Expected screen result

Success prints:

```
SPTM probe RESULT: CPU1 reached m1n1 secondary entry
```

A timeout or an SPTM panic does not by itself prove that SPTM cannot start
secondaries: this first probe also depends on the guessed `(0, 0x12)` CPU
registration call and on the unverified BootKC packaging. Capture the last
screen output before rebooting.

## Installation

Use a **test macOS volume** with permissive boot security, not the primary
volume. Copy the image to the Mac, boot 1TR, and configure it as the test
volume's kernel collection (without `--raw`):

```
sudo kmutil configure-boot \
  -c "/path/to/m1n1-t6050-sptm-smp-probe.bootkc.macho" \
  -v "/Volumes/TEST MACOS"
```

This does not install or alter the m1n1 GitHub repository. Do not deploy this
candidate to the internal ESP or Linux partition. If it hangs, use the
project's documented forced-power-off procedure and restore the previous test
volume boot configuration from 1TR.

## Known limits

- The image has compiled successfully and its outer/inner Mach-O headers,
  file-set entry, segment names, and entry-point range were checked locally.
- No iBoot acceptance or SPTM execution has been verified on the Mac. The
  package is structurally based on the local macOS BootKC layout but remains
  experimental.
- The probe intentionally stops after the SMP result. It does not boot Linux.
  The existing Linux image still uses ordinary arm64 page-table writes and
  cannot be represented as SPTM-ready until the Linux SPTM MMU work is done.
- The `sptm_register_cpu` call ABI and handoff ordering are not confirmed on
  hardware; a negative result can be inconclusive.
