#!/usr/bin/env python3
"""nvme-apple: allow writes only inside the Linux partition (j714c).

Extends the read-only allow list of nvme_apple_readonly.py. With a non-empty
window the I/O queue also accepts:
- Write, only on namespace 1 and only if every block of the command lies
  inside [APPLE_NVME_WRITE_SLBA, APPLE_NVME_WRITE_SLBA + APPLE_NVME_WRITE_NLB);
- Flush (it only commits data already written).
Everything else stays blocked: writes outside the window, Write Zeroes,
Dataset Management (TRIM), Copy, Write Uncorrectable, Format, ... .
Write Zeroes is also switched off in the NVMe core, so it is never tried.
NVME_QUIRK_FORCE_RO is dropped when the window is set (the init script marks
the other partitions read-only for the block layer).

The window comes from kernel/linux-window.conf (make_linux_window.sh, from
diskutil on macOS), in logical blocks of the namespace (4096 bytes here).
Changing it needs a rebuilt kernel. Re-running this script updates it.
Usage (from the kernel tree root, after nvme_apple_quiet.py):
python3 nvme_apple_write_window.py <path to linux-window.conf>
"""
import re
import sys

conf = {}
for line in open(sys.argv[1]):
    line = line.strip()
    if line and not line.startswith("#"):
        k, v = line.split("=", 1)
        conf[k] = v
slba, nlb, lbs = int(conf["START_LBA"]), int(conf["NUM_LBA"]), int(conf["LBA_SIZE"])
assert lbs == 4096 and slba > 0 and nlb > 0, conf

p = "drivers/nvme/host/apple.c"
s = open(p).read()

if "APPLE_NVME_WRITE_SLBA" in s:
    s = re.sub(r"#define APPLE_NVME_WRITE_SLBA\s+\S+", f"#define APPLE_NVME_WRITE_SLBA {slba}ULL", s)
    s = re.sub(r"#define APPLE_NVME_WRITE_NLB\s+\S+", f"#define APPLE_NVME_WRITE_NLB {nlb}ULL", s)
    s = re.sub(r"/\* Linux partition: .* \*/", f"/* Linux partition: {conf['PARTUUID']} */", s)
    open(p, "w").write(s)
    print("window updated:", slba, nlb)
    raise SystemExit

def sub(old, new):
    global s
    assert s.count(old) == 1, old
    s = s.replace(old, new)

sub("""#define APPLE_NVME_READ_ONLY 1
""", f"""#define APPLE_NVME_READ_ONLY 1

/*
 * The only blocks that may be written (namespace 1, logical blocks).
 * NLB 0 = no writes at all.
 */
/* Linux partition: {conf['PARTUUID']} */
#define APPLE_NVME_WRITE_SLBA {slba}ULL
#define APPLE_NVME_WRITE_NLB {nlb}ULL

static bool apple_nvme_write_in_window(const struct nvme_command *cmd)
{{
	u64 slba = le64_to_cpu(cmd->rw.slba);
	u64 nlb = (u64)le16_to_cpu(cmd->rw.length) + 1;

	return APPLE_NVME_WRITE_NLB &&
	       le32_to_cpu(cmd->rw.nsid) == 1 &&
	       slba >= APPLE_NVME_WRITE_SLBA &&
	       slba - APPLE_NVME_WRITE_SLBA <= APPLE_NVME_WRITE_NLB &&
	       nlb <= APPLE_NVME_WRITE_NLB - (slba - APPLE_NVME_WRITE_SLBA);
}}
""")

sub("""	if (!q->is_adminq) {
		if (op == nvme_cmd_read)
			return true;
	} else {""", """	if (!q->is_adminq) {
		if (op == nvme_cmd_read)
			return true;
		if (op == nvme_cmd_flush && APPLE_NVME_WRITE_NLB)
			return true;
		if (op == nvme_cmd_write && apple_nvme_write_in_window(cmd))
			return true;
		if (op == nvme_cmd_write) {
			dev_warn_ratelimited(anv->dev,
				"read-only: blocked write nsid %u lba %llu +%u\\n",
				le32_to_cpu(cmd->rw.nsid),
				le64_to_cpu(cmd->rw.slba),
				le16_to_cpu(cmd->rw.length) + 1);
			return false;
		}
	} else {""")

sub("""			     (APPLE_NVME_READ_ONLY ? NVME_QUIRK_FORCE_RO : 0));""",
    """			     NVME_QUIRK_DISABLE_WRITE_ZEROES |
			     (APPLE_NVME_READ_ONLY && !APPLE_NVME_WRITE_NLB ?
			      NVME_QUIRK_FORCE_RO : 0));""")

sub("""	J714C_TRACE(anv, "secure bar: %s",""", """	if (APPLE_NVME_READ_ONLY)
		dev_info(anv->dev, "writes allowed only to LBA %llu..%llu (%llu MiB)\\n",
			 APPLE_NVME_WRITE_SLBA,
			 APPLE_NVME_WRITE_SLBA + APPLE_NVME_WRITE_NLB - 1,
			 APPLE_NVME_WRITE_NLB * 4096 >> 20);
	J714C_TRACE(anv, "secure bar: %s",""")

open(p, "w").write(s)
print("patched", p, slba, nlb)
