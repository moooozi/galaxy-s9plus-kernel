// SPDX-License-Identifier: GPL-2.0-only
/* One-shot check of the Galaxy S9+ Secure World RNG interface. */

#include <linux/arm-smccc.h>
#include <linux/delay.h>
#include <linux/errno.h>
#include <linux/init.h>
#include <linux/module.h>
#include <linux/of.h>
#include <linux/string.h>

/* Samsung CryptoManager DTRNG calls, also used by exynos-trng.c. */
#define EXYNOS_RNG_SMC		ARM_SMCCC_CALL_VAL(ARM_SMCCC_FAST_CALL, \
						   ARM_SMCCC_SMC_32, \
						   ARM_SMCCC_OWNER_SIP, 0x1012)
#define EXYNOS_RNG_INIT		0
#define EXYNOS_RNG_EXIT		1
#define EXYNOS_RNG_GET_DATA	2
#define EXYNOS_RNG_RETRY	2
#define EXYNOS_RNG_MAX_ATTEMPTS	100

static int __init exynos9810_rng_call(unsigned long operation, const char *name)
{
	struct arm_smccc_res result;
	int attempt;
	s32 status;

	for (attempt = 0; attempt < EXYNOS_RNG_MAX_ATTEMPTS; attempt++) {
		arm_smccc_smc(EXYNOS_RNG_SMC, operation, 0, 0, 0, 0, 0, 0, &result);
		status = (s32)result.a0;
		/* GET_DATA returns the sample in a2/a3. Discard it. */
		memzero_explicit(&result, sizeof(result));
		if (status != EXYNOS_RNG_RETRY)
			break;
		if (attempt + 1 < EXYNOS_RNG_MAX_ATTEMPTS)
			usleep_range(50, 100);
	}

	if (!status)
		return 0;

	pr_err("exynos9810-rng-probe: %s returned firmware status %d\n", name, status);
	if (status == EXYNOS_RNG_RETRY)
		return -ETIMEDOUT;
	if (status == SMCCC_RET_NOT_SUPPORTED)
		return -EOPNOTSUPP;
	return -EIO;
}

static int __init exynos9810_rng_probe_init(void)
{
	int read_status, exit_status;

	if (!of_machine_is_compatible("samsung,star2lte"))
		return -ENODEV;

	read_status = exynos9810_rng_call(EXYNOS_RNG_INIT, "INIT");
	if (read_status)
		return read_status;

	read_status = exynos9810_rng_call(EXYNOS_RNG_GET_DATA, "GET_DATA");
	exit_status = exynos9810_rng_call(EXYNOS_RNG_EXIT, "EXIT");
	if (read_status || exit_status)
		return read_status ?: exit_status;

	pr_info("exynos9810-rng-probe: INIT, GET_DATA and EXIT succeeded\n");
	return 0;
}

static void __exit exynos9810_rng_probe_exit(void)
{
}

module_init(exynos9810_rng_probe_init);
module_exit(exynos9810_rng_probe_exit);

MODULE_DESCRIPTION("Galaxy S9+ Secure World RNG firmware probe");
MODULE_LICENSE("GPL");
