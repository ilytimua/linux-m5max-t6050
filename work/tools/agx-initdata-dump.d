#!/usr/sbin/dtrace -s
/*
 * Dump the AGX firmware InitData buffers that macOS itself built (kext com.apple.AGXG17X, macOS 27.3).
 *
 * Run as root on macOS with SIP off (dtrace enabled):
 *   sudo dtrace -s work/tools/agx-initdata-dump.d -o results/agx-initdata.txt
 * then:
 *   python3 work/tools/agx_dump_parse.py results/agx-initdata.txt results/agx-initdata
 *
 * Layout (AGXFirmware::allocFirmwareData, 27.2 = 27.3 26C5035r = 26C5056a): the AGXArmFirmware object holds
 * CPU pointers at +0x2c8.. and the matching GPU VAs 0x48 bytes later (+0x310..); sizes are the kext's
 * constant table. +0x2a8 is the AGXAccelerator.
 *   +0x2c8 HWDATA_0 0x2850 | +0x2d0 0xc18 | +0x2d8 0x1048 | +0x2e0 0xe10 | +0x2e8 0x12728
 *   +0x2f0 0x68 | +0x2f8 0x800 | +0x300 (size computed at runtime, not dumped) | +0x308 0x88
 *
 * The output holds per-machine calibration (perf tables etc.): keep it local (results/ is git-ignored),
 * never publish it.
 */
#pragma D option quiet
/* Some descriptions may match no fbt probe (on 27.3 checkGPUProgress and isFWAwake have none): accept that. */
#pragma D option zdefs
#pragma D option bufsize=64m
#pragma D option strsize=128

BEGIN
{
	calls = 0;
	n = 0;
	t0 = 0;
	printf("agx-initdata-dump v2\n");
}

/*
 * Any method of AGXFirmware / AGXArmFirmware (this = arg0). On 27.3 only a subset has fbt probes, and
 * kickFirmware alone did not fire in 30 s, so hook them all. Sanity check before dumping: the kext writes
 * 150 (0x96) to HWDATA_0 +0x271c in initFirmwareData (27.2 and 27.3 alike).
 * Kernel pointers on M5 carry a memory tag in bits 56..63 (e.g. 0xf3fffe...), so only bits 48..55 are checked;
 * the tagged pointers are used as they are.
 */
fbt:com.apple.AGXG17X:_ZN14AGXArmFirmware*:entry,
fbt:com.apple.AGXG17X:_ZNK14AGXArmFirmware*:entry,
fbt:com.apple.AGXG17X:_ZN11AGXFirmware*:entry,
fbt:com.apple.AGXG17X:_ZNK11AGXFirmware*:entry
/n < 2 && seen[arg0] == 0 && ((arg0 >> 48) & 0xff) == 0xff &&
 ((*(uint64_t *)(arg0 + 0x2a8) >> 48) & 0xff) == 0xff &&
 ((*(uint64_t *)(arg0 + 0x2c8) >> 48) & 0xff) == 0xff &&
 *(uint32_t *)(*(uint64_t *)(arg0 + 0x2c8) + 0x271c) == 150/
{
	seen[arg0] = 1;
	n++;
	t0 = t0 ? t0 : timestamp;
	this->fw = arg0;
	this->acc = *(uint64_t *)(this->fw + 0x2a8);
	printf("FW %d %s\n", n, probefunc);
	printf("GPUVA 0x2c8 %x 0x2d0 %x 0x2d8 %x 0x2e0 %x 0x2e8 %x 0x2f0 %x 0x2f8 %x 0x300 %x 0x308 %x\n",
	    *(uint64_t *)(this->fw + 0x310), *(uint64_t *)(this->fw + 0x318), *(uint64_t *)(this->fw + 0x320),
	    *(uint64_t *)(this->fw + 0x328), *(uint64_t *)(this->fw + 0x330), *(uint64_t *)(this->fw + 0x338),
	    *(uint64_t *)(this->fw + 0x340), *(uint64_t *)(this->fw + 0x348), *(uint64_t *)(this->fw + 0x350));
	printf("ACC 0x284 %x 0x6b8 %x 0x718 %x\n", *(uint32_t *)(this->acc + 0x284),
	    *(uint64_t *)(this->acc + 0x6b8), *(uint32_t *)(this->acc + 0x718));

	printf("BEGIN fw%d_2c8 2850\n", n);
	tracemem(*(uint64_t *)(this->fw + 0x2c8), 0x2850);
	printf("END\n");
	printf("BEGIN fw%d_2d0 c18\n", n);
	tracemem(*(uint64_t *)(this->fw + 0x2d0), 0xc18);
	printf("END\n");
	printf("BEGIN fw%d_2d8 1048\n", n);
	tracemem(*(uint64_t *)(this->fw + 0x2d8), 0x1048);
	printf("END\n");
	printf("BEGIN fw%d_2e0 e10\n", n);
	tracemem(*(uint64_t *)(this->fw + 0x2e0), 0xe10);
	printf("END\n");
	printf("BEGIN fw%d_2e8 12728\n", n);
	tracemem(*(uint64_t *)(this->fw + 0x2e8), 0x12728);
	printf("END\n");
	printf("BEGIN fw%d_2f0 68\n", n);
	tracemem(*(uint64_t *)(this->fw + 0x2f0), 0x68);
	printf("END\n");
	printf("BEGIN fw%d_2f8 800\n", n);
	tracemem(*(uint64_t *)(this->fw + 0x2f8), 0x800);
	printf("END\n");
	printf("BEGIN fw%d_308 88\n", n);
	tracemem(*(uint64_t *)(this->fw + 0x308), 0x88);
	printf("END\n");
	/* v2: the firmware object itself, to find the other buffers it hands to the firmware
	 * (e.g. the one at HWD_GFX1_481 +0x11a4c) by their GPU VA and the CPU pointer next to it. */
	printf("BEGIN fw%d_obj 2000\n", n);
	tracemem(this->fw, 0x2000);
	printf("END\n");
}

fbt:com.apple.AGXG17X:_ZN14AGXArmFirmware*:entry,
fbt:com.apple.AGXG17X:_ZN11AGXFirmware*:entry
{
	calls++;
}

/* Both firmware objects (GFX, GFX1) if a second one shows up within 3 s, then stop. */
tick-1s
/t0 != 0 && (n >= 2 || timestamp - t0 > 3000000000)/
{
	printf("DONE %d\n", n);
	exit(0);
}

tick-60s
{
	printf("TIMEOUT %d, firmware-method calls seen: %d\n", n, calls);
	exit(0);
}
