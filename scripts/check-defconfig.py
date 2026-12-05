#!/usr/bin/env python3
import argparse
from pathlib import Path
import re
import sys

SET_RE = re.compile(r"^(CONFIG_[A-Za-z0-9_]+)=(.+)$")
UNSET_RE = re.compile(r"^# (CONFIG_[A-Za-z0-9_]+) is not set$")
SUSPECT_COMMENT_RE = re.compile(r"^#\s*CONFIG_[A-Za-z0-9_]+")
VALUE_RE = re.compile(r'^(?:y|m|-?\d+|0x[0-9a-fA-F]+|"(?:[^"\\]|\\.)*")$')
LOCALVER_RE = re.compile(r'^"-Beatrice-Kernel-(\d{8})"$')
AK3_VER_RE = re.compile(r"v(\d{8})")
README_LATEST_RE = re.compile(r"Latest:\s+`?v(\d{8})`?")

REQUIRED_VALUES = {
    "CONFIG_ARM64": "y",
    "CONFIG_64BIT": "y",
    "CONFIG_SMP": "y",
    "CONFIG_PREEMPT": "y",
    "CONFIG_NO_HZ_IDLE": "y",
    "CONFIG_HZ_250": "y",
    "CONFIG_HZ": "250",
    "CONFIG_LTO_CLANG_FULL": "y",
    "CONFIG_CFI_CLANG": "y",
    "CONFIG_SHADOW_CALL_STACK": "y",
    "CONFIG_RELR": "y",
    "CONFIG_MODVERSIONS": "y",
    "CONFIG_KASAN": "y",
    "CONFIG_KASAN_HW_TAGS": "y",
    "CONFIG_SLUB_DEBUG": "y",
    "CONFIG_DEBUG_INFO_BTF": "y",
    "CONFIG_DEBUG_INFO_BTF_MODULES": "y",
    "CONFIG_MODULE_ALLOW_BTF_MISMATCH": "y",
    "CONFIG_ANDROID_KABI_RESERVE": "y",
    "CONFIG_ANDROID_VENDOR_HOOKS": "y",
    "CONFIG_ANDROID_VENDOR_OEM_DATA": "y",
    "CONFIG_TRANSPARENT_HUGEPAGE": "y",
    "CONFIG_ARM64_SVE": "y",
    "CONFIG_ZRAM": "m",
    "CONFIG_SCHEDSTATS": "y",
    "CONFIG_SCHED_INFO": "y",
    "CONFIG_MEMCG": "y",
    "CONFIG_PER_VMA_LOCK": "y",
    "CONFIG_BPF_SYSCALL": "y",
    "CONFIG_BPF_JIT_ALWAYS_ON": "y",
    "CONFIG_BPF_UNPRIV_DEFAULT_OFF": "y",
    "CONFIG_SECURITY_SELINUX": "y",
    "CONFIG_KUNIT": "y",
    "CONFIG_CPU_IDLE_GOV_TEO": "y",
    "CONFIG_WQ_POWER_EFFICIENT_DEFAULT": "y",
    "CONFIG_PM_WAKELOCKS_GC": "y",
    "CONFIG_HIBERNATION_COMP_LZ4": "y",
    "CONFIG_HIBERNATION_DEF_COMP": '"lz4"',
    "CONFIG_RCU_LAZY": "y",
    "CONFIG_RCU_NOCB_CPU": "y",
    "CONFIG_RCU_NOCB_CPU_DEFAULT_ALL": "y",
    "CONFIG_TASKS_TRACE_RCU_READ_MB": "y",
    "CONFIG_CGROUP_FAVOR_DYNMODS": "y",
    "CONFIG_RANDOMIZE_KSTACK_OFFSET_DEFAULT": "y",
    "CONFIG_LRU_GEN": "y",
    "CONFIG_LRU_GEN_ENABLED": "y",
    "CONFIG_TCP_CONG_BBR": "y",
    "CONFIG_TCP_CONG_BBR3": "y",
    "CONFIG_DEFAULT_BBR3": "y",
    "CONFIG_DEFAULT_TCP_CONG": '"bbr3"',
    "CONFIG_NET_SCH_DEFAULT": "y",
    "CONFIG_NET_SCH_FQ": "y",
    "CONFIG_NET_SCH_FQ_CODEL": "y",
    "CONFIG_NET_SCH_CAKE": "y",
    "CONFIG_DEFAULT_FQ": "y",
    "CONFIG_DEFAULT_NET_SCH": '"fq"',
    "CONFIG_WIREGUARD": "y",
    "CONFIG_F2FS_FS": "y",
    "CONFIG_F2FS_FS_COMPRESSION": "y",
    "CONFIG_F2FS_FS_LZ4": "y",
    "CONFIG_F2FS_FS_ZSTD": "y",
    "CONFIG_FAT_DEFAULT_UTF8": "y",
    "CONFIG_EROFS_FS": "y",
    "CONFIG_EROFS_FS_ZIP": "y",
    "CONFIG_EROFS_FS_ZIP_LZMA": "y",
    "CONFIG_CRYPTO_AES_ARM64_CE": "y",
    "CONFIG_CRYPTO_AES_ARM64_CE_BLK": "y",
    "CONFIG_CRYPTO_AES_ARM64_CE_CCM": "y",
    "CONFIG_CRYPTO_GHASH_ARM64_CE": "y",
    "CONFIG_CRYPTO_POLYVAL_ARM64_CE": "y",
    "CONFIG_CRYPTO_CHACHA20_NEON": "y",
    "CONFIG_CRYPTO_POLY1305_NEON": "y",
    "CONFIG_CRYPTO_NHPOLY1305_NEON": "y",
    "CONFIG_CRYPTO_SHA1_ARM64_CE": "y",
    "CONFIG_CRYPTO_SHA2_ARM64_CE": "y",
    "CONFIG_CRYPTO_SHA512_ARM64_CE": "y",
    "CONFIG_CRYPTO_SHA3": "y",
    "CONFIG_CRYPTO_SHA3_ARM64": "y",
    "CONFIG_KSU": "y",
    "CONFIG_KSU_MULTI_MANAGER_SUPPORT": "y",
    "CONFIG_KSU_SUSFS": "y",
    "CONFIG_KSU_SUSFS_PRIORITY_UID_FILTER": "y",
}

