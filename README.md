# Beatrice-Kernel

`android14-6.1` (`6.1.162`) Universal GKI ("Cool & Stable") patchset and defconfig, built with AOSP Clang `r487747c` (Full LTO). Tested on Xiaomi 14T (`degas`).

- Base: `android14-6.1-2026-03` (`6.1.162`)
- Profile: Cool & Stable (100% GKI KMI ABI parity; see [Featherine-Kernel](https://github.com/saintysai/Featherine-Kernel) for the Full Performance counterpart)
- Root: KSU, BakaSU, KowSU, KernelSU-Next + SuSFS v2.4.0 (or stock non-root via `--ksu-variant none`)
- Latest: `v20261205`

## Changes

- Stock GKI `CONFIG_HZ=250` timer parity for prebuilt vendor modules, `-mtune=cortex-a715`, `PID_IN_CONTEXTIDR` disabled
- TEO cpuidle governor as default, `RCU_NOCB_CPU_DEFAULT_ALL` + `RCU_LAZY`, `TASKS_TRACE_RCU_READ_MB`, wakelock GC, LZ4 hibernation compression
- F2FS `DEF_MIN_FSYNC_BLOCKS=20`, FAT UTF-8 default
- CFS tuning (`min_granularity=1ms`, `sched_nr_latency=6`, `wakeup_granularity=1.5ms`, `migration_cost=0.75ms`, `sched_nr_migrate=16`), `CGROUP_FAVOR_DYNMODS`
- `vmstat` interval raised to 10s on `system_power_efficient_wq`
- Proactive compaction off, `page_cluster=0`, `vfs_cache_pressure=65`
- BBRv3 + PLB + TFO with 32-bit `tcp_rate_gen()` wrap fix, netns PLB initcall safety, uninitialized `bbr3` pointer guards, and stock `_SK_MEM_PACKETS=256`; CAKE qdisc, `tcp_slow_start_after_idle=0`, `tcp_notsent_lowat=131072`, WireGuard
- ARM64 CE & NEON crypto (`AES-CCM`, `SHA1`, `SHA2`, `SHA3`, `SHA512`, `GHASH`, `POLYVAL`, `NHPoly1305`)
- Unprivileged BPF disabled by default, kernel stack offset randomization enabled by default

## Patches

| # | Patch | Scope |
| - | - | - |
| `0001` | `0001-arm64-Makefile-tune-for-cortex-a715.patch` | `-mtune=cortex-a715` tuning |
| `0002` | `0002-sched-fair-tune-granularity-and-migration-cost.patch` | CFS granularity, `sched_nr_latency=6`, migration cost |
| `0003` | `0003-mm-swap-set-page_cluster-to-0.patch` | Disable swap readahead (`page_cluster=0`) |
| `0004` | `0004-fs-dcache-set-vfs_cache_pressure-to-65.patch` | Lower VFS dentry/inode cache pressure to 65 |
| `0005` | `0005-f2fs-raise-DEF_MIN_FSYNC_BLOCKS-to-20.patch` | Raise F2FS `DEF_MIN_FSYNC_BLOCKS` to 20 |
| `0006` | `0006-irq-cpuhotplug-downgrade-affinity-warning-to-debug.patch` | Downgrade CPU hotplug IRQ affinity warning to debug |
| `0007` | `0007-tools-libbpf-const-qualify-next_path.patch` | `const`-qualify `next_path` in libbpf |
| `0008` | `0008-net-ipv4-bbr3-plb-tfo.patch` | BBRv3, PLB netns/init safety, `tcp_rate_gen` 32-bit wrap fix, TFO |
| `0009` | `0009-ksu-susfs-v2.4.0.patch` | SuSFS v2.4.0 kernel hooks |
| `0010` | `0010-ksu-multi-manager-nopreinit.patch` | KernelSU multi-manager & preinit stub |
| `0011` | `0011-cpuidle-teo-prefer-TEO-governor-by-default.patch` | Prefer TEO cpuidle governor by default |
| `0012` | `0012-mm-vmstat-tune-stat-interval-and-use-power-efficient-wq.patch` | 10s vmstat interval on `system_power_efficient_wq` |
| `0013` | `0013-mm-compaction-disable-proactive-compaction.patch` | Disable proactive memory compaction |
| `0014` | `0014-sched-core-set-sched-nr-migrate-to-16.patch` | Set `sysctl_sched_nr_migrate` to 16 |
| `0015` | `0015-net-ipv4-tune-tcp-slow-start-and-notsent-lowat.patch` | `tcp_slow_start_after_idle=0` and `tcp_notsent_lowat=131072` |

## Scripts

```sh
./scripts/apply-patches.sh --check --kernel-dir /path/to/kernel
./scripts/apply-patches.sh --apply --kernel-dir /path/to/kernel
./scripts/apply-patches.sh --apply --no-ksu --kernel-dir /path/to/kernel
./scripts/build.sh --kernel-dir /path/to/kernel --clang-dir /path/to/clang --ksu-variant bakasu --ak3-dir /path/to/AnyKernel3
python3 scripts/check-defconfig.py
python3 scripts/check-patches.py
python3 scripts/diff-defconfig.py --only-shared /path/to/other.config
```

## Changelog

See [commits](https://github.com/saintysai/Beatrice-Kernel/commits/main) or tag diffs like [v20261122...v20261205](https://github.com/saintysai/Beatrice-Kernel/compare/v20261122...v20261205).

## Credits

AOSP `android14-6.1`, Google BBRv3, KernelSU / BakaSU / KowSU / KernelSU-Next, simonpunk (SuSFS), osm0sis (AnyKernel3).
