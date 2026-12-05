#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
PATCH_DIR="${REPO_DIR}/patches"

OVERLAYS=(
	"net/tcp_bbr3.c:net/ipv4/tcp_bbr3.c"
	"net/tcp_plb.c:net/ipv4/tcp_plb.c"
	"susfs/susfs.c:fs/susfs.c"
	"susfs/susfs.h:include/linux/susfs.h"
	"susfs/susfs_def.h:include/linux/susfs_def.h"
)

STAGE_ROOT=""

cleanup_stage() {
	if [[ -n "$STAGE_ROOT" && -d "$STAGE_ROOT" ]]; then
		rm -rf "$STAGE_ROOT"
	fi
}
trap cleanup_stage EXIT

usage() {
	cat <<EOF
Usage: $(basename "$0") <mode> --kernel-dir <path> [--ksu-dir <path>] [--no-ksu]

Modes:
  --apply          Apply patches and install net/ and susfs/ overlays
  --check          Dry-run patch checks and verify overlay targets
  --revert         Revert applied patches and remove installed overlays
  --status         Show patch and overlay status for the target tree

Options:
  --kernel-dir DIR Target Android GKI 6.1 kernel source directory
  --ksu-dir DIR    Optional KernelSU source directory for KSU patches
  --no-ksu         Skip KernelSU/SuSFS patches and susfs/ overlays
  -h, --help       Show this help message
EOF
}

is_ksu_patch() {
	local patch_file="$1"
	grep -qE '^\+\+\+ b/kernel/(Kbuild|manager/|preinit/|tools/code_generation/preinit_runner/)' "$patch_file"
}

is_ksu_or_susfs_patch() {
	local patch_file="$1"
	local base
	base="$(basename "$patch_file")"
	if is_ksu_patch "$patch_file"; then
		return 0
	fi
	[[ "$base" == *ksu* || "$base" == *susfs* ]]
}

