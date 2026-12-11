#!/usr/bin/env python3
"""Exercise kit-unity selection through NUnit's real suite inheritance and native ! veto filters."""
import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from unittest.mock import patch
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'bin'))
loader = importlib.machinery.SourceFileLoader('unity_filter_host', str(ROOT / 'bin' / 'kit-unity'))
unity = importlib.util.module_from_spec(importlib.util.spec_from_loader('unity_filter_host', loader))
loader.exec_module(unity)
loader = importlib.machinery.SourceFileLoader('ignore_filter_host', str(ROOT / 'bin' / 'kit-test'))
graph = importlib.util.module_from_spec(importlib.util.spec_from_loader('ignore_filter_host', loader))
loader.exec_module(graph)
nunit = os.environ.get('GT_NUNIT')
if not shutil.which('dotnet') or not nunit or not Path(nunit).is_file():
    print('· Unity filter host check skipped: needs dotnet and Unity NUnit (GT_NUNIT)')
    sys.exit(0)

PROGRAM = r"""
using NUnit.Framework;
using NUnit.Framework.Api;
using NUnit.Framework.Interfaces;
using NUnit.Framework.Internal;
using NUnit.Framework.Internal.Filters;
using System.Reflection;
if (args[0] == "paired") {
 var pairedRunner = new NUnitTestAssemblyRunner(new DefaultTestAssemblyBuilder());
 pairedRunner.Load(Assembly.GetExecutingAssembly(), new Dictionary<string, object>());
 var pairedResult = pairedRunner.Run(TestListener.NULL, new AndFilter(new FullNameFilter("^PairedFixtures[.]") { IsRegex=true }, LearnedFilter.Remaining()));
 Console.WriteLine($"{pairedResult.PassCount},{pairedResult.FailCount},{pairedResult.SkipCount}");
 return 0;
}
if (args[0] == "assembly") {
 var assembly = Assembly.GetExecutingAssembly().GetName().Name;
 foreach (var assemblyFilter in new ITestFilter[] { TestFilter.Empty, new AssemblyFilter(assembly), new NotFilter(new AssemblyFilter(assembly)), new NotFilter(new AssemblyFilter("Other")) }) {
  var checks = new NUnitTestAssemblyRunner(new DefaultTestAssemblyBuilder());
  checks.Load(Assembly.GetExecutingAssembly(), new Dictionary<string, object>());
  checks.LoadedTest.Properties.Set("EditorOnly", true);
  var filtered = new AndFilter(assemblyFilter, new NotFilter(new CategoryFilter("Integration") { IsRegex = true }), new EditorFilter());
  var outcome = checks.Run(TestListener.NULL, filtered);
  Console.WriteLine($"{outcome.PassCount},{outcome.FailCount},{outcome.SkipCount}");
 }
 return 0;
}
var parts = args[0].Split(';');
var include = parts.Where(p => !p.StartsWith("!")).Select(p => (ITestFilter)new FullNameFilter(p) { IsRegex = true }).ToArray();
var exclude = parts.Where(p => p.StartsWith("!")).Select(p => (ITestFilter)new NotFilter(new FullNameFilter(p.Substring(1)) { IsRegex = true })).ToArray();
// Unity's RuntimeTestRunnerFilter.AddFilters composes inclusions with independent NUnit veto filters.
var filters = new List<ITestFilter> { new NotFilter(new CategoryFilter("Integration") { IsRegex = true }) };
if (include.Length > 0) filters.Add(new OrFilter(include));
if (exclude.Length > 0) filters.Add(new AndFilter(exclude));
var runner = new NUnitTestAssemblyRunner(new DefaultTestAssemblyBuilder());
runner.Load(Assembly.GetExecutingAssembly(), new Dictionary<string, object>());
var result = runner.Run(TestListener.NULL, new AndFilter(filters.ToArray()));
Console.WriteLine($"{result.PassCount} passed, {result.FailCount} failed");
return result.PassCount == int.Parse(args[1]) && result.FailCount == 0 ? 0 : 2;
class AssemblyFilter : ValueMatchFilter {
 public AssemblyFilter(string name) : base(name) { }
 public override bool Match(ITest test) => ExpectedValue.Equals(test.TypeInfo?.Assembly?.GetName().Name ?? "", StringComparison.OrdinalIgnoreCase);
 protected override string ElementName => "id";
}
class EditorFilter : TestFilter {
 public override TNode AddToXml(TNode node, bool recursive) => node.AddElement("EditorOnly", "True");
 public override bool Match(ITest test) => test.Properties.ContainsKey("EditorOnly") ? (bool)test.Properties.Get("EditorOnly") : test.Parent != null && Match(test.Parent);
}
namespace N {
 public class ExplicitChecks {
  [Test, Explicit] public void ExplicitFailure() => Assert.Fail("must remain skipped");
  [Test, Category("Integration")] public void IntegrationFailure() => Assert.Fail("must remain excluded");
 }
 public class Fx {
  [TestCase("Example.Operator#unknown-type", 1, 10)]
  public void Bad(string op, int row, int col) => Assert.Fail("excluded golden case must not execute");
  [Test] public void Good() { }
 }
}
"""

