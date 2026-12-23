"""Exercise the actual Roslyn selector across assembly boundaries and inherited fixtures."""
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import tempfile

kit = runpy.run_path(str(Path(__file__).resolve().parents[1] / "bin/kit-test"))
import kit_types

if not shutil.which("dotnet") or not subprocess.check_output(["dotnet", "--list-sdks"]).strip():
    print("· type selection check skipped: needs a .NET SDK")
    raise SystemExit(0)

runtimes = subprocess.check_output(["dotnet", "--list-runtimes"], text=True)
version, directory = re.findall(r"^Microsoft.NETCore.App (\S+) \[(.+)\]$", runtimes, re.M)[-1]
runtime = Path(directory, version)
references = [str(runtime / name) for name in ("System.Private.CoreLib.dll", "System.Runtime.dll")]

with tempfile.TemporaryDirectory() as tmp:
    projects = {}

    def project(name, code, dependencies, fixtures=None):
        source = Path(tmp, name + ".cs")
        source.write_text(code, encoding="utf-8")
        projects[name] = dict(Files=[str(source)], Dependencies=dependencies, Defines=["EDITOR"],
                              References=references, Fixtures=fixtures)
        return str(source)

    original = "namespace Model { public class Base { } public class Other { } }"
    changed = project("Model", original.replace("Base {", "Base { public int Value;"), [])
    project("Derived", "namespace Layer { public class Child : Model.Base { } }", ["Model"])
    project("Support", """
        public class TestAttribute : System.Attribute { }
        public abstract class FixtureBase {
            [Test] public void Case() { _ = new Model.Base(); }
        }
    """, ["Model"])
    project("Tests", """
        using Alias = Model.Base;
        namespace Legacy { public class Base { } }
        namespace Example {
            public class Direct { [Test] public void Case() { _ = new Alias(); } }
            public class Other { [Test] public void Case() { _ = new Model.Other(); } }
            public class Unrelated { [Test] public void Case() { _ = new Legacy.Base(); } }
            public class Inherited : FixtureBase { }
            public class New { [Test] public void Case() { } }
        }
    """, ["Model", "Support"], [])
    project("Indirect", """
        namespace Example {
            public class Indirect {
                [Test] public void Case() {
                    #if EDITOR
                    _ = new Layer.Child();
                    #endif
                }
            }
        }
    """, ["Derived", "Support"], [])
    test_file = projects["Tests"]["Files"][0]
    before = Path(test_file).read_text()
    before = before.replace("public class New { [Test] public void Case() { } }", "")
    result = kit_types.analyze(projects, {changed: original, test_file: before})
    assert {name: sorted(group) for name, group in result.items()} == {
        "Tests": ["Example.Direct", "Example.Inherited", "Example.New"], "Indirect": ["Example.Indirect"]
    }, result
    pattern = re.compile(kit["literal_prefixes"]([fixture for group in result.values() for fixture in group]))
    assert pattern.match("Example.Direct(1).Case(2)") and not pattern.match("Example.DirectCopy.Case")
print("✓ changed types, aliases, inheritance and same-name isolation")
