"""Explicit offline gate for the automation platform.

Run: python tests/run_quick.py
Exit 0: complete pass; 1: failure/error; 2: incomplete because assets were skipped.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# Explicit selection, never discover the full suite.
QUICK_TESTS = (
    "test_contract.NodeContractTests",
    "test_lab.WebLabTests",
    "test_lab.WorkspaceApiTests",
    "test_node_types.NodeTypeRegistryTests",
    "test_platform.PluginLoading",
    "test_platform.EngineDispatch",
    "test_platform.Coordinates",
    "test_platform.CdpSelection",
    "test_platform.RuntimeActions",
    "test_platform.CommandLine",
)


def main() -> int:
    suite = unittest.defaultTestLoader.loadTestsFromNames(QUICK_TESTS)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful():
        return 1
    if result.skipped:
        print(f"INCOMPLETE: {len(result.skipped)} skipped test(s); missing assets are not a full pass.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