FORBIDDEN_ENABLED = (
    "CONFIG_HZ_500",
    "CONFIG_HZ_1000",
    "CONFIG_RCU_LAZY_DEFAULT_OFF",
    "CONFIG_RCU_NOCB_CPU_CB_BOOST",
    "CONFIG_PID_IN_CONTEXTIDR",
    "CONFIG_HIBERNATION_COMP_LZO",
    "CONFIG_SLAB_MERGE_DEFAULT",
    "CONFIG_BLK_WBT",
    "CONFIG_TRIM_UNUSED_KSYMS",
    "CONFIG_MODULE_SIG_PROTECT",
    "CONFIG_MODULE_SIG_FORCE",
    "CONFIG_NO_HZ_FULL",
    "CONFIG_PREEMPT_RT",
    "CONFIG_SCHED_AUTOGROUP",
    "CONFIG_SLUB_STATS",
    "CONFIG_LRU_GEN_STATS",
    "CONFIG_DEBUG_PREEMPT",
    "CONFIG_DEBUG_SPINLOCK",
    "CONFIG_DEBUG_MUTEXES",
    "CONFIG_PROVE_LOCKING",
    "CONFIG_KASAN_GENERIC",
    "CONFIG_KASAN_SW_TAGS",
    "CONFIG_LOCALVERSION_AUTO",
    "CONFIG_KSU_DEBUG",
    "CONFIG_KSU_SUSFS_ENABLE_LOG",
)