is_susfs_overlay() {
	local src_rel="$1"
	[[ "$src_rel" == susfs/* ]]
}

resolve_ksu_dir() {
	local kernel_dir="$1"
	local explicit_ksu="$2"
	if [[ -n "$explicit_ksu" ]]; then
		printf '%s\n' "$explicit_ksu"
		return 0
	fi
	local candidate resolved
	for candidate in \
		"${kernel_dir}/KernelSU" \
		"${kernel_dir}/KernelSU-Next" \
		"${kernel_dir}/BakaSU" \
		"${kernel_dir}/KowSU" \
		"${kernel_dir}/drivers/kernelsu"; do
		if [[ -d "${candidate}/kernel" ]]; then
			printf '%s\n' "$candidate"
			return 0
		fi
		if [[ -L "$candidate" && -d "$candidate" ]]; then
			resolved="$(cd -P "$candidate" && pwd)"
			if [[ "$(basename "$resolved")" == "kernel" && -d "$(dirname "$resolved")/kernel" ]]; then
				dirname "$resolved"
				return 0
			fi
		fi
	done
	return 0
}

patch_state() {
	local target_dir="$1"
	local patch_file="$2"
	if patch -p1 -R --fuzz=0 --dry-run --batch --silent --force -d "$target_dir" < "$patch_file" >/dev/null 2>&1; then
		printf 'applied\n'
	elif patch -p1 --fuzz=0 --dry-run --batch --silent --force -d "$target_dir" < "$patch_file" >/dev/null 2>&1; then
		printf 'pending\n'
	else
		printf 'conflict\n'
	fi
}

overlay_state() {
	local kernel_dir="$1"
	local src_rel="$2"
	local dst_rel="$3"
	local src="${REPO_DIR}/${src_rel}"
	local dst="${kernel_dir}/${dst_rel}"
	if [[ ! -f "$dst" ]]; then
		printf 'missing\n'
	elif cmp -s "$src" "$dst"; then
		printf 'installed\n'
	else
		printf 'modified\n'
	fi
}

collect_patches() {
	shopt -s nullglob
	PATCHES=("${PATCH_DIR}"/*.patch)
	shopt -u nullglob
	if [[ "${#PATCHES[@]}" -eq 0 ]]; then
		echo "error: no patches found in ${PATCH_DIR}" >&2
		exit 1
	fi
}

stage_patch_targets() {
	local src_dir="$1"
	local dst_dir="$2"
	local patch_file="$3"
	local rel
	while IFS= read -r rel; do
		[[ -n "$rel" ]] || continue
		if [[ -f "${src_dir}/${rel}" && ! -f "${dst_dir}/${rel}" ]]; then
			mkdir -p "${dst_dir}/$(dirname "$rel")"
			cp -p "${src_dir}/${rel}" "${dst_dir}/${rel}"
		fi
	done < <(grep -E '^(\+\+\+|---) [ab]/' "$patch_file" | sed -E 's@^(\+\+\+|---) [ab]/@@; s/\t.*//' | sort -u)
}

cmd_status() {
	local kernel_dir="$1"
	local ksu_dir="$2"
	local no_ksu="$3"
	local patch_file base target state entry src_rel dst_rel
	for patch_file in "${PATCHES[@]}"; do
		base="$(basename "$patch_file")"
		if [[ "$no_ksu" -eq 1 ]] && is_ksu_or_susfs_patch "$patch_file"; then
			printf 'patch   %-58s skipped (--no-ksu)\n' "$base"
			continue
		fi
		if is_ksu_patch "$patch_file"; then
			if [[ -z "$ksu_dir" || ! -d "$ksu_dir" ]]; then
				printf 'patch   %-58s skipped (no ksu-dir)\n' "$base"
				continue
			fi
			target="$ksu_dir"
		else
			target="$kernel_dir"
		fi
		state="$(patch_state "$target" "$patch_file")"
		printf 'patch   %-58s %s\n' "$base" "$state"
	done
	for entry in "${OVERLAYS[@]}"; do
		src_rel="${entry%%:*}"
		dst_rel="${entry#*:}"
		if [[ "$no_ksu" -eq 1 ]] && is_susfs_overlay "$src_rel"; then
			printf 'overlay %-58s skipped (--no-ksu)\n' "${src_rel} -> ${dst_rel}"
			continue
		fi
		state="$(overlay_state "$kernel_dir" "$src_rel" "$dst_rel")"
		printf 'overlay %-58s %s\n' "${src_rel} -> ${dst_rel}" "$state"
	done
}

cmd_check() {
	local kernel_dir="$1"
	local ksu_dir="$2"
	local no_ksu="$3"
	local failed=0
	local patch_file base src_target stage_target state entry src_rel dst_rel
	STAGE_ROOT="$(mktemp -d)"
	local stage_kernel="${STAGE_ROOT}/kernel"
	local stage_ksu="${STAGE_ROOT}/ksu"
	mkdir -p "$stage_kernel" "$stage_ksu"

	for patch_file in "${PATCHES[@]}"; do
		base="$(basename "$patch_file")"
		if [[ "$no_ksu" -eq 1 ]] && is_ksu_or_susfs_patch "$patch_file"; then
			printf 'skip    %s (--no-ksu)\n' "$base"
			continue
		fi
		if is_ksu_patch "$patch_file"; then
			if [[ -z "$ksu_dir" || ! -d "$ksu_dir" ]]; then
				printf 'skip    %s (no ksu-dir)\n' "$base"
				continue
			fi
			src_target="$ksu_dir"
			stage_target="$stage_ksu"
		else
			src_target="$kernel_dir"
			stage_target="$stage_kernel"
		fi
		stage_patch_targets "$src_target" "$stage_target" "$patch_file"
		state="$(patch_state "$stage_target" "$patch_file")"
		printf '%-7s %s\n' "$state" "$base"
		if [[ "$state" == "pending" ]]; then
			if ! patch -p1 --fuzz=0 --batch --silent --no-backup-if-mismatch -d "$stage_target" < "$patch_file" >/dev/null 2>&1; then
				failed=1
			fi
		elif [[ "$state" == "conflict" ]]; then
			failed=1
		fi
	done
	for entry in "${OVERLAYS[@]}"; do
		src_rel="${entry%%:*}"
		dst_rel="${entry#*:}"
		if [[ "$no_ksu" -eq 1 ]] && is_susfs_overlay "$src_rel"; then
			printf 'skip    %s -> %s (--no-ksu)\n' "$src_rel" "$dst_rel"
			continue
		fi
		if [[ ! -f "${REPO_DIR}/${src_rel}" ]]; then
			printf 'missing source %s\n' "$src_rel" >&2
			failed=1
		else
			state="$(overlay_state "$kernel_dir" "$src_rel" "$dst_rel")"
			printf '%-7s %s -> %s\n' "$state" "$src_rel" "$dst_rel"
		fi
	done
	return "$failed"
}

cmd_apply() {
	local kernel_dir="$1"
	local ksu_dir="$2"
	local no_ksu="$3"
	local patch_file base target state entry src_rel dst_rel
	for patch_file in "${PATCHES[@]}"; do
		base="$(basename "$patch_file")"
		if [[ "$no_ksu" -eq 1 ]] && is_ksu_or_susfs_patch "$patch_file"; then
			printf 'skip    %s (--no-ksu)\n' "$base"
			continue
		fi
		if is_ksu_patch "$patch_file"; then
			if [[ -z "$ksu_dir" || ! -d "$ksu_dir" ]]; then
				printf 'skip    %s (no ksu-dir)\n' "$base"
				continue
			fi
			target="$ksu_dir"
		else
			target="$kernel_dir"
		fi
		state="$(patch_state "$target" "$patch_file")"
		case "$state" in
			applied)
				printf 'exists  %s\n' "$base"
				;;
			pending)
				patch -p1 --fuzz=0 --batch --no-backup-if-mismatch -d "$target" < "$patch_file"
				printf 'applied %s\n' "$base"
				;;
			*)
				printf 'error: patch failed check: %s\n' "$base" >&2
				return 1
				;;
		esac
	done
	for entry in "${OVERLAYS[@]}"; do
		src_rel="${entry%%:*}"
		dst_rel="${entry#*:}"
		if [[ "$no_ksu" -eq 1 ]] && is_susfs_overlay "$src_rel"; then
			printf 'skip    %s -> %s (--no-ksu)\n' "$src_rel" "$dst_rel"
			continue
		fi
		install -D -m 0644 "${REPO_DIR}/${src_rel}" "${kernel_dir}/${dst_rel}"
		printf 'copied  %s -> %s\n' "$src_rel" "$dst_rel"
	done
}

