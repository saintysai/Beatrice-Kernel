import contextlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest

REPO_DIR = Path(__file__).resolve().parent.parent.parent
SCRIPTS_DIR = REPO_DIR / "scripts"


def load_module(name, filename):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS_DIR / filename)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


check_defconfig = load_module("check_defconfig", "check-defconfig.py")
check_patches = load_module("check_patches", "check-patches.py")
diff_defconfig = load_module("diff_defconfig", "diff-defconfig.py")


class TestCheckDefconfig(unittest.TestCase):
    def test_repo_defconfig_valid(self):
        symbols, errors = check_defconfig.validate_defconfig(
            REPO_DIR / "config" / "beatrice_defconfig",
            anykernel_path=REPO_DIR / "anykernel.sh",
        )
        self.assertEqual(errors, [])
        self.assertGreater(len(symbols), 5000)

    def test_duplicate_and_conflict_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "dup_defconfig"
            cfg.write_text(
                "\n".join(
                    [
                        "CONFIG_ARM64=y",
                        "CONFIG_ARM64=y",
                        "CONFIG_SMP=y",
                        "# CONFIG_SMP is not set",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            _, errors = check_defconfig.parse_defconfig(cfg)
            self.assertTrue(any("duplicate definition of CONFIG_ARM64" in e for e in errors))
            self.assertTrue(any("conflicting definition of CONFIG_SMP" in e for e in errors))

    def test_invalid_syntax_and_malformed_comment_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "bad_defconfig"
            cfg.write_text(
                "\n".join(
                    [
                        "NOT_VALID_LINE",
                        "# CONFIG_FOO=y",
                        "CONFIG_BAR=invalid_token",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            _, errors = check_defconfig.parse_defconfig(cfg)
            self.assertTrue(any("invalid defconfig syntax" in e for e in errors))
            self.assertTrue(any("malformed commented CONFIG line" in e for e in errors))
            self.assertTrue(any("invalid value for CONFIG_BAR" in e for e in errors))

    def test_missing_required_and_forbidden_enabled_detected(self):
        base = (REPO_DIR / "config" / "beatrice_defconfig").read_text(encoding="utf-8")
        mutated = base.replace("CONFIG_HZ_500=y", "# CONFIG_HZ_500 is not set", 1)
        mutated = mutated.replace(
            "# CONFIG_PID_IN_CONTEXTIDR is not set",
            "CONFIG_PID_IN_CONTEXTIDR=y",
            1,
        )
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "mutated_defconfig"
            cfg.write_text(mutated, encoding="utf-8")
            _, errors = check_defconfig.validate_defconfig(cfg)
            self.assertTrue(any("expected CONFIG_HZ_500=y" in e for e in errors))
            self.assertTrue(any("CONFIG_PID_IN_CONTEXTIDR must be unset" in e for e in errors))
            self.assertTrue(any("choice group HZ" in e for e in errors))

    def test_anykernel_version_mismatch_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            ak = Path(tmp) / "anykernel.sh"
            ak.write_text("kernel.string=Beatrice-Kernel v20990101\n", encoding="utf-8")
            _, errors = check_defconfig.validate_defconfig(
                REPO_DIR / "config" / "beatrice_defconfig",
                anykernel_path=ak,
            )
            self.assertTrue(any("version mismatch" in e for e in errors))


class TestCheckPatches(unittest.TestCase):
    def test_repo_patches_and_overlays_valid(self):
        errors, patch_count, overlay_count = check_patches.validate_repo(REPO_DIR)
        self.assertEqual(errors, [])
        self.assertEqual(patch_count, 17)
        self.assertEqual(overlay_count, 5)

    def test_valid_patch_passes(self):
        content = "\n".join(
            [
                "diff --git a/foo.c b/foo.c",
                "--- a/foo.c",
                "+++ b/foo.c",
                "@@ -1,3 +1,3 @@",
                " int a = 1;",
                "-int b = 2;",
                "+int b = 3;",
                " int c = 4;",
            ]
        ) + "\n"
        with tempfile.TemporaryDirectory() as tmp:
            pf = Path(tmp) / "0001-sample.patch"
            pf.write_text(content, encoding="utf-8")
            self.assertEqual(check_patches.validate_patch_file(pf), [])

    def test_hunk_count_mismatch_detected(self):
        content = "\n".join(
            [
                "--- a/foo.c",
                "+++ b/foo.c",
                "@@ -1,4 +1,4 @@",
                " int a = 1;",
                "-int b = 2;",
                "+int b = 3;",
            ]
        ) + "\n"
        with tempfile.TemporaryDirectory() as tmp:
            pf = Path(tmp) / "0001-bad-hunk.patch"
            pf.write_text(content, encoding="utf-8")
            errors = check_patches.validate_patch_file(pf)
            self.assertTrue(any("hunk count mismatch" in e for e in errors))

    def test_missing_headers_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            pf = Path(tmp) / "0001-empty-diff.patch"
            pf.write_text("just plain text\n", encoding="utf-8")
            errors = check_patches.validate_patch_file(pf)
            self.assertTrue(any("missing unified diff" in e for e in errors))

    def test_non_sequential_and_duplicate_patch_numbers_detected(self):
        valid_patch = "\n".join(
            [
                "--- a/a.c",
                "+++ b/a.c",
                "@@ -1,1 +1,1 @@",
                "-a",
                "+b",
            ]
        ) + "\n"
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp)
            (pdir / "0001-first.patch").write_text(valid_patch, encoding="utf-8")
            (pdir / "0003-gap.patch").write_text(valid_patch, encoding="utf-8")
            errors, _ = check_patches.validate_patches_dir(pdir)
            self.assertTrue(any("non-sequential patch numbers" in e for e in errors))

        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp)
            (pdir / "0001-a.patch").write_text(valid_patch, encoding="utf-8")
            (pdir / "0001-b.patch").write_text(valid_patch, encoding="utf-8")
            errors, _ = check_patches.validate_patches_dir(pdir)
            self.assertTrue(any("duplicate sequence number 0001" in e for e in errors))

    def test_c_source_comments_strings_and_errors(self):
        blk_open = "/" + "*"
        blk_close = "*" + "/"
        line_cmt = "/" + "/"
        valid_c = "\n".join(
            [
                "#ifndef TEST_GUARD_H",
                "#define TEST_GUARD_H",
                "#include <net/tcp.h>",
                f"{blk_open} unmatched brace {{ inside comment {blk_close}",
                f"{line_cmt} unmatched paren ) inside line comment",
                'static const char *s = "unmatched [ and }";',
                "static int f(int x) {",
                "    char c = '{';",
                "    return x + (c == '{');",
                "}",
                "#endif",
            ]
        ) + "\n"
        bad_brace = "\n".join(
            [
                "#include <net/tcp.h>",
                "int f(void) {",
                "    return 0;",
            ]
        ) + "\n"
        bad_pp = "\n".join(
            [
                "#ifdef FOO",
                "int x = 1;",
            ]
        ) + "\n"
        with tempfile.TemporaryDirectory() as tmp:
            ok_path = Path(tmp) / "ok.h"
            ok_path.write_text(valid_c, encoding="utf-8")
            self.assertEqual(
                check_patches.check_c_source(
                    ok_path,
                    required_includes=("<net/tcp.h>",),
                    guard="TEST_GUARD_H",
                ),
                [],
            )
            missing_inc = check_patches.check_c_source(
                ok_path,
                required_includes=("<linux/missing.h>",),
                guard="WRONG_GUARD_H",
            )
            self.assertTrue(any("missing required #include" in e for e in missing_inc))
            self.assertTrue(any("missing header guard" in e for e in missing_inc))

            brace_path = Path(tmp) / "bad_brace.c"
            brace_path.write_text(bad_brace, encoding="utf-8")
            brace_errs = check_patches.check_c_source(brace_path)
            self.assertTrue(any("unclosed delimiter '{'" in e for e in brace_errs))

            pp_path = Path(tmp) / "bad_pp.c"
            pp_path.write_text(bad_pp, encoding="utf-8")
            pp_errs = check_patches.check_c_source(pp_path)
            self.assertTrue(any("unclosed #if/#ifdef/#ifndef" in e for e in pp_errs))


class TestDiffDefconfig(unittest.TestCase):
    def test_diff_added_removed_changed_and_filter(self):
        base = {
            "CONFIG_A": "y",
            "CONFIG_B": None,
            "CONFIG_C": '"old"',
            "CONFIG_ONLY_BASE": "y",
        }
        target = {
            "CONFIG_A": "y",
            "CONFIG_B": "y",
            "CONFIG_C": '"new"',
            "CONFIG_ONLY_TARGET": "m",
        }
        res = diff_defconfig.diff_configs(base, target)
        self.assertEqual(res["added"], {"CONFIG_ONLY_TARGET": "m"})
        self.assertEqual(res["removed"], {"CONFIG_ONLY_BASE": "y"})
        self.assertEqual(
            res["changed"],
            {
                "CONFIG_B": (None, "y"),
                "CONFIG_C": ('"old"', '"new"'),
            },
        )
        filtered = diff_defconfig.diff_configs(base, target, pattern="^CONFIG_B$")
        self.assertEqual(filtered["added"], {})
        self.assertEqual(filtered["removed"], {})
        self.assertEqual(filtered["changed"], {"CONFIG_B": (None, "y")})

    def test_cli_json_and_exit_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            p1 = Path(tmp) / "a.config"
            p2 = Path(tmp) / "b.config"
            p1.write_text("CONFIG_FOO=y\n# CONFIG_BAR is not set\n", encoding="utf-8")
            p2.write_text("CONFIG_FOO=y\nCONFIG_BAR=y\nCONFIG_BAZ=m\n", encoding="utf-8")

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = diff_defconfig.main(["--base", str(p1), str(p2), "--json", "--exit-code"])
            self.assertEqual(rc, 1)
            data = json.loads(buf.getvalue())
            self.assertEqual(data["added"], {"CONFIG_BAZ": "m"})
            self.assertEqual(data["changed"], {"CONFIG_BAR": {"base": "n", "target": "y"}})

            buf_same = io.StringIO()
            with contextlib.redirect_stdout(buf_same):
                rc_same = diff_defconfig.main(["--base", str(p1), str(p1), "--exit-code"])
            self.assertEqual(rc_same, 0)
            self.assertIn("No differences found.", buf_same.getvalue())


if __name__ == "__main__":
    unittest.main()
