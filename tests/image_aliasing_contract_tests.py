# SPDX-FileCopyrightText: 2026 Rajinder Singh
# SPDX-License-Identifier: GPL-2.0-or-later
# See LICENSE in the project root for the full license text.

"""Image-aliasing layer contract. Nothing is fetched or built."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import build_aliasing_engine as builder


class ContractTests(unittest.TestCase):
    def test_contract_pins_the_strict_base_and_its_own_files(self):
        contract, strict = builder.load_contract()
        self.assertEqual(contract["base"]["expected_patched_tree"], strict["expected_patched_tree"])
        self.assertNotEqual(contract["expected_tree"], strict["expected_patched_tree"])
        with mock.patch.object(builder.baseline, "digest", return_value="0" * 64), \
                self.assertRaisesRegex(ValueError, "checksum"):
            builder.load_contract()

    def test_build_folders_are_separate_from_the_other_engines(self):
        own = {builder.SOURCE, builder.BINARY, builder.EVIDENCE}
        other = {builder.variant.SOURCE, builder.variant.BINARY, builder.variant.EVIDENCE,
                 builder.baseline.WORK / "shadps4-strict", builder.baseline.WORK / "windows-x64-strict"}
        self.assertEqual(len(own), 3)
        self.assertFalse(own & other)

    def test_interrupted_copy_is_discarded_and_never_becomes_the_checkout(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "engine"
            partial = source.with_name("engine.part")

            def stopped(origin, revision):
                (partial / "half").mkdir(parents=True)
                raise RuntimeError("stopped")

            def complete(origin, revision):
                partial.mkdir()  # fails if the interrupted copy is still there

            with mock.patch.object(builder, "SOURCE", source), mock.patch.object(builder.variant, "SOURCE"):
                with mock.patch.object(builder.variant, "seed", stopped), self.assertRaises(RuntimeError):
                    builder.seed(source, "x")
                self.assertFalse(source.exists())
                with mock.patch.object(builder.variant, "seed", complete):
                    builder.seed(source, "x")
                self.assertTrue(source.is_dir())
                self.assertFalse(partial.exists())


if __name__ == "__main__":
    unittest.main()
