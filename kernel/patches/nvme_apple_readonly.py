#!/usr/bin/env python3
"""nvme-apple: read-only mode for the j714c bring-up.

The internal SSD also holds both macOS installs. Until Linux has its own
partition, the driver itself refuses everything that could change data:
1. apple_nvme_queue_rq(): an allow list. I/O queue: Read only (no Write,
   Flush, Discard/TRIM, Write Zeroes, ...). Admin queue: Identify, Get Log
   Page, Get Features, queue create/delete, Abort, Async Event, Keep Alive and
   Set Features for the queue count / async events only. Everything else
   (Format, Sanitize, Firmware Download/Commit, Namespace Management, Security
   Send, vendor commands, ...) fails with an I/O error and a log line.
   This also covers user space passthrough (nvme-cli).
2. NVME_QUIRK_FORCE_RO: every namespace and partition is marked read-only.
3. The reset control is optional (no PMGR reset on the first t6050 boots).
Lifting the protection needs a rebuilt kernel (APPLE_NVME_READ_ONLY).
Usage (from the kernel tree root): python3 nvme_apple_readonly.py
"""
import pathlib


def patch(path, subs, marker):
    p = pathlib.Path(path)
    s = p.read_text()
    if marker in s:
        print(f"{path}: already patched")
        return
    for old, new in subs:
        assert s.count(old) == 1, (path, old)
        s = s.replace(old, new)
    p.write_text(s)
    print(f"{path}: patched")


patch("drivers/nvme/host/nvme.h", [(
"""	NVME_QUIRK_ADMIN_PAGE_ALIGN		= (1 << 23),
""",
"""	NVME_QUIRK_ADMIN_PAGE_ALIGN		= (1 << 23),

	/*
	 * Mark all namespaces read-only (Apple ANS bring-up on a disk that
	 * also holds macOS).
	 */
	NVME_QUIRK_FORCE_RO			= (1 << 24),
"""), (
"""	case NVME_QUIRK_ADMIN_PAGE_ALIGN:
		return "admin_page_align";
""",
"""	case NVME_QUIRK_ADMIN_PAGE_ALIGN:
		return "admin_page_align";
	case NVME_QUIRK_FORCE_RO:
		return "force_ro";
""")], "NVME_QUIRK_FORCE_RO")

patch("drivers/nvme/host/core.c", [(
"""	return info->is_readonly || test_bit(NVME_NS_FORCE_RO, &ns->flags);""",
"""	return info->is_readonly || test_bit(NVME_NS_FORCE_RO, &ns->flags) ||
	       (ns->ctrl->quirks & NVME_QUIRK_FORCE_RO);""")], "NVME_QUIRK_FORCE_RO")

patch("drivers/nvme/host/apple.c", [
("""static blk_status_t apple_nvme_queue_rq(struct blk_mq_hw_ctx *hctx,
					const struct blk_mq_queue_data *bd)
{""",
"""/*
 * j714c bring-up: the internal SSD also holds macOS. Only let through
 * commands that cannot change anything stored on it.
 */
#define APPLE_NVME_READ_ONLY 1

static bool apple_nvme_cmd_allowed(struct apple_nvme *anv,
				   struct apple_nvme_queue *q,
				   const struct nvme_command *cmd)
{
	u8 op = cmd->common.opcode;

	if (!APPLE_NVME_READ_ONLY)
		return true;

	if (!q->is_adminq) {
		if (op == nvme_cmd_read)
			return true;
	} else {
		switch (op) {
		case nvme_admin_delete_sq:
		case nvme_admin_create_sq:
		case nvme_admin_get_log_page:
		case nvme_admin_delete_cq:
		case nvme_admin_create_cq:
		case nvme_admin_identify:
		case nvme_admin_abort_cmd:
		case nvme_admin_get_features:
		case nvme_admin_async_event:
		case nvme_admin_keep_alive:
			return true;
		case nvme_admin_set_features:
			switch (le32_to_cpu(cmd->features.fid) & 0xff) {
			case NVME_FEAT_NUM_QUEUES:
			case NVME_FEAT_ASYNC_EVENT:
				return true;
			}
			break;
		}
	}

	dev_warn_ratelimited(anv->dev, "read-only: blocked %s opcode 0x%02x\\n",
			     q->is_adminq ? "admin" : "I/O", op);
	return false;
}

static blk_status_t apple_nvme_queue_rq(struct blk_mq_hw_ctx *hctx,
					const struct blk_mq_queue_data *bd)
{"""),
("""	ret = nvme_setup_cmd(ns, req);
	if (ret)
		return ret;

	if (blk_rq_nr_phys_segments(req)) {""",
"""	ret = nvme_setup_cmd(ns, req);
	if (ret)
		return ret;

	if (!apple_nvme_cmd_allowed(anv, q, cmnd)) {
		ret = BLK_STS_IOERR;
		goto out_free_cmd;
	}

	if (blk_rq_nr_phys_segments(req)) {"""),
("""	anv->reset = devm_reset_control_array_get_exclusive(anv->dev);""",
"""	anv->reset = devm_reset_control_array_get_optional_exclusive(anv->dev);"""),
("""			     NVME_QUIRK_SKIP_CID_GEN | NVME_QUIRK_IDENTIFY_CNS |
			     NVME_QUIRK_ADMIN_PAGE_ALIGN);""",
"""			     NVME_QUIRK_SKIP_CID_GEN | NVME_QUIRK_IDENTIFY_CNS |
			     NVME_QUIRK_ADMIN_PAGE_ALIGN |
			     (APPLE_NVME_READ_ONLY ? NVME_QUIRK_FORCE_RO : 0));"""),
], "APPLE_NVME_READ_ONLY")
