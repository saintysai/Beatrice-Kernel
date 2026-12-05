#!/usr/bin/env python3
import argparse
from pathlib import Path
import re
import sys

PATCH_NAME_RE = re.compile(r"^(\d{4})-[A-Za-z0-9._-]+\.patch$")
HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)$")
PP_IF_RE = re.compile(r"^#\s*(?:if|ifdef|ifndef)\b")
PP_ENDIF_RE = re.compile(r"^#\s*endif\b")
INCLUDE_RE = re.compile(r'^\s*#\s*include\s+([<"][^>"]+[>"])')
STRUCT_OPEN_RE = re.compile(r"^\s*(?:typedef\s+)?struct(?:\s+[A-Za-z_][A-Za-z0-9_]*)?\s*\{")
STRUCT_HEAD_RE = re.compile(r"^\s*(?:typedef\s+)?struct\s+[A-Za-z_][A-Za-z0-9_]*\s*$")
GENKSYMS_PP_RE = re.compile(r"^\s*#\s*(?:if|ifdef|ifndef)\b.*\b__GENKSYMS__\b")
KABI_USE_RE = re.compile(r"\bANDROID_KABI_USE\b")

OVERLAY_SPECS = {
    "net/tcp_bbr3.c": {
        "includes": ("<net/tcp.h>",),
        "guard": None,
    },
    "net/tcp_plb.c": {
        "includes": ("<net/tcp.h>",),
        "guard": None,
    },
    "susfs/susfs.c": {
        "includes": ("<linux/susfs.h>",),
        "guard": None,
    },
    "susfs/susfs.h": {
        "includes": ("<linux/susfs_def.h>",),
        "guard": "KSU_SUSFS_H",
    },
    "susfs/susfs_def.h": {
        "includes": (),
        "guard": "KSU_SUSFS_DEF_H",
    },
}

PATCH_WIRING_CHECKS = {
    "0008-net-ipv4-bbr3-plb-tfo.patch": ("tcp_bbr3.o", "tcp_plb.o"),
    "0009-ksu-susfs-v2.4.0.patch": ("susfs.o",),
}


def strip_c_comments(text, strip_literals=False):
    out = []
    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        if c == "/" and i + 1 < n and text[i + 1] == "/":
            i += 2
            while i < n and text[i] != "\n":
                i += 1
        elif c == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                if text[i] == "\n":
                    out.append("\n")
                i += 1
            if i + 1 >= n:
                return None, "unterminated block comment"
            i += 2
        elif c in ('"', "'"):
            quote = c
            if strip_literals:
                out.append(" ")
            else:
                out.append(c)
            i += 1
            while i < n and text[i] != quote:
                if text[i] == "\\" and i + 1 < n:
                    if not strip_literals:
                        out.append(text[i])
                        out.append(text[i + 1])
                    elif text[i + 1] == "\n":
                        out.append("\n")
                    i += 2
                else:
                    if text[i] == "\n":
                        return None, f"unterminated literal {quote}"
                    if not strip_literals:
                        out.append(text[i])
                    i += 1
            if i >= n:
                return None, f"unterminated literal {quote}"
            if not strip_literals:
                out.append(quote)
            i += 1
        else:
            out.append(c)
            i += 1
    return "".join(out), None


def strip_c_comments_and_literals(text):
    return strip_c_comments(text, strip_literals=True)


def strip_line_comments(line, in_block_comment):
    out = []
    i = 0
    n = len(line)
    while i < n:
        if in_block_comment:
            if line[i] == "*" and i + 1 < n and line[i + 1] == "/":
                in_block_comment = False
                i += 2
            else:
                i += 1
        elif line[i] == "/" and i + 1 < n and line[i + 1] == "/":
            break
        elif line[i] == "/" and i + 1 < n and line[i + 1] == "*":
            in_block_comment = True
            i += 2
        elif line[i] in ('"', "'"):
            quote = line[i]
            out.append(quote)
            i += 1
            while i < n and line[i] != quote:
                if line[i] == "\\" and i + 1 < n:
                    i += 2
                else:
                    i += 1
            if i < n:
                out.append(quote)
                i += 1
        else:
            out.append(line[i])
            i += 1
    return "".join(out), in_block_comment


