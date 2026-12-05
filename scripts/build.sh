#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

usage() {
	cat <<EOF
Usage: $(basename "$0") --kernel-dir <path> [options]

Options:
  --kernel-dir DIR     Android GKI 6.1 kernel source directory (or \$KERNEL_DIR)
  --ksu-dir DIR        Optional KernelSU source directory for KSU patches
  --clang-dir DIR      AOSP Clang toolchain root containing bin/clang
  --defconfig FILE     Defconfig path (default: config/beatrice_defconfig)
  --out DIR            Kernel build output directory (default: <kernel-dir>/out)
  --jobs N             Parallel make jobs (default: nproc)
  --ksu-variant NAME   Root variant: ksu|bakasu|kowsu|ksun|none (default: bakasu)
  --ak3-dir DIR        AnyKernel3 template directory for zip packaging
  --apply-patches      Apply patches and overlays before building
  --dry-run            Print build configuration and commands without executing
  -h, --help           Show this help message
EOF
}

extract_version() {
	local defconfig="$1"
	local ver
	ver="$(sed -n 's/^CONFIG_LOCALVERSION=".*-\([0-9]\{8\}\)"$/\1/p' "$defconfig" | head -n 1)"
	if [[ -z "$ver" ]]; then
		ver="$(date +%Y%m%d)"
	fi
	printf '%s\n' "$ver"
}

validate_ksu_variant() {
	case "$1" in
		ksu|bakasu|kowsu|ksun|none) return 0 ;;
		*)
			echo "error: invalid --ksu-variant: $1 (expected: ksu|bakasu|kowsu|ksun|none)" >&2
			return 2
			;;
	esac
}

configure_ksu_variant() {
	local kernel_dir="$1"
	local out_dir="$2"
	local variant="$3"
	local cfg_tool="${kernel_dir}/scripts/config"
	local dot_config="${out_dir}/.config"
	local sym
	if [[ ! -x "$cfg_tool" ]]; then
		echo "error: missing kernel config helper: ${cfg_tool}" >&2
		return 1
	fi
	if [[ "$variant" == "none" ]]; then
		while IFS= read -r sym; do
			[[ -n "$sym" ]] || continue
			"$cfg_tool" --file "$dot_config" --disable "$sym"
		done < <(sed -n 's/^\(CONFIG_KSU[A-Za-z0-9_]*\)=.*/\1/p' "$dot_config" | sort -u)
		"$cfg_tool" --file "$dot_config" \
			--disable CONFIG_KSU \
			--disable CONFIG_KSU_SUSFS \
			--disable CONFIG_KSU_MULTI_MANAGER_SUPPORT
	else
		"$cfg_tool" --file "$dot_config" \
			--enable CONFIG_KSU \
			--enable CONFIG_KSU_SUSFS \
			--enable CONFIG_KSU_MULTI_MANAGER_SUPPORT
	fi
}

package_anykernel() {
	local ak3_dir="$1"
	local image_path="$2"
	local out_dir="$3"
	local version="$4"
	local variant="$5"
	local stage_dir zip_name zip_path

	if ! command -v zip >/dev/null 2>&1; then
		echo "error: zip is required for --ak3-dir packaging" >&2
		return 1
	fi

	stage_dir="$(mktemp -d)"
	trap 'rm -rf "$stage_dir"' RETURN

	cp -a "${ak3_dir}/." "${stage_dir}/"
	rm -rf "${stage_dir}/.git" "${stage_dir}/.github" "${stage_dir}/README.md"
	install -m 0755 "${REPO_DIR}/anykernel.sh" "${stage_dir}/anykernel.sh"
	sed -i -E "s/v[0-9]{8}/v${version}/g" "${stage_dir}/anykernel.sh"
	if [[ "$variant" == "none" ]]; then
		sed -i -E 's/[[:space:]]*\|[[:space:]]*SuSFS[^")]*//g' "${stage_dir}/anykernel.sh"
	fi
	install -m 0644 "$image_path" "${stage_dir}/Image"

	zip_name="Beatrice-Kernel-v${version}-${variant}.zip"
	zip_path="${out_dir}/${zip_name}"
	rm -f "$zip_path"
	(
		cd "$stage_dir"
		zip -r9 "$zip_path" . -x '*.git*' 'README.md' '*placeholder' >/dev/null
	)
	printf 'packaged %s\n' "$zip_path"
}

