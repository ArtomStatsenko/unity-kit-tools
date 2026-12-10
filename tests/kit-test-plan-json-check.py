#!/usr/bin/env python3
"""Focused contract check for kit-test --plan --json."""
import importlib.machinery
import importlib.util
import io
import json
import os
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


with patch.object(graph.threading, "Timer", side_effect=AssertionError("plan started a timer")):
    assert graph.take_timeout(["--timeout", "1", "--all"], start=False) == ["--all"]

try:
    graph.main(["--plan", "--report"])
except SystemExit as error:
    assert "--plan cannot be combined" in str(error)
else:
    raise AssertionError("mixed plan/report must be rejected")

print("✓ kit-test plan JSON check")
