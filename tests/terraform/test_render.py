"""Terraform input verification must never repair the drift it reports."""
from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.inventory.repositories import ROOT
from scripts.terraform import render


class TerraformRenderTests(unittest.TestCase):
    def setUp(self):
        owner = ROOT / "artifacts/tests/terraform-render"
        owner.mkdir(parents=True, exist_ok=True)
        directory = tempfile.TemporaryDirectory(dir=owner)
        self.addCleanup(directory.cleanup)
        self.output = Path(directory.name) / "terraform.auto.tfvars.json"
        self.output.write_bytes(b'{"drift": true}\n')
        self.expected = json.dumps(render.render_payload(), indent=2) + "\n"
        self.output.with_name('main.tf.json').write_text(json.dumps(render.module_configuration(), indent=2) + "\n")

    def invoke(self, *arguments):
        with patch.object(render, "TFVARS_PATH", self.output), \
                patch("sys.argv", ["render", *arguments]), \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            render.main()

    def test_conflicting_modes_refuse_before_touching_drifted_inputs(self):
        original = self.output.read_bytes()
        for arguments in (("--check", "--write"), ("--write", "--check")):
            with self.subTest(arguments=arguments):
                self.output.write_bytes(original)
                with self.assertRaises(SystemExit) as failure:
                    self.invoke(*arguments)
                self.assertEqual(failure.exception.code, 2)
                self.assertEqual(self.output.read_bytes(), original)

    def test_check_reports_drift_without_repair_and_accepts_matching_inputs(self):
        original = self.output.read_bytes()
        with self.assertRaisesRegex(SystemExit, "generated tfvars drift"):
            self.invoke("--check")
        self.assertEqual(self.output.read_bytes(), original)
        self.output.write_text(self.expected)
        self.invoke("--check")
        self.assertEqual(self.output.read_text(), self.expected)

    def test_write_renders_the_complete_current_inventory(self):
        self.invoke("--write")
        self.assertEqual(self.output.read_text(), self.expected)
        self.invoke("--check")

    def test_preview_keeps_existing_inputs_unchanged(self):
        original = self.output.read_bytes()
        self.invoke()
        self.assertEqual(self.output.read_bytes(), original)
