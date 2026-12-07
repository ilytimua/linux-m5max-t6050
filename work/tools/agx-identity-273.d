#!/usr/sbin/dtrace -s
/*
 * agx-identity-273: how the macOS 27.3 AGXG17X work item's dispatch identity (reg 0x1A540/0x14A9/0xA351,
 * work item +0xF20/+0xF68) and sequence fields advance across consecutive command buffers.
 * One line per AGXCLChannelSKSM::submitBuffer of the target, read on return (the work item is filled then).
 *
 * Run from work/agx-macos (dtrace -c does not survive spaces in paths):
 *   sudo dtrace -s ../tools/agx-identity-273.d -c "./add64 8 1000 --hold 500" -o ../../results/agx-identity-273-a.txt
 * Output stays local (machine values): never commit or publish it.
 */
#pragma D option quiet
#pragma D option bufsize=16m
#pragma D option switchrate=50hz

BEGIN { n = 0; other = 0; printf("agx-identity v1 macOS 273 target %d\n", $target); }

fbt:com.apple.AGXG17X:_ZN16AGXCLChannelSKSM12submitBufferEP22IOGPUCommandDescriptor:entry
/pid == $target/
{ self->d = arg1; self->t = timestamp; }

fbt:com.apple.AGXG17X:_ZN16AGXCLChannelSKSM12submitBufferEP22IOGPUCommandDescriptor:entry
/pid != $target/
{ other++; }

fbt:com.apple.AGXG17X:_ZN16AGXCLChannelSKSM12submitBufferEP22IOGPUCommandDescriptor:return
/self->d/
{
    n++;
    this->w = *(uint64_t *)(self->d + 0x428);
    printf("SUB %d other %d desc100 %x desc50c %x desc510 %x desc188 %x\n", n, other,
        *(uint64_t *)(self->d + 0x100), *(uint32_t *)(self->d + 0x50c), *(uint32_t *)(self->d + 0x510),
        *(uint64_t *)(self->d + 0x188));
    printf("  wi hdr4 %x hdr10 %x f20 %x f24 %x f50 %x f54 %x f58 %x f60 %x f68 %x f70 %x\n",
        *(uint64_t *)(this->w + 0x4), *(uint64_t *)(this->w + 0x10),
        *(uint32_t *)(this->w + 0xf20), *(uint32_t *)(this->w + 0xf24), *(uint32_t *)(this->w + 0xf50),
        *(uint32_t *)(this->w + 0xf54), *(uint32_t *)(this->w + 0xf58), *(uint64_t *)(this->w + 0xf60),
        *(uint64_t *)(this->w + 0xf68), *(uint64_t *)(this->w + 0xf70));
    /* register program entries 23..30 (u32 reg, u64 value at +4; read as two u32: unaligned) */
    printf("  r23 %x=%x%08x r24 %x=%x%08x r25 %x=%x%08x\n",
        *(uint32_t *)(this->w + 0x154), *(uint32_t *)(this->w + 0x15c), *(uint32_t *)(this->w + 0x158),
        *(uint32_t *)(this->w + 0x160), *(uint32_t *)(this->w + 0x168), *(uint32_t *)(this->w + 0x164),
        *(uint32_t *)(this->w + 0x16c), *(uint32_t *)(this->w + 0x174), *(uint32_t *)(this->w + 0x170));
    printf("  r27 %x=%x%08x r28 %x=%x%08x r30 %x=%x%08x\n",
        *(uint32_t *)(this->w + 0x184), *(uint32_t *)(this->w + 0x18c), *(uint32_t *)(this->w + 0x188),
        *(uint32_t *)(this->w + 0x190), *(uint32_t *)(this->w + 0x198), *(uint32_t *)(this->w + 0x194),
        *(uint32_t *)(this->w + 0x1a8), *(uint32_t *)(this->w + 0x1b0), *(uint32_t *)(this->w + 0x1ac));
    self->d = 0;
}

tick-1s
/n >= 64/
{ exit(0); }

END { printf("DONE submits %d, other-process submits %d\n", n, other); }
