#!/usr/bin/env python3
"""dockchannel-hid: selectable multi-touch reset after firmware load (t6050 bring-up).

On t6050 the MTP firmware rejects the reset command sent after the trackpad
firmware (output report 0x40 ... failed with err 0xe00002c2), and the
interface never becomes ready. This adds a runtime parameter to try other
forms of the command, and lets a timed-out start be retried.

  /sys/module/dockchannel_hid/parameters/mt_reset_mode
    0  default: {0x40, 1, iface, 0} then {0x40, 1, iface, 2}
    1  no reset
    2  only {0x40, 1, iface, 2}
    3  {0x40, 0, iface, 0} then {0x40, 0, iface, 2}
    4  {0x40, iface, 0} then {0x40, iface, 2}
    5  {0x40, 1, iface, 1}
  /sys/module/dockchannel_hid/parameters/mt_fw_unk1   (send-firmware byte 1, default 2)

Usage (from the kernel tree root): python3 dchid_mt_reset_mode.py
"""
import pathlib

p = pathlib.Path("drivers/hid/dockchannel-hid/dockchannel-hid.c")
s = p.read_text()
if "mt_reset_mode" in s:
    print("already patched")
    raise SystemExit


def sub(old, new):
    global s
    assert s.count(old) == 1, old
    s = s.replace(old, new)


sub("#define CMD_RESET_INTERFACE 0x40\n", '''#define CMD_RESET_INTERFACE 0x40

static int mt_reset_mode;
module_param(mt_reset_mode, int, 0644);
MODULE_PARM_DESC(mt_reset_mode, "t6050 bring-up: multi-touch reset variant after firmware load");
static int mt_fw_unk1 = 2;
module_param(mt_fw_unk1, int, 0644);
MODULE_PARM_DESC(mt_fw_unk1, "t6050 bring-up: byte 1 of the send-firmware command");
''')

sub('''static int dchid_reset_interface(struct dchid_iface *iface, int state)
{
	u8 msg[] = { CMD_RESET_INTERFACE, 1, iface->index, state };

	return dchid_comm_cmd(iface->dchid, msg, sizeof(msg));
}''', '''static int dchid_reset_interface(struct dchid_iface *iface, int state)
{
	u8 msg[] = { CMD_RESET_INTERFACE, 1, iface->index, state };

	return dchid_comm_cmd(iface->dchid, msg, sizeof(msg));
}

static void dchid_reset_mt(struct dchid_iface *iface)
{
	struct device *dev = iface->dchid->dev;
	int ret0 = 0, ret2 = 0;

	switch (mt_reset_mode) {
	case 1:
		break;
	case 2:
		ret2 = dchid_reset_interface(iface, 2);
		break;
	case 3: {
		u8 a[] = { CMD_RESET_INTERFACE, 0, iface->index, 0 };
		u8 b[] = { CMD_RESET_INTERFACE, 0, iface->index, 2 };
		ret0 = dchid_comm_cmd(iface->dchid, a, sizeof(a));
		ret2 = dchid_comm_cmd(iface->dchid, b, sizeof(b));
		break;
	}
	case 4: {
		u8 a[] = { CMD_RESET_INTERFACE, iface->index, 0 };
		u8 b[] = { CMD_RESET_INTERFACE, iface->index, 2 };
		ret0 = dchid_comm_cmd(iface->dchid, a, sizeof(a));
		ret2 = dchid_comm_cmd(iface->dchid, b, sizeof(b));
		break;
	}
	case 5:
		ret0 = dchid_reset_interface(iface, 1);
		break;
	default:
		ret0 = dchid_reset_interface(iface, 0);
		ret2 = dchid_reset_interface(iface, 2);
		break;
	}
	dev_info(dev, "multi-touch reset mode %d: %d / %d\\n", mt_reset_mode, ret0, ret2);
}''')

sub("		.unk1 = 2,\n", "		.unk1 = mt_fw_unk1,\n")

sub('''		dev_info(iface->dchid->dev, "Resetting %s\\n", iface->name);
		dchid_reset_interface(iface, 0);
		dchid_reset_interface(iface, 2);''', '''		dev_info(iface->dchid->dev, "Resetting %s\\n", iface->name);
		dchid_reset_mt(iface);''')

# allow a retry after a timed-out start
sub('''		if (!wait_for_completion_timeout(&iface->ready, msecs_to_jiffies(START_TIMEOUT_MS))) {
			dev_err(iface->dchid->dev, "iface %s start timed out\\n", iface->name);
			return -ETIMEDOUT;''', '''		if (!wait_for_completion_timeout(&iface->ready, msecs_to_jiffies(START_TIMEOUT_MS))) {
			dev_err(iface->dchid->dev, "iface %s start timed out\\n", iface->name);
			iface->starting = false;
			return -ETIMEDOUT;''')

p.write_text(s)
print("patched", p)