def check_kmi_header_hunk(path, rel_file, hunk_ctx, hunk_lines):
    errors = []
    existing_struct_depth = 0
    ctx_clean, _ = strip_line_comments(hunk_ctx, False)
    if STRUCT_OPEN_RE.match(ctx_clean) and "(" not in ctx_clean.split("{", 1)[0]:
        net = ctx_clean.count("{") - ctx_clean.count("}")
        if net > 0:
            existing_struct_depth = net

    pp_stack = []
    pending_struct_ctx = False
    kabi_paren_depth = 0
    in_block_comment = False

    for lineno, hline in hunk_lines:
        if hline.startswith("-") or hline.startswith("\\"):
            continue
        is_add = hline.startswith("+")
        code = hline[1:] if hline else ""
        clean_code, in_block_comment = strip_line_comments(code, in_block_comment)
        stripped = clean_code.strip()

        if PP_IF_RE.match(stripped):
            pp_stack.append(bool(GENKSYMS_PP_RE.match(stripped)))
            continue
        if PP_ENDIF_RE.match(stripped):
            if pp_stack:
                pp_stack.pop()
            continue
        if stripped.startswith("#"):
            continue

        if not is_add:
            if existing_struct_depth == 0:
                if pending_struct_ctx and stripped.startswith("{"):
                    net = stripped.count("{") - stripped.count("}")
                    if net > 0:
                        existing_struct_depth = net
                    pending_struct_ctx = False
                else:
                    pending_struct_ctx = bool(STRUCT_HEAD_RE.match(stripped))
                    if STRUCT_OPEN_RE.match(stripped) and "(" not in stripped.split("{", 1)[0]:
                        net = stripped.count("{") - stripped.count("}")
                        if net > 0:
                            existing_struct_depth = net
            else:
                existing_struct_depth = max(
                    0,
                    existing_struct_depth + stripped.count("{") - stripped.count("}"),
                )
            continue

        if existing_struct_depth == 0:
            continue

        if not stripped:
            continue

        if stripped in ("}", "};"):
            existing_struct_depth = max(0, existing_struct_depth - stripped.count("}"))
            continue

        guarded_by_kabi = False
        if KABI_USE_RE.search(stripped) or kabi_paren_depth > 0:
            kabi_paren_depth = max(0, kabi_paren_depth + stripped.count("(") - stripped.count(")"))
            guarded_by_kabi = True

        if not any(pp_stack) and not guarded_by_kabi:
            errors.append(
                f"{path}:{lineno}: unguarded struct modification in exported header {rel_file} "
                f"(requires __GENKSYMS__ guard or ANDROID_KABI_USE)"
            )

        existing_struct_depth = max(
            0,
            existing_struct_depth + stripped.count("{") - stripped.count("}"),
        )

    return errors


def validate_patch_file(path):
    errors = []
    text = Path(path).read_text(encoding="utf-8")
    lines = text.splitlines()
    if not lines:
        return [f"{path}: empty patch file"]

    file_headers = 0
    hunk_count = 0
    has_active_file = False
    current_rel_file = ""
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        if line.startswith("diff --git "):
            has_active_file = False
            current_rel_file = ""
            i += 1
            continue
        if line.startswith("--- "):
            if i + 1 >= n or not lines[i + 1].startswith("+++ "):
                errors.append(f"{path}:{i + 1}: '--- ' header not followed by '+++ '")
                i += 1
                continue
            plus_target = lines[i + 1][4:].split("\t", 1)[0].strip()
            if plus_target.startswith("b/"):
                plus_target = plus_target[2:]
            current_rel_file = plus_target
            file_headers += 1
            has_active_file = True
            i += 2
            continue
        m_hunk = HUNK_RE.match(line)
        if m_hunk:
            if not has_active_file:
                errors.append(f"{path}:{i + 1}: hunk header without preceding ---/+++ pair")
            hunk_start = i + 1
            old_expected = int(m_hunk.group(2)) if m_hunk.group(2) is not None else 1
            new_expected = int(m_hunk.group(4)) if m_hunk.group(4) is not None else 1
            hunk_ctx = m_hunk.group(5)
            hunk_count += 1
            i += 1
            old_seen = 0
            new_seen = 0
            hunk_lines = []
            while i < n and (old_seen < old_expected or new_seen < new_expected):
                hline = lines[i]
                if hline.startswith("+"):
                    new_seen += 1
                    hunk_lines.append((i + 1, hline))
                elif hline.startswith("-"):
                    old_seen += 1
                    hunk_lines.append((i + 1, hline))
                elif hline.startswith(" ") or hline == "":
                    old_seen += 1
                    new_seen += 1
                    hunk_lines.append((i + 1, hline))
                elif hline.startswith("\\ No newline"):
                    hunk_lines.append((i + 1, hline))
                else:
                    errors.append(
                        f"{path}:{i + 1}: unexpected line inside hunk from line {hunk_start}: {hline!r}"
                    )
                    break
                i += 1
            if i < n and lines[i].startswith("\\ No newline"):
                i += 1
            if old_seen != old_expected or new_seen != new_expected:
                errors.append(
                    f"{path}:{hunk_start}: hunk count mismatch (expected -{old_expected} +{new_expected}, got -{old_seen} +{new_seen})"
                )
            elif current_rel_file.startswith("include/") and current_rel_file.endswith(".h"):
                errors.extend(check_kmi_header_hunk(path, current_rel_file, hunk_ctx, hunk_lines))
            continue
        i += 1

    if file_headers == 0:
        errors.append(f"{path}: missing unified diff ---/+++ headers")
    if hunk_count == 0:
        errors.append(f"{path}: missing @@ hunk headers")
    return errors