main() {
	local kernel_dir="${KERNEL_DIR:-}"
	local ksu_dir="${KSU_DIR:-}"
	local clang_dir="${CLANG_DIR:-}"
	local defconfig="${REPO_DIR}/config/beatrice_defconfig"
	local out_dir=""
	local jobs=""
	local ksu_variant="bakasu"
	local ak3_dir=""
	local apply_patches=0
	local dry_run=0

	while [[ $# -gt 0 ]]; do
		case "$1" in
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
			--clang-dir)
				[[ $# -ge 2 ]] || { echo "error: --clang-dir requires an argument" >&2; exit 2; }
				clang_dir="$2"
				shift 2
				;;
			--defconfig)
				[[ $# -ge 2 ]] || { echo "error: --defconfig requires an argument" >&2; exit 2; }
				defconfig="$2"
				shift 2
				;;
			--out)
				[[ $# -ge 2 ]] || { echo "error: --out requires an argument" >&2; exit 2; }
				out_dir="$2"
				shift 2
				;;
			--jobs)
				[[ $# -ge 2 ]] || { echo "error: --jobs requires an argument" >&2; exit 2; }
				jobs="$2"
				shift 2
				;;
			--ksu-variant)
				[[ $# -ge 2 ]] || { echo "error: --ksu-variant requires an argument" >&2; exit 2; }
				ksu_variant="$2"
				shift 2
				;;
			--ak3-dir)
				[[ $# -ge 2 ]] || { echo "error: --ak3-dir requires an argument" >&2; exit 2; }
				ak3_dir="$2"
				shift 2
				;;
			--apply-patches)
				apply_patches=1
				shift
				;;
			--dry-run)
				dry_run=1
				shift
				;;
			-h|--help)
				usage
				exit 0
				;;
			*)
				echo "error: unknown argument: $1" >&2
				usage >&2
				exit 2
				;;
		esac
	done

	validate_ksu_variant "$ksu_variant"

	if [[ -z "$kernel_dir" ]]; then
		if [[ "$dry_run" -eq 1 ]]; then
			kernel_dir="${REPO_DIR}"
		else
			echo "error: valid --kernel-dir is required" >&2
			exit 2
		fi
	elif [[ ! -d "$kernel_dir" ]]; then
		echo "error: valid --kernel-dir is required" >&2
		exit 2
	else
		kernel_dir="$(cd "$kernel_dir" && pwd)"
	fi

	if [[ -n "$ksu_dir" ]]; then
		if [[ ! -d "$ksu_dir" ]]; then
			echo "error: --ksu-dir does not exist: ${ksu_dir}" >&2
			exit 2
		fi
		ksu_dir="$(cd "$ksu_dir" && pwd)"
	fi

	if [[ ! -f "$defconfig" ]]; then
		echo "error: defconfig not found: ${defconfig}" >&2
		exit 2
	fi
	defconfig="$(cd "$(dirname "$defconfig")" && pwd)/$(basename "$defconfig")"

	if [[ -z "$out_dir" ]]; then
		out_dir="${kernel_dir}/out"
	fi
	if [[ "$dry_run" -eq 1 ]]; then
		if [[ -d "$out_dir" ]]; then
			out_dir="$(cd "$out_dir" && pwd)"
		elif [[ "$out_dir" != /* ]]; then
			out_dir="${PWD}/${out_dir#./}"
		fi
	else
		mkdir -p "$out_dir"
		out_dir="$(cd "$out_dir" && pwd)"
	fi

	if [[ -z "$jobs" ]]; then
		jobs="$(nproc)"
	fi
	if ! [[ "$jobs" =~ ^[1-9][0-9]*$ ]]; then
		echo "error: --jobs must be a positive integer: ${jobs}" >&2
		exit 2
	fi

	if [[ -n "$clang_dir" ]]; then
		if [[ ! -d "${clang_dir}/bin" ]]; then
			echo "error: --clang-dir missing bin/: ${clang_dir}" >&2
			exit 2
		fi
		clang_dir="$(cd "$clang_dir" && pwd)"
		export PATH="${clang_dir}/bin:${PATH}"
	fi

	if [[ -n "$ak3_dir" ]]; then
		if [[ ! -d "$ak3_dir" ]]; then
			echo "error: --ak3-dir does not exist: ${ak3_dir}" >&2
			exit 2
		fi
		ak3_dir="$(cd "$ak3_dir" && pwd)"
	fi

	local version
	version="$(extract_version "$defconfig")"

	local make_args=(
		-C "$kernel_dir"
		"O=${out_dir}"
		ARCH=arm64
		SUBARCH=arm64
		LLVM=1
		LLVM_IAS=1
		CC=clang
		LD=ld.lld
		AR=llvm-ar
		NM=llvm-nm
		OBJCOPY=llvm-objcopy
		OBJDUMP=llvm-objdump
		STRIP=llvm-strip
		CROSS_COMPILE=aarch64-linux-gnu-
		CROSS_COMPILE_COMPAT=arm-linux-gnueabi-
	)

	if [[ "$dry_run" -eq 1 ]]; then
		printf 'kernel_dir=%s\n' "$kernel_dir"
		if [[ -n "$ksu_dir" ]]; then
			printf 'ksu_dir=%s\n' "$ksu_dir"
		fi
		printf 'defconfig=%s\n' "$defconfig"
		printf 'out_dir=%s\n' "$out_dir"
		printf 'jobs=%s\n' "$jobs"
		printf 'ksu_variant=%s\n' "$ksu_variant"
		printf 'version=%s\n' "$version"
		printf 'make_cmd=make -j%s' "$jobs"
		printf ' %q' "${make_args[@]}" Image
		printf '\n'
		if [[ -n "$ak3_dir" ]]; then
			printf 'ak3_zip=%s/Beatrice-Kernel-v%s-%s.zip\n' "$out_dir" "$version" "$ksu_variant"
		fi
		exit 0
	fi

	if ! command -v clang >/dev/null 2>&1 || ! command -v ld.lld >/dev/null 2>&1; then
		echo "error: clang and ld.lld must be in PATH (or pass --clang-dir)" >&2
		exit 1
	fi

	if [[ "$apply_patches" -eq 1 ]]; then
		local patch_args=(--apply --kernel-dir "$kernel_dir")
		if [[ "$ksu_variant" == "none" ]]; then
			patch_args+=(--no-ksu)
		elif [[ -n "$ksu_dir" ]]; then
			patch_args+=(--ksu-dir "$ksu_dir")
		fi
		"${SCRIPT_DIR}/apply-patches.sh" "${patch_args[@]}"
	fi

	cp "$defconfig" "${out_dir}/.config"
	configure_ksu_variant "$kernel_dir" "$out_dir" "$ksu_variant"

	make "${make_args[@]}" olddefconfig
	make -j"$jobs" "${make_args[@]}" Image

	local image_path="${out_dir}/arch/arm64/boot/Image"
	if [[ ! -f "$image_path" ]]; then
		echo "error: build did not produce ${image_path}" >&2
		exit 1
	fi
	printf 'built %s\n' "$image_path"

	if [[ -n "$ak3_dir" ]]; then
		package_anykernel "$ak3_dir" "$image_path" "$out_dir" "$version" "$ksu_variant"
	fi
}

main "$@"
