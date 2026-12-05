#!/usr/bin/env python3
"""Add an applefb= early parameter to drivers/firmware/efi/earlycon.c.

Lets earlycon=efifb draw on the m1n1/iBoot framebuffer without EFI.
Usage (from the kernel tree root): python3 applefb_earlycon.py
"""
p = "drivers/firmware/efi/earlycon.c"
s = open(p).read()
marker = "static bool __initdata fb_probed;"
add = '''/*
 * Bring-up hack for Apple Silicon boots without EFI: describe the
 * bootloader framebuffer on the command line so that earlycon=efifb can
 * draw on it. Must come before earlycon= on the command line.
 *
 *   applefb=<base>,<width>,<height>,<stride>   (32 bpp)
 */
static int __init applefb_setup(char *arg)
{
	struct screen_info *si = &sysfb_primary_display.screen;
	unsigned long long base;
	unsigned int w, h, stride;

	if (!arg || sscanf(arg, "%llx,%u,%u,%u", &base, &w, &h, &stride) != 4)
		return -EINVAL;

	si->orig_video_isVGA = VIDEO_TYPE_EFI;
	si->lfb_base = lower_32_bits(base);
	si->ext_lfb_base = upper_32_bits(base);
	si->capabilities |= VIDEO_CAPABILITY_64BIT_BASE;
	si->lfb_width = w;
	si->lfb_height = h;
	si->lfb_linelength = stride;
	si->lfb_depth = 32;
	si->lfb_size = stride * h;
	return 0;
}
early_param("applefb", applefb_setup);

'''
if "applefb_setup" in s:
    print("already patched")
else:
    assert marker in s
    s = s.replace(marker, add + marker, 1)
    open(p, "w").write(s)
    print("patched")
