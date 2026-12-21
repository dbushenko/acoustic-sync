"""Run the mandatory Node.js settings test from pytest.

The web UI settings logic is covered by tests/js/settings.test.js. That suite is
mandatory: a missing or too-old Node.js installation fails this test explicitly
instead of skipping it.
"""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
NODE_TEST = REPO_ROOT / "tests" / "js" / "settings.test.js"
VERSION_TIMEOUT = 30
TEST_TIMEOUT = 120


def test_settings_js_node_suite():
    node = shutil.which("node")
    if node is None:
        pytest.fail(
            "Node.js 18+ is required to run tests/js/settings.test.js, but 'node' was not "
            "found on PATH. Install Node.js 18+ separately (see docs/installation.md); "
            "this test is mandatory and is not skipped when Node.js is missing."
        )
    try:
        version_result = subprocess.run(
            [node, "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=VERSION_TIMEOUT,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        pytest.fail(f"Could not run 'node --version' to verify the Node.js prerequisite: {error}")
    version_output = (version_result.stdout or "").strip()
    match = re.match(r"v?(\d+)\.(\d+)\.(\d+)", version_output)
    if version_result.returncode != 0 or match is None:
        pytest.fail(
            "Could not determine the Node.js version from 'node --version' "
            f"(exit code {version_result.returncode}): stdout={version_result.stdout!r} "
            f"stderr={version_result.stderr!r}. Node.js 18+ is required."
        )
    if int(match.group(1)) < 18:
        pytest.fail(
            f"Node.js 18+ is required to run tests/js/settings.test.js, but found {version_output}. "
            "Install Node.js 18+ separately (see docs/installation.md); this test is mandatory "
            "and is not skipped for an old Node.js version."
        )
    if not NODE_TEST.is_file():
        pytest.fail(f"The mandatory Node test file is missing: {NODE_TEST}")
    try:
        result = subprocess.run(
            [node, "--test", str(NODE_TEST)],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=TEST_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        pytest.fail(
            f"Node settings tests timed out after {TEST_TIMEOUT} seconds: {NODE_TEST}"
        )
    if result.returncode != 0:
        pytest.fail(
            f"Node settings tests failed with exit code {result.returncode}.\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
