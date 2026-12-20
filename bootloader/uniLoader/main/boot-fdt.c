// SPDX-License-Identifier: GPL-2.0-only
/*
 * Copyright (c) 2026, Igor Belwon <igor.belwon@mentallysanemainliners.org>
 */

#include <drivers/ramdisk-handler.h>
#include <lib/debug.h>
#include <lib/libfdt/libfdt.h>

unsigned long s9plus_boot_fdt_address;

static char fdt_buf[CONFIG_FDT_BUF_SIZE];

#ifdef CONFIG_EXYNOS9810_KASLR_SEED
/* Samsung CryptoManager DTRNG uses the SMC32 SiP interface. */
#define DTRNG_SMC	0x82001012UL
#define DTRNG_INIT	0
#define DTRNG_EXIT	1
#define DTRNG_GET_DATA	2
#define DTRNG_RETRY	2

static int dtrng_call(unsigned long operation, uint64_t *seed)
{
	unsigned int attempt;
	int status;

	for (attempt = 0; attempt < 100; attempt++) {
		register unsigned long x0 __asm__("x0") = DTRNG_SMC;
		register unsigned long x1 __asm__("x1") = operation;
		register unsigned long x2 __asm__("x2") = 0;
		register unsigned long x3 __asm__("x3") = 0;
		register unsigned long x4 __asm__("x4") = 0;
		register unsigned long x5 __asm__("x5") = 0;
		register unsigned long x6 __asm__("x6") = 0;
		register unsigned long x7 __asm__("x7") = 0;

		__asm__ volatile("smc #0"
				 : "+r" (x0), "+r" (x1), "+r" (x2), "+r" (x3)
				 : "r" (x4), "r" (x5), "r" (x6), "r" (x7)
				 : "memory");
		status = (int32_t)x0;
		if (status != DTRNG_RETRY) {
			if (!status && seed)
				*seed = ((uint64_t)(uint32_t)x2 << 32) | (uint32_t)x3;
			return status;
		}
	}
	return DTRNG_RETRY;
}

static void add_kaslr_seed(void *fdt, int chosen)
{
	uint64_t seed = 0;
	int ret, close_status;

	ret = dtrng_call(DTRNG_INIT, NULL);
	if (ret) {
		printk(KERN_ERR, "S9P DTRNG init failed: %d\n", ret);
		return;
	}

	ret = dtrng_call(DTRNG_GET_DATA, &seed);
	close_status = dtrng_call(DTRNG_EXIT, NULL);
	if (ret || close_status)
		printk(KERN_ERR, "S9P DTRNG read/exit status: %d/%d\n", ret, close_status);
	else if (!seed)
		printk(KERN_ERR, "S9P DTRNG returned a zero KASLR seed\n");
	else {
		ret = fdt_setprop_u64(fdt, chosen, "kaslr-seed", seed);
		if (ret)
			printk(KERN_ERR, "S9P failed to set KASLR seed: %d\n", ret);
	}
	/* Keep only the copy Linux will consume from the device tree. */
	seed = 0;
	__asm__ volatile("" : "+m" (seed));
}
#endif

void patch_dtb(void** dt)
{
	int ret;

	ret = ramdisk_handler_patch_dtb(*dt, &fdt_buf, sizeof(fdt_buf));
	if (ret != 0)
		printk(KERN_ERR, "failed to patch dtb\n");
	else {
#ifdef CONFIG_EXYNOS_9810
		int node = fdt_path_offset(&fdt_buf, "/chosen");
		ret = fdt_setprop_u64(&fdt_buf, node, "s9plus,sboot-fdt-address",
				     s9plus_boot_fdt_address);
		if (ret) printk(KERN_ERR, "S9P failed to save boot address: %d\n", ret);
#ifdef CONFIG_EXYNOS9810_KASLR_SEED
		if (node >= 0)
			add_kaslr_seed(&fdt_buf, node);
#endif
#endif
		*dt = &fdt_buf;
	}
}