PROGRAM += r"""
namespace PairedFixtures {
 [Category("Integration")] public class Mixed {
  [Test] public void Completed() => Assert.Fail("learned case ran again");
  [Test] public void Needed() { }
  [Test, Ignore("requires Unity")] public void Ignored() { }
  [TestCase(1, TestName="Same"), TestCase(2, TestName="Same")]
  public void Duplicate(int value) { }
 }
}
namespace UnityEngine {
 public static class JsonUtility {
  public static T FromJson<T>(string text) => System.Text.Json.JsonSerializer.Deserialize<T>(text,
      new System.Text.Json.JsonSerializerOptions { IncludeFields = true });
 }
}
static class LearnedFilter {
 public static ITestFilter Remaining() => new NotFilter(completedCases.Value);
""" + unity.NET_CASE_FILTER + "}"

with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    (root / 'Program.cs').write_text(PROGRAM, encoding='utf-8')
    (root / 'filter.csproj').write_text(f'<Project Sdk="Microsoft.NET.Sdk">'
        '<PropertyGroup><OutputType>Exe</OutputType><TargetFramework>net8.0</TargetFramework>'
        '<ImplicitUsings>enable</ImplicitUsings><RollForward>Major</RollForward></PropertyGroup>'
        f'<ItemGroup><Reference Include="nunit.framework"><HintPath>{escape(str(Path(nunit).resolve()))}</HintPath>'
        '</Reference></ItemGroup></Project>', encoding='utf-8')
    (root / 'NuGet.Config').write_text('<configuration><packageSources><clear /></packageSources></configuration>')
    built = subprocess.run(['dotnet', 'build', str(root), '-nologo', '-v', 'q'], capture_output=True, text=True)
    assert built.returncode == 0, built.stdout + built.stderr
    check = subprocess.run(['dotnet', str(root / 'bin/Debug/net8.0/filter.dll'), 'assembly'], capture_output=True, text=True)
    rows = check.stdout.strip().splitlines()
    assert check.returncode == 0 and len(rows) == 4, (check.stdout, check.stderr)
    assert rows[0] == rows[1] == rows[3] and rows[2] == '0,0,0', rows
    completed = root / 'passed.json'
    completed.write_text(json.dumps({"cases": ["filter\tPairedFixtures.Mixed." + name for name in ("Completed", "Same", "Ignored")]
                                     + ["Other\tPairedFixtures.Mixed.Needed"]}))
    check = subprocess.run(['dotnet', str(root / 'bin/Debug/net8.0/filter.dll'), 'paired'], capture_output=True, text=True,
                           env=dict(os.environ, KIT_UNITY_COMPLETED_CASES=str(completed)))
    assert check.returncode == 0 and check.stdout.strip() == '3,0,1', (check.stdout, check.stderr)
    bad = 'N.Fx.Bad("Example.Operator#unknown-type",1,10)'
    excluded = graph.ignore_pattern([bad, 'N.Fx.Bad("other",1,10)'])
    names = root / 'names.txt'
    names.write_text(bad + '\nN.Fx.Good\n')
    # A namespace or matching parent fixture/method suite cannot override the leaf exclusion.
    for argv, include, veto, expected in [
            (['--all'], r'^N\.', excluded, 1),
            (['-a', 'Fixture'], r'^N\.', excluded, 1),
            (['N.Fx'], r'^N\.', excluded, 1),
            (['--names', str(names)], r'^N\.', excluded, 1),
            (['--all'], '', excluded, 1),
            (['--all'], '', r'^N\.Fx(?:$|[.(])', 0)]:
        with patch.dict(os.environ, {'GT_TEST_FILTER': include, 'GT_TEST_EXCLUDE': veto}):
            scope = unity.Scope(unity.Options(argv), root)
        result = subprocess.run(['dotnet', str(root / 'bin/Debug/net8.0/filter.dll'), scope.unity_filter, str(expected)],
                                capture_output=True, text=True)
        assert result.returncode == 0, (argv, scope.unity_filter, result.stdout, result.stderr)
    names.write_text(bad + '\n')
    with patch.dict(os.environ, {'GT_TEST_FILTER': r'^N\.', 'GT_TEST_EXCLUDE': excluded}):
        scope = unity.Scope(unity.Options(['--names', str(names)]), root)
    assert not scope.ordered and scope.unity_filter == '(?!)'
print('✓ native Unity ! exclusions veto matching suites; literal quoted/hash case; assembly/name/namespace/ordered selections')
