#!/usr/bin/env python3
import argparse
import json
from pathlib import Path
import re
import sys

SET_RE = re.compile(r"^(CONFIG_[A-Za-z0-9_]+)=(.+)$")
UNSET_RE = re.compile(r"^# (CONFIG_[A-Za-z0-9_]+) is not set$")


def parse_config(path):
    symbols = {}
    text = Path(path).read_text(encoding="utf-8")
    for raw in text.splitlines():
        line = raw.rstrip("\r\n")
        m_set = SET_RE.match(line)
        if m_set:
            symbols[m_set.group(1)] = m_set.group(2)
            continue
        m_unset = UNSET_RE.match(line)
        if m_unset:
            symbols[m_unset.group(1)] = None
    return symbols


def format_value(val):
    return "n" if val is None else val


def diff_configs(base_symbols, target_symbols, pattern=None, only_shared=False):
    regex = re.compile(pattern) if pattern else None
    added = {}
    removed = {}
    changed = {}

    if only_shared:
        all_keys = sorted(set(base_symbols.keys()) & set(target_symbols.keys()))
    else:
        all_keys = sorted(set(base_symbols.keys()) | set(target_symbols.keys()))
    for key in all_keys:
        if regex and not regex.search(key):
            continue
        in_base = key in base_symbols
        in_target = key in target_symbols
        if not in_base and in_target:
            added[key] = target_symbols[key]
        elif in_base and not in_target:
            removed[key] = base_symbols[key]
        elif base_symbols[key] != target_symbols[key]:
            changed[key] = (base_symbols[key], target_symbols[key])

    return {
        "added": added,
        "removed": removed,
        "changed": changed,
    }


def format_diff(result):
    lines = []
    added = result["added"]
    removed = result["removed"]
    changed = result["changed"]

    if added:
        lines.append(f"Added ({len(added)}):")
        for key, val in added.items():
            lines.append(f"  + {key}={format_value(val)}")
    if removed:
        lines.append(f"Removed ({len(removed)}):")
        for key, val in removed.items():
            lines.append(f"  - {key}={format_value(val)}")
    if changed:
        lines.append(f"Changed ({len(changed)}):")
        for key, (old_val, new_val) in changed.items():
            lines.append(f"  ~ {key}: {format_value(old_val)} -> {format_value(new_val)}")
    if not lines:
        lines.append("No differences found.")
    else:
        lines.append(
            f"Summary: {len(added)} added, {len(removed)} removed, {len(changed)} changed"
        )
    return "\n".join(lines)


def main(argv=None):
    repo_dir = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(
        description="Compare Beatrice-Kernel defconfig against another kernel config."
    )
    parser.add_argument(
        "target",
        type=Path,
        help="Target .config or defconfig file to compare against",
    )
    parser.add_argument(
        "--base",
        type=Path,
        default=repo_dir / "config" / "beatrice_defconfig",
        help="Base defconfig file (default: config/beatrice_defconfig)",
    )
    parser.add_argument(
        "--filter",
        dest="pattern",
        default=None,
        help="Optional regex to filter CONFIG_ symbol names",
    )
    parser.add_argument(
        "--only-shared",
        action="store_true",
        help="Compare only symbols present in both base and target configs",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON output",
    )
    parser.add_argument(
        "--exit-code",
        action="store_true",
        help="Exit with status 1 if any differences are found",
    )
    args = parser.parse_args(argv)

    base_syms = parse_config(args.base)
    target_syms = parse_config(args.target)
    result = diff_configs(
        base_syms,
        target_syms,
        pattern=args.pattern,
        only_shared=args.only_shared,
    )

    if args.json:
        payload = {
            "added": {k: format_value(v) for k, v in result["added"].items()},
            "removed": {k: format_value(v) for k, v in result["removed"].items()},
            "changed": {
                k: {"base": format_value(o), "target": format_value(n)}
                for k, (o, n) in result["changed"].items()
            },
        }
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(format_diff(result))

    has_diff = bool(result["added"] or result["removed"] or result["changed"])
    if args.exit_code and has_diff:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