cmd_revert() {
	local kernel_dir="$1"
	local ksu_dir="$2"
	local no_ksu="$3"
	local entry src_rel dst_rel dst idx patch_file base target state
	for entry in "${OVERLAYS[@]}"; do
		src_rel="${entry%%:*}"
		dst_rel="${entry#*:}"
		if [[ "$no_ksu" -eq 1 ]] && is_susfs_overlay "$src_rel"; then
			printf 'skip    %s (--no-ksu)\n' "$dst_rel"
			continue
		fi
		dst="${kernel_dir}/${dst_rel}"
		if [[ -f "$dst" ]]; then
			rm -f "$dst"
			printf 'removed %s\n' "$dst_rel"
		fi
	done
	for (( idx=${#PATCHES[@]}-1; idx>=0; idx-- )); do
		patch_file="${PATCHES[$idx]}"
		base="$(basename "$patch_file")"
		if [[ "$no_ksu" -eq 1 ]] && is_ksu_or_susfs_patch "$patch_file"; then
			printf 'skip    %s (--no-ksu)\n' "$base"
			continue
		fi
		if is_ksu_patch "$patch_file"; then
			if [[ -z "$ksu_dir" || ! -d "$ksu_dir" ]]; then
				printf 'skip    %s (no ksu-dir)\n' "$base"
				continue
			fi
			target="$ksu_dir"
		else
			target="$kernel_dir"
		fi
		state="$(patch_state "$target" "$patch_file")"
		if [[ "$state" == "applied" ]]; then
			patch -p1 -R --fuzz=0 --batch --no-backup-if-mismatch -d "$target" < "$patch_file"
			printf 'reverted %s\n' "$base"
		else
			printf 'skip    %s (%s)\n' "$base" "$state"
		fi
	done
}

main() {
	local mode=""
	local kernel_dir=""
	local ksu_dir=""
	local no_ksu=0

	while [[ $# -gt 0 ]]; do
		case "$1" in
			--apply|--check|--revert|--status)
				if [[ -n "$mode" ]]; then
					echo "error: multiple modes specified" >&2
					exit 2
				fi
				mode="${1#--}"
				shift
				;;
			--kernel-dir)
				[[ $# -ge 2 ]] || { echo "error: --kernel-dir requires an argument" >&2; exit 2; }
				kernel_dir="$2"
				shift 2
				;;
			--ksu-dir)
				[[ $# -ge 2 ]] || { echo "error: --ksu-dir requires an argument" >&2; exit 2; }
				ksu_dir="$2"
				shift 2
				;;
			--no-ksu)
				no_ksu=1
				shift
				;;
			-h|--help)
				usage
				exit 0
				;;
			-*)
				echo "error: unknown option: $1" >&2
				usage >&2
				exit 2
				;;
			*)
				if [[ -z "$kernel_dir" ]]; then
					kernel_dir="$1"
					shift
				else
					echo "error: unexpected argument: $1" >&2
					usage >&2
					exit 2
				fi
				;;
		esac
	done

	if [[ -z "$mode" ]]; then
		echo "error: one of --apply, --check, --revert, or --status is required" >&2
		usage >&2
		exit 2
	fi

	if [[ -z "$kernel_dir" || ! -d "$kernel_dir" ]]; then
		echo "error: valid --kernel-dir is required" >&2
		exit 2
	fi

	kernel_dir="$(cd "$kernel_dir" && pwd)"
	if [[ "$no_ksu" -eq 0 ]]; then
		ksu_dir="$(resolve_ksu_dir "$kernel_dir" "$ksu_dir")"
		if [[ -n "$ksu_dir" ]]; then
			if [[ ! -d "$ksu_dir" ]]; then
				echo "error: --ksu-dir does not exist: ${ksu_dir}" >&2
				exit 2
			fi
			ksu_dir="$(cd "$ksu_dir" && pwd)"
		fi
	else
		ksu_dir=""
	fi

	collect_patches

	case "$mode" in
		apply) cmd_apply "$kernel_dir" "$ksu_dir" "$no_ksu" ;;
		check) cmd_check "$kernel_dir" "$ksu_dir" "$no_ksu" ;;
		revert) cmd_revert "$kernel_dir" "$ksu_dir" "$no_ksu" ;;
		status) cmd_status "$kernel_dir" "$ksu_dir" "$no_ksu" ;;
	esac
}

main "$@"
