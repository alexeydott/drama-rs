import importlib.util
import pathlib
import tempfile
import unittest
import zipfile

src = pathlib.Path(__file__).with_name("build-component.py")
spec = importlib.util.spec_from_file_location("build_component", src)
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)


class ComponentTests(unittest.TestCase):
    def test_archive_rejects_traversal_and_cross_archive_entries(self):
        for name in ("pkg/../outside", "/pkg/a", r"pkg\evil", "pkg/x:y", "other/file"):
            with self.subTest(name=name), self.assertRaises(RuntimeError):
                build.archive_rel(name, "pkg")
        self.assertEqual(build.archive_rel("pkg/include/cuda.h", "pkg"), "include/cuda.h")

    def test_filter_does_not_import_runtime_binaries(self):
        self.assertTrue(build.selected("lib/x64/cublas.lib", ["lib/x64/cublas.lib"]))
        self.assertFalse(build.selected("bin/cublas64_13.dll", ["lib/x64/cublas.lib"]))
        self.assertTrue(build.selected("include/nested/header.h", ["include/"]))
        self.assertFalse(build.selected("include-x/header.h", ["include/"]))

    def test_invalid_cached_archive_fails_without_replacing_it(self):
        with tempfile.TemporaryDirectory() as root:
            folder = pathlib.Path(root)
            rec = {"path": "cuda_nvcc/windows-x86_64/tool-archive.zip", "bytes": 3, "sha256": "0"*64}
            p = folder / "tool-archive.zip"
            p.write_bytes(b"bad")
            with self.assertRaisesRegex(RuntimeError, "did not match"):
                build.verified_archive(rec, folder, True)
            self.assertEqual(p.read_bytes(), b"bad")

    def test_release_archive_metadata_and_bytes_are_stable(self):
        with tempfile.TemporaryDirectory() as root:
            path = pathlib.Path(root)
            a, b = path / "a.zip", path / "b.zip"
            build.deterministic_zip(a, {"z": b"data", "a": b"other"})
            build.deterministic_zip(b, {"a": b"other", "z": b"data"})
            self.assertEqual(a.read_bytes(), b.read_bytes())
            with zipfile.ZipFile(a) as z:
                self.assertEqual(z.namelist(), ["a", "z"])
                for member in z.infolist():
                    self.assertEqual(member.date_time, (1980, 1, 1, 0, 0, 0))
                    self.assertEqual(member.external_attr >> 16, 0o100644)

    def test_windows_definition_preserves_baseline_ordinals(self):
        abi = build.read_json(src.with_name("engine-0.1.3-windows-abi.json"))
        lines = (src.parents[1] / "drama_engine.def").read_text(encoding="ascii").splitlines()
        expected = [e["name"] + " @" + str(e["ordinal"]) for e in abi["exports"]]
        self.assertEqual([line.strip() for line in lines], ["EXPORTS", *expected, "drama_set_ru_ipa_compat @12"])

    def test_pe_export_table_accepts_crlf_and_self_name(self):
        dump = ("          2 number of functions\r\n"
                "          2 number of names\r\n"
                "          1    0 00008880 drama_cancel = drama_cancel\r\n"
                "          2    1 00008890 drama_version\r\n")
        self.assertEqual(build.parse_exports(dump), [
            {"ordinal": 1, "name": "drama_cancel"},
            {"ordinal": 2, "name": "drama_version"},
        ])

    def test_pe_export_table_fails_on_unexpected_ordinal_or_alias(self):
        for count, line in ((1, "          1    0 00008880 drama_cancel = missing_target\n"),
                            (2, "          1    0 00008880 drama_cancel\n")):
            header = f"          {count} number of functions\n          1 number of names\n"
            with self.subTest(line=line), self.assertRaisesRegex(RuntimeError, "exports"):
                build.parse_exports(header + line)

    def test_cuda_gate_checks_exact_kernels_and_rejects_jit(self):
        abi = {"cuda_modules": ["drama", "codec"], "release_archs": ["sm_89"]}
        good = "ELF file    1: drama.sm_89.cubin\r\nELF file    2: codec.sm_89.cubin\r\n"
        none = "cuobjdump info : No PTX file found."
        self.assertEqual(build.inspect_cuda_images(good, none, abi), {"sm_89": 2})
        for bad in (good.replace("codec", "drama"), good + "ELF file    3: other_name\r\n"):
            with self.subTest(bad=bad), self.assertRaisesRegex(RuntimeError, "coverage"):
                build.inspect_cuda_images(bad, none, abi)
        with self.assertRaisesRegex(RuntimeError, "PTX"):
            build.inspect_cuda_images(good, "PTX file 1: generated.ptx", abi)

    def test_release_namespace_does_not_match_upstream_tags(self):
        for tag in ("v0.1.0", "engine-0.1.3", "engine-0.1.3-dot.0", "engine-0.1.3-dot.1 extra"):
            self.assertIsNone(build.TAG.fullmatch(tag))
        self.assertTrue(build.TAG.fullmatch("engine-0.1.3-dot.1"))

if __name__ == "__main__":
    unittest.main()
