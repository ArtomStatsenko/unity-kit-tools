#!/usr/bin/env python3
"""Focused contract check for kit-test --plan --json."""
import importlib.machinery
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
from unittest.mock import patch

path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "kit-test")
loader = importlib.machinery.SourceFileLoader("kit_test_plan_json", path)
graph = importlib.util.module_from_spec(importlib.util.spec_from_loader("kit_test_plan_json", loader))
loader.exec_module(graph)

out = io.StringIO()
assert graph.show_plan("all tests", {"A": []}, {"A"},
                       {"A": [{"engine": "dotnet", "mode": "fixtures", "count": 2}],
                        "B": [{"engine": "unity", "mode": "whole"}]},
                       [[([("N.Tests", ["N.Tests.Known"])], False)]],
                       json_to=out, exclusions=["N.Tests.Known"]) == 0
payload = json.loads(out.getvalue())
assert payload["schema_version"] == 1
assert payload["execution"] is False
assert payload["exclusions"] == ["N.Tests.Known"]
assert payload["assemblies"][1]["routes"] == [{"engine": "unity", "mode": "whole"}]
assert payload["unity_runs"][0]["groups"][0]["mode"] == "name"

# Assemblies with exclusions are not learned. Only a complete, recent first wave can replace their catalog.
with tempfile.TemporaryDirectory() as tmp, patch.object(graph, "OUT", tmp):
    path = Path(tmp, "unity-1.1.xml")
    path.write_text("""<test-run><test-suite type="Assembly" name="A.dll" testcasecount="4">
        <test-case fullname="N.Tests.T(1)"/><test-case fullname="N.Tests.T(2)"/>
        <test-case fullname="N.Other.T"/></test-suite></test-run>""")
    assert graph.filtered_plan_counts({"A": (1, 0)}, lambda test: test.startswith("N.Tests.")) == {"A": 2}
    assert graph.filtered_plan_counts({"A": (1, path.stat().st_mtime + 1)}, bool) == {}
    assert graph.filtered_plan_counts({"A": (2, 0)}, bool) == {}
    path.write_text("<test-run>")
    assert graph.filtered_plan_counts({"A": (1, 0)}, bool) == {}


with patch.object(graph.threading, "Timer", side_effect=AssertionError("plan started a timer")):
    assert graph.take_timeout(["--timeout", "1", "--all"], start=False) == ["--all"]

try:
    graph.main(["--plan", "--report"])
except SystemExit as error:
    assert "--plan cannot be combined" in str(error)
else:
    raise AssertionError("mixed plan/report must be rejected")

print("✓ kit-test plan JSON check")