CHOICE_GROUPS = (
    ("HZ", ("CONFIG_HZ_100", "CONFIG_HZ_250", "CONFIG_HZ_300", "CONFIG_HZ_1000")),
    ("LTO", ("CONFIG_LTO_NONE", "CONFIG_LTO_CLANG_FULL", "CONFIG_LTO_CLANG_THIN")),
    (
        "DEFAULT_TCP_CONG",
        (
            "CONFIG_DEFAULT_BIC",
            "CONFIG_DEFAULT_CUBIC",
            "CONFIG_DEFAULT_HTCP",
            "CONFIG_DEFAULT_HYBLA",
            "CONFIG_DEFAULT_VEGAS",
            "CONFIG_DEFAULT_VENO",
            "CONFIG_DEFAULT_WESTWOOD",
            "CONFIG_DEFAULT_DCTCP",
            "CONFIG_DEFAULT_CDG",
            "CONFIG_DEFAULT_BBR",
            "CONFIG_DEFAULT_BBR3",
            "CONFIG_DEFAULT_RENO",
        ),
    ),
    ("HIBERNATION_COMP", ("CONFIG_HIBERNATION_COMP_LZO", "CONFIG_HIBERNATION_COMP_LZ4")),
)


def parse_defconfig(path):
    symbols = {}
    errors = []
    text = Path(path).read_text(encoding="utf-8")
    for lineno, raw in enumerate(text.splitlines(), 1):
        if raw != raw.rstrip(" \t"):
            errors.append(f"{path}:{lineno}: trailing whitespace")
        line = raw.rstrip("\r\n")
        if line == "" or line == "#":
            continue
        m_set = SET_RE.match(line)
        if m_set:
            key, val = m_set.group(1), m_set.group(2)
            if not VALUE_RE.match(val):
                errors.append(f"{path}:{lineno}: invalid value for {key}: {val!r}")
                continue
            if key in symbols:
                prev_line, prev_val = symbols[key]
                kind = "conflicting" if prev_val != val else "duplicate"
                errors.append(
                    f"{path}:{lineno}: {kind} definition of {key} (previous at line {prev_line})"
                )
                continue
            symbols[key] = (lineno, val)
            continue
        m_unset = UNSET_RE.match(line)
        if m_unset:
            key = m_unset.group(1)
            if key in symbols:
                prev_line, prev_val = symbols[key]
                kind = "conflicting" if prev_val is not None else "duplicate"
                errors.append(
                    f"{path}:{lineno}: {kind} definition of {key} (previous at line {prev_line})"
                )
                continue
            symbols[key] = (lineno, None)
            continue
        if SUSPECT_COMMENT_RE.match(line):
            errors.append(f"{path}:{lineno}: malformed commented CONFIG line: {line!r}")
            continue
        if line.startswith("# "):
            continue
        errors.append(f"{path}:{lineno}: invalid defconfig syntax: {line!r}")
    return symbols, errors


def check_localversion(symbols, path):
    entry = symbols.get("CONFIG_LOCALVERSION")
    if entry is None or entry[1] is None:
        return None, [f"{path}: missing CONFIG_LOCALVERSION"]
    lineno, localver = entry
    if re.search(r"\s", localver):
        return None, [f"{path}:{lineno}: CONFIG_LOCALVERSION must not contain whitespace: {localver}"]
    m_lv = LOCALVER_RE.match(localver)
    if not m_lv:
        return None, [f"{path}:{lineno}: unexpected CONFIG_LOCALVERSION format: {localver}"]
    return m_lv.group(1), []


def check_anykernel_version(symbols, anykernel_path):
    expected, lv_errors = check_localversion(symbols, anykernel_path)
    if expected is None:
        return lv_errors
    errors = []
    ak_text = Path(anykernel_path).read_text(encoding="utf-8")
    found = set(AK3_VER_RE.findall(ak_text))
    if not found:
        errors.append(f"{anykernel_path}: no version tag found")
    elif found != {expected}:
        errors.append(
            f"{anykernel_path}: version mismatch with CONFIG_LOCALVERSION ({expected}): found {sorted(found)}"
        )
    return errors


def check_readme_version(symbols, readme_path):
    expected, lv_errors = check_localversion(symbols, readme_path)
    if expected is None:
        return lv_errors
    errors = []
    readme_text = Path(readme_path).read_text(encoding="utf-8")
    found = set(README_LATEST_RE.findall(readme_text))
    if not found:
        errors.append(f"{readme_path}: no Latest: vYYYYMMDD version tag found")
    elif found != {expected}:
        errors.append(
            f"{readme_path}: Latest version mismatch with CONFIG_LOCALVERSION ({expected}): found {sorted(found)}"
        )
    return errors


