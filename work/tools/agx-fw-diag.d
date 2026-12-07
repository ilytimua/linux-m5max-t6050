#!/usr/sbin/dtrace -s
/*
 * Diagnostic for agx-initdata-dump.d: for the first 12 distinct `this` pointers seen in AGXFirmware /
 * AGXArmFirmware methods, print the method, the object, and the fields the dump script relies on
 * (+0x2a8 accelerator, +0x2c8 HWDATA_0 CPU pointer, +0x310 its GPU VA, HWDATA_0 +0x2718/+0x271c/+0x2720).
 * Pointers are kernel addresses of this boot only; nothing here is calibration.
 *   sudo dtrace -s work/tools/agx-fw-diag.d
 */
#pragma D option quiet
#pragma D option zdefs

BEGIN { k = 0; printf("agx-fw-diag v1\n"); }

fbt:com.apple.AGXG17X:_ZN14AGXArmFirmware*:entry,
fbt:com.apple.AGXG17X:_ZNK14AGXArmFirmware*:entry,
fbt:com.apple.AGXG17X:_ZN11AGXFirmware*:entry,
fbt:com.apple.AGXG17X:_ZNK11AGXFirmware*:entry
/k < 12 && seen[arg0] == 0/
{
	seen[arg0] = 1;
	k++;
	this->ok = ((arg0 >> 48) & 0xff) == 0xff;
	this->acc = this->ok ? *(uint64_t *)(arg0 + 0x2a8) : 0;
	this->b0 = this->ok ? *(uint64_t *)(arg0 + 0x2c8) : 0;
	this->okb = ((this->b0 >> 48) & 0xff) == 0xff;
	printf("%2d %s\n   this=%x acc=%x b0=%x b0gpu=%x\n", k, probefunc, arg0, this->acc, this->b0,
	    this->ok ? *(uint64_t *)(arg0 + 0x310) : 0);
	printf("   b0+0x2718=%x +0x271c=%x +0x2720=%x +0x2730=%x\n",
	    this->okb ? *(uint32_t *)(this->b0 + 0x2718) : 0xdead, this->okb ? *(uint32_t *)(this->b0 + 0x271c) : 0xdead,
	    this->okb ? *(uint32_t *)(this->b0 + 0x2720) : 0xdead, this->okb ? *(uint32_t *)(this->b0 + 0x2730) : 0xdead);
}

tick-5s { printf("seen %d objects\n", k); exit(0); }
