# Beatrice-Kernel

`android14-6.1` (`6.1.162`) GKI patchset and config, built with AOSP Clang `r487747c` (Full LTO). Tested on Xiaomi 14T (`degas`).

- Base: `android14-6.1-2026-03` (`6.1.162`)
- Root: KSU, BakaSU, KowSU, KernelSU-Next + SuSFS v2.4.0
- Latest: `v20261122`

## Changes

- `CONFIG_HZ=500`, `-mtune=cortex-a715`, `PID_IN_CONTEXTIDR` disabled
- TEO cpuidle governor as default, `RCU_LAZY` enabled by default, wakelock GC, LZ4 hibernation compression
- CFS tuning (`min_granularity`, `wakeup_granularity`, `migration_cost`, `sched_nr_migrate=16`), `CGROUP_FAVOR_DYNMODS`
- `vmstat` interval raised to 10s on `system_power_efficient_wq`
- Proactive compaction off, `page_cluster=0`, `vfs_cache_pressure=65`
- F2FS `DEF_MIN_FSYNC_BLOCKS=20`, UTF-8 empty decomposition fix, FAT UTF-8 default
- BBRv3, PLB, TFO, CAKE qdisc, `tcp_slow_start_after_idle=0`, `tcp_notsent_lowat=131072`, WireGuard
- ARM64 CE & NEON crypto (`AES-CCM`, `SHA1`, `SHA2`, `SHA3`, `SHA512`, `GHASH`, `POLYVAL`, `NHPoly1305`)
- Unprivileged BPF disabled by default, kernel stack offset randomization enabled by default

## Scripts

```sh
./scripts/apply-patches.sh --check --kernel-dir /path/to/kernel
./scripts/apply-patches.sh --apply --kernel-dir /path/to/kernel
./scripts/build.sh --kernel-dir /path/to/kernel --clang-dir /path/to/clang --ksu-variant bakasu --ak3-dir /path/to/AnyKernel3
python3 scripts/check-defconfig.py
python3 scripts/check-patches.py
python3 scripts/diff-defconfig.py /path/to/other.config
```

## Changelog

See [commits](https://github.com/saintysai/Beatrice-Kernel/commits/main) or tag diffs like [v20261121...v20261122](https://github.com/saintysai/Beatrice-Kernel/compare/v20261121...v20261122).

## Credits

AOSP `android14-6.1`, Google BBRv3, KernelSU / BakaSU / KowSU / KernelSU-Next, simonpunk (SuSFS), osm0sis (AnyKernel3).