def validate_patches_dir(patches_dir):
    errors = []
    patches_dir = Path(patches_dir)
    if not patches_dir.is_dir():
        return [f"{patches_dir}: directory does not exist"], []

    patch_files = sorted(patches_dir.glob("*.patch"))
    if not patch_files:
        return [f"{patches_dir}: no .patch files found"], []

    seen_nums = {}
    for pf in patch_files:
        m = PATCH_NAME_RE.match(pf.name)
        if not m:
            errors.append(f"{pf}: filename does not match NNNN-name.patch")
            continue
        num = int(m.group(1))
        if num in seen_nums:
            errors.append(f"{pf}: duplicate sequence number {num:04d} (also {seen_nums[num].name})")
        else:
            seen_nums[num] = pf
        errors.extend(validate_patch_file(pf))

    if seen_nums:
        expected_seq = list(range(1, len(seen_nums) + 1))
        actual_seq = sorted(seen_nums.keys())
        if actual_seq != expected_seq:
            errors.append(
                f"{patches_dir}: non-sequential patch numbers: expected 0001..{len(seen_nums):04d}, got {[f'{x:04d}' for x in actual_seq]}"
            )

    for patch_name, tokens in PATCH_WIRING_CHECKS.items():
        pf = patches_dir / patch_name
        if pf.is_file():
            content = pf.read_text(encoding="utf-8")
            for token in tokens:
                if token not in content:
                    errors.append(f"{pf}: expected build reference {token!r} not found")

    return errors, patch_files


def check_c_source(path, required_includes=(), guard=None):
    errors = []
    path = Path(path)
    if not path.is_file():
        return [f"{path}: missing source file"]
    raw = path.read_text(encoding="utf-8")
    if not raw.strip():
        return [f"{path}: empty source file"]

    no_comments, lex_err = strip_c_comments(raw, strip_literals=False)
    if lex_err is not None:
        return [f"{path}: {lex_err}"]

    cleaned, lex_err = strip_c_comments_and_literals(raw)
    if lex_err is not None:
        return [f"{path}: {lex_err}"]

    pairs = {")": "(", "}": "{", "]": "["}
    stack = []
    lineno = 1
    for ch in cleaned:
        if ch == "\n":
            lineno += 1
        elif ch in "({[":
            stack.append((ch, lineno))
        elif ch in ")}]":
            if not stack or stack[-1][0] != pairs[ch]:
                errors.append(f"{path}:{lineno}: unmatched closing delimiter {ch!r}")
                break
            stack.pop()
    if stack and not errors:
        ch, open_line = stack[-1]
        errors.append(f"{path}:{open_line}: unclosed delimiter {ch!r}")

    pp_depth = 0
    for idx, line in enumerate(cleaned.splitlines(), 1):
        stripped = line.lstrip()
        if PP_IF_RE.match(stripped):
            pp_depth += 1
        elif PP_ENDIF_RE.match(stripped):
            pp_depth -= 1
            if pp_depth < 0:
                errors.append(f"{path}:{idx}: unmatched #endif")
                break
    if pp_depth > 0:
        errors.append(f"{path}: {pp_depth} unclosed #if/#ifdef/#ifndef directive(s)")

    includes = set()
    for line in no_comments.splitlines():
        m = INCLUDE_RE.match(line)
        if m:
            includes.add(m.group(1))
    for inc in required_includes:
        if inc not in includes:
            errors.append(f"{path}: missing required #include {inc}")

    if guard is not None:
        if not re.search(rf"^\s*#\s*ifndef\s+{re.escape(guard)}\b", no_comments, re.MULTILINE):
            errors.append(f"{path}: missing header guard #ifndef {guard}")
        if not re.search(rf"^\s*#\s*define\s+{re.escape(guard)}\b", no_comments, re.MULTILINE):
            errors.append(f"{path}: missing header guard #define {guard}")

    return errors


def validate_repo(repo_dir):
    repo_dir = Path(repo_dir)
    errors, patch_files = validate_patches_dir(repo_dir / "patches")
    for rel_path, spec in OVERLAY_SPECS.items():
        errors.extend(
            check_c_source(
                repo_dir / rel_path,
                required_includes=spec["includes"],
                guard=spec["guard"],
            )
        )
    return errors, len(patch_files), len(OVERLAY_SPECS)


def main(argv=None):
    default_repo = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description="Validate Beatrice-Kernel patches and C overlays.")
    parser.add_argument(
        "--repo-dir",
        type=Path,
        default=default_repo,
        help="Path to Beatrice-Kernel repository root",
    )
    args = parser.parse_args(argv)

    errors, patch_count, overlay_count = validate_repo(args.repo_dir)
    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1
    print(f"OK: {patch_count} patches and {overlay_count} overlay files validated (0 errors)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