def validate_defconfig(path, anykernel_path=None, readme_path=None):
    symbols, errors = parse_defconfig(path)
    _, lv_errors = check_localversion(symbols, path)
    errors.extend(lv_errors)
    for key, expected in REQUIRED_VALUES.items():
        if key not in symbols:
            errors.append(f"{path}: missing required symbol {key}={expected}")
        elif symbols[key][1] != expected:
            errors.append(
                f"{path}:{symbols[key][0]}: expected {key}={expected}, got {symbols[key][1]!r}"
            )
    for key in FORBIDDEN_ENABLED:
        if key in symbols and symbols[key][1] is not None:
            errors.append(
                f"{path}:{symbols[key][0]}: {key} must be unset, got {symbols[key][1]!r}"
            )
    for group_name, keys in CHOICE_GROUPS:
        enabled = [k for k in keys if k in symbols and symbols[k][1] == "y"]
        if len(enabled) != 1:
            errors.append(
                f"{path}: choice group {group_name} must have exactly 1 enabled option, got {enabled}"
            )
    if symbols.get("CONFIG_HZ_250", (0, None))[1] == "y":
        if symbols.get("CONFIG_HZ", (0, None))[1] != "250":
            errors.append(f"{path}: CONFIG_HZ_250=y requires CONFIG_HZ=250")
    if symbols.get("CONFIG_CRYPTO_SHA3_ARM64", (0, None))[1] == "y":
        if symbols.get("CONFIG_CRYPTO_SHA3", (0, None))[1] != "y":
            errors.append(f"{path}: CONFIG_CRYPTO_SHA3_ARM64=y requires CONFIG_CRYPTO_SHA3=y")
    if symbols.get("CONFIG_CRYPTO_NHPOLY1305_NEON", (0, None))[1] == "y":
        if symbols.get("CONFIG_CRYPTO_NHPOLY1305", (0, None))[1] != "y":
            errors.append(
                f"{path}: CONFIG_CRYPTO_NHPOLY1305_NEON=y requires CONFIG_CRYPTO_NHPOLY1305=y"
            )
        if symbols.get("CONFIG_KERNEL_MODE_NEON", (0, None))[1] != "y":
            errors.append(
                f"{path}: CONFIG_CRYPTO_NHPOLY1305_NEON=y requires CONFIG_KERNEL_MODE_NEON=y"
            )
    if not lv_errors:
        if anykernel_path is not None:
            errors.extend(check_anykernel_version(symbols, anykernel_path))
        if readme_path is not None:
            errors.extend(check_readme_version(symbols, readme_path))
    return symbols, errors


def main(argv=None):
    repo_dir = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description="Validate Beatrice-Kernel defconfig.")
    parser.add_argument(
        "--config",
        type=Path,
        default=repo_dir / "config" / "beatrice_defconfig",
        help="Path to defconfig file",
    )
    parser.add_argument(
        "--anykernel",
        type=Path,
        default=None,
        help="Optional path to anykernel.sh for version consistency check",
    )
    parser.add_argument(
        "--skip-anykernel",
        action="store_true",
        help="Skip anykernel.sh version consistency check",
    )
    parser.add_argument(
        "--readme",
        type=Path,
        default=None,
        help="Optional path to README.md for Latest version consistency check",
    )
    parser.add_argument(
        "--skip-readme",
        action="store_true",
        help="Skip README.md version consistency check",
    )
    args = parser.parse_args(argv)

    is_default_cfg = args.config.resolve() == (repo_dir / "config" / "beatrice_defconfig").resolve()

    ak_path = args.anykernel
    if ak_path is None and not args.skip_anykernel:
        default_ak = repo_dir / "anykernel.sh"
        if default_ak.is_file() and is_default_cfg:
            ak_path = default_ak

    readme_path = args.readme
    if readme_path is None and not args.skip_readme:
        default_readme = repo_dir / "README.md"
        if default_readme.is_file() and is_default_cfg:
            readme_path = default_readme

    symbols, errors = validate_defconfig(
        args.config,
        anykernel_path=ak_path,
        readme_path=readme_path,
    )
    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1
    print(f"OK: {args.config} ({len(symbols)} symbols validated, 0 errors)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
