#!/usr/bin/env python3
"""Live check of the kit-test NUnit host: builds it and two tiny assemblies against Unity's nunit.framework
(GT_NUNIT, or the target project's package cache). Skipped without dotnet or that DLL."""
import glob
import importlib.machinery
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "kit-test")
loader = importlib.machinery.SourceFileLoader("kit_test", path)
graph = importlib.util.module_from_spec(importlib.util.spec_from_loader("kit_test", loader))
loader.exec_module(graph)

project = os.path.abspath(os.environ.get("UT_SRC", os.getcwd()))
nunit = os.environ.get("GT_NUNIT") or next(iter(glob.glob(
    f"{project}/Library/PackageCache/com.unity.ext.nunit*/net40/unity-custom/nunit.framework.dll")), None)
if not shutil.which("dotnet") or not nunit or not os.path.exists(nunit):
    print("· kit-test host check skipped: needs dotnet and Unity's nunit.framework (GT_NUNIT)")
    sys.exit(0)

fails = 0


def expect(what, got, want):
    global fails
    if got != want:
        print(f"✗ {what}: got {got!r}, want {want!r}")
        fails = 1


with tempfile.TemporaryDirectory() as root:
    graph.prune.DAG, graph.prune.BASE = root, "/"
    open(f"{root}/T.rsp", "w").write(f'-r:"{nunit}"\n')
    host_dll = graph.host("T")
    out = f"{root}/bin"
    sources = {"Tests": "public class FooTests { [NUnit.Framework.Test] public void Bar() { } }",
               "Empty": "public class Helper { }",  # a test assembly's helper: NUnit says "Has no TestFixtures"
               # a fixture source that cannot load here (Unity's assets): NUnit makes the fixture NotRunnable, its test not
               "Source": "[NUnit.Framework.TestFixtureSource(nameof(Rows))] public class DataTests { public static System.Collections.IEnumerable Rows "
                         "{ get { throw new System.Exception(\"no source here\"); } } public DataTests(int x) { } [NUnit.Framework.Test] public void T() { } }",
               # a OneTimeTearDown that throws after the test passed: the fixture failed, the test did not
               "TearDown": "public class OkTests { [NUnit.Framework.Test] public void T() { } "
                           "[NUnit.Framework.OneTimeTearDown] public void End() { throw new System.Exception(\"teardown broke\"); } }",
               # a process that exits non-zero after its last test passed (an Environment.Exit in a teardown)
               "Exit": "public class ExitTests { [NUnit.Framework.Test] public void T() { } "
                       "[NUnit.Framework.OneTimeTearDown] public void End() { System.Environment.Exit(17); } }",
               # UniTask's UniTaskScheduler as it publishes an exception nobody awaited, from the GC's finalizer thread: with no
               # handler, Debug.LogException (an engine call: on .NET it throws); with one and DispatchUnityMainThread, a post to
               # Unity's main thread (no context here)
               "UniTask": "namespace Cysharp.Threading.Tasks { public static class UniTaskScheduler { "
                          "public static event System.Action<System.Exception> UnobservedTaskException; public static bool DispatchUnityMainThread = true; "
                          "public static void Publish(System.Exception ex) { if (UnobservedTaskException == null) "
                          "throw new System.Security.SecurityException(\"ECall methods must be packaged into a system module.\"); "
                          "if (DispatchUnityMainThread) System.Threading.SynchronizationContext.Current.Post(_ => UnobservedTaskException(ex), null); "
                          "else UnobservedTaskException(ex); } } }",
               # a test whose garbage holds a faulted task: its finalizer publishes the exception (UniTask's ExceptionResultSource)
               "Uni": "public class Faulted { ~Faulted() { Cysharp.Threading.Tasks.UniTaskScheduler.Publish(new System.InvalidOperationException(\"never\\tawaited\\nhere\")); } } "
                      "public class UniTests { [NUnit.Framework.Test] public void T() { Make(); System.GC.Collect(); System.GC.WaitForPendingFinalizers(); } "
                      "[System.Runtime.CompilerServices.MethodImpl(System.Runtime.CompilerServices.MethodImplOptions.NoInlining)] static void Make() { new Faulted(); } }"}
    # an engine method that needs the engine: on .NET its internal call throws "ECall methods must be packaged…"
    sources["Engine"] = ("namespace UnityEngine { public struct Quaternion { "
                         "[System.Runtime.CompilerServices.MethodImpl(System.Runtime.CompilerServices.MethodImplOptions.NoInlining)] "
                         "public static Quaternion Euler(float x, float y, float z) => Internal_FromEulerRad_Injected(); "
                         "[System.Runtime.CompilerServices.MethodImpl(System.Runtime.CompilerServices.MethodImplOptions.NoInlining)] "
                         "static Quaternion Internal_FromEulerRad_Injected() => throw new System.Security.SecurityException(\"ECall methods must be packaged into a system module.\"); } } "
                         "public class TurnTests { [NUnit.Framework.Test] public void T() { UnityEngine.Quaternion.Euler(0, 90, 0); } }")
    # an engine extern called straight from other code (Zenject resolving through Unity): no UnityEngine frame in the trace
    sources["Zen"] = ("namespace Zenject { public static class DiContainer { "
                      "[System.Runtime.CompilerServices.MethodImpl(System.Runtime.CompilerServices.MethodImplOptions.NoInlining)] "
                      "public static void Resolve() => throw new System.Security.SecurityException(\"ECall methods must be packaged into a system module.\"); } } "
                      "public class ZenTests { [NUnit.Framework.Test] public void T() { Zenject.DiContainer.Resolve(); } }")
    # a fixture a crash was pinned on, held out of the run, beside one that runs
    sources["Hold"] = ("public class HeldTests { [NUnit.Framework.Test] public void T() { throw new System.Exception(\"must not run\"); } } "
                       "public class RunTests { [NUnit.Framework.Test] public void T() { } }")
    # an engine call (InternalCall) behind a branch: .NET 8 fails the JIT of the method that holds it, taken or not
    sources["UnityEngine.Native"] = ("namespace UnityEngine { public static class Native { "
                                     "[System.Runtime.CompilerServices.MethodImpl(System.Runtime.CompilerServices.MethodImplOptions.InternalCall)] public static extern int Call(); "
                                     "[System.Runtime.CompilerServices.MethodImpl(System.Runtime.CompilerServices.MethodImplOptions.NoInlining)] "
                                     "public static int Guarded(bool call) => call ? Call() : 7; } }")
    sources["Ext"] = ("public class ExtTests { [NUnit.Framework.Test] public void Untaken() { NUnit.Framework.Assert.AreEqual(7, UnityEngine.Native.Guarded(false)); } "
                      "[NUnit.Framework.Test] public void Taken() { UnityEngine.Native.Guarded(true); } "
                      "[NUnit.Framework.Test] public void HasManagedBody() { var method = typeof(UnityEngine.Native).GetMethod(\"Call\"); "
                      "NUnit.Framework.Assert.IsFalse(method.GetMethodImplementationFlags().HasFlag(System.Reflection.MethodImplAttributes.InternalCall)); } }")
    # a test that waits for what never comes here (a frame): its fixture's other test and the next fixture still run
    sources["Hang"] = ("public class HangTests { [NUnit.Framework.Test] public void A_Waits() { new System.Threading.ManualResetEvent(false).WaitOne(); } "
                       "[NUnit.Framework.Test] public void B_After() { } } public class OtherTests { [NUnit.Framework.Test] public void T() { } }")
    # InitializeOnLoad hooks: a test-side assembly's run before the tests (one throws), a production one's does not
    hooks = "namespace UnityEditor { public class InitializeOnLoadMethodAttribute : System.Attribute { } public class InitializeOnLoadAttribute : System.Attribute { } } "
    sources["InitUtil"] = (hooks + "public static class Hooks { public static bool Ran, CtorRan; "
                           "[UnityEditor.InitializeOnLoadMethod] static void Register() { Ran = true; } "
                           "[UnityEditor.InitializeOnLoadMethod] static void Broken() { throw new System.Exception(\"broken hook\"); } } "
                           "[UnityEditor.InitializeOnLoad] static class Ctor { static Ctor() { Hooks.CtorRan = true; } }")
    sources["Prod"] = hooks + "public static class Boot { public static bool Ran; [UnityEditor.InitializeOnLoadMethod] static void Start() { Ran = true; } }"
    sources["InitTests"] = ("public class InitTests { [NUnit.Framework.Test] public void HooksRan() { NUnit.Framework.Assert.IsTrue(Hooks.Ran && Hooks.CtorRan); } "
                            "[NUnit.Framework.Test] public void ProductionDidNot() { NUnit.Framework.Assert.IsFalse(Boot.Ran); } }")
    sources["Ignore"] = ('public class IgnoreTests { [NUnit.Framework.TestCase(1, 2)] [NUnit.Framework.TestCase(3, 4)] '
                         'public void Case(int x, int y) { if (x == 1) NUnit.Framework.Assert.Fail("must not run"); } }')
    sources["Coroutine"] = ("namespace UnityEngine.TestTools { public class UnityTestAttribute : System.Attribute { } } "
                            "public class CoroutineTests { [NUnit.Framework.Test, UnityEngine.TestTools.UnityTest] "
                            "public void Coroutine() { NUnit.Framework.Assert.Fail(\"must run only in Unity\"); } "
                            "[NUnit.Framework.Test] public void Plain() { } }")
    uses = {"Uni": ["UniTask"], "Ext": ["UnityEngine.Native"], "InitTests": ["InitUtil", "Prod"]}  # references to others of these, built first
    for name, code in sources.items():
        os.makedirs(f"{root}/{name}")
        open(f"{root}/{name}/{name}.cs", "w").write(code)
        open(f"{root}/{name}/{name}.csproj", "w").write(f'''<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup><TargetFramework>net8.0</TargetFramework></PropertyGroup>
  <ItemGroup><Reference Include="nunit.framework"><HintPath>{nunit}</HintPath></Reference>
    {"".join(f'<Reference Include="{used}"><HintPath>{out}/{used}.dll</HintPath></Reference>' for used in uses.get(name, []))}</ItemGroup>
</Project>
''')
        built = subprocess.run(["dotnet", "build", f"{root}/{name}", "-nologo", "-v", "q", "-o", out], capture_output=True, text=True, encoding="utf-8", errors="replace")
        if built.returncode:
            sys.exit(f"✗ {name} does not build:\n{built.stdout[-1500:]}")

    def run(name):
        result = f"{root}/{name}.tsv"
        code = subprocess.run(["dotnet", host_dll, out, name, result, ""], capture_output=True, text=True, encoding="utf-8", errors="replace", env=graph.HOST_ENV).returncode
        lines = open(result).read().splitlines() if os.path.exists(result) else []
        run.lines = lines
        return code, [line.split("\t")[0] for line in lines]

    open(f"{root}/.kit-test-ignore", "w").write("IgnoreTests.Case(1,2)\n")
    pattern = graph.excluding(None, graph.ignored_tests(root))
    result = f"{root}/ignore.tsv"
    ignored = subprocess.run(["dotnet", host_dll, out, "Ignore", result, pattern], capture_output=True, env=graph.HOST_ENV)
    listed, outcomes, _, _ = graph.read_results(open(result))
    expect("host: literal case exclusions never list or execute the failing case",
           (ignored.returncode, [test for test, _ in listed], outcomes),
           (0, ["IgnoreTests.Case(3,4)"], {"IgnoreTests.Case(3,4)": "Passed"}))

    routed = os.path.join(root, "unity-cases.json")
    open(routed, "w").write('["IgnoreTests.Case(1,2)"]')
    subprocess.run(["dotnet", host_dll, out, "Ignore", result, "", "", "", "", routed], env=graph.HOST_ENV, check=True)
    listed, outcomes, _, started = graph.read_results(open(result))
    expect("host: Unity-owned parameterized case is discovered but never started",
           (len(listed), started, outcomes), (2, ["IgnoreTests.Case(3,4)"], {"IgnoreTests.Case(3,4)": "Passed"}))

    expect("host: a test assembly runs its tests", run("Tests"), (0, ["listed", "started", "Passed"]))
    run("Coroutine")
    listed, outcomes, _, started = graph.read_results(run.lines)
    expect("host: an attributed method is discoverable but cannot run on .NET",
           ([test for test, _ in listed], started, outcomes),
           (["CoroutineTests.Coroutine", "CoroutineTests.Plain"], ["CoroutineTests.Plain"],
            {"CoroutineTests.Coroutine": "UnityRequired", "CoroutineTests.Plain": "Passed"}))
    expect("host: an assembly with no fixtures is empty, not unknown", run("Empty"), (0, []))
    expect("host: an assembly it cannot load exits 3 with nothing listed", run("Missing")[0], 3)
    run("Source")
    expect("host: a test of a fixture NUnit cannot build here is NotRunnable, as its fixture is", graph.read_results(run.lines)[1], {"DataTests.T": "NotRunnable"})
    run("TearDown")
    expect("host: a fixture whose OneTimeTearDown throws fails its tests", graph.read_results(run.lines)[1], {"OkTests.T": "Failed"})
    run("Engine")
    expect("host: an ECall failure names the engine method our code called, not the internal one under it",
           graph.read_results(run.lines)[2], {"TurnTests.T": "System.Security.SecurityException : ECall methods must be packaged into a system module. · at UnityEngine.Quaternion.Euler"})
    run("Zen")
    expect("host: an ECall with no UnityEngine frame names the top frame, the code that called the engine",
           graph.read_results(run.lines)[2], {"ZenTests.T": "System.Security.SecurityException : ECall methods must be packaged into a system module. · at Zenject.DiContainer.Resolve"})
    open(f"{root}/hold.txt", "w").write("HeldTests\n")
    subprocess.run(["dotnet", host_dll, out, "Hold", f"{root}/Hold.tsv", "", "", f"{root}/hold.txt"], capture_output=True, env=graph.HOST_ENV)
    listed_, outcome_, _, _ = graph.read_results(open(f"{root}/Hold.tsv").read().splitlines())
    expect("host: a held fixture is listed, not run", (sorted(test for test, _ in listed_), outcome_), (["HeldTests.T", "RunTests.T"], {"RunTests.T": "Passed"}))
    run("Ext")
    before = graph.read_results(run.lines)[1]
    version_file = os.path.join(project, "ProjectSettings/ProjectVersion.txt")
    version = None
    if os.path.isfile(version_file):
        import re
        match = re.search(r"m_EditorVersion: (\S+)", open(version_file, encoding="utf-8-sig").read())
        version = match.group(1) if match else None
    editor = graph.platform.editor_path(version or "", os.environ.get("UT_UNITY")) if version or os.environ.get("UT_UNITY") else None
    data = graph.platform.editor_data(editor) if editor else None
    graph.prune.UNITY = data if data and os.path.isfile(f"{data}/Resources/Scripting/il2cpp/build/deploy/Mono.Cecil.dll") else None
    if graph.prune.UNITY:
        stub = graph.stubs([f"{out}/UnityEngine.Native.dll"])[f"{out}/UnityEngine.Native.dll"]
        shutil.copyfile(stub, f"{out}/UnityEngine.Native.dll")
        run("Ext")
        # Newer runtimes can already pass Untaken with the original extern. Check the rewrite directly.
        expect("stubs: the extern becomes managed; only a taken call fails and names the engine method",
               (before["ExtTests.HasManagedBody"], before["ExtTests.Taken"], graph.read_results(run.lines)[1],
                graph.read_results(run.lines)[2]["ExtTests.Taken"]),
               ("Failed", "Failed", {"ExtTests.HasManagedBody": "Passed", "ExtTests.Untaken": "Passed", "ExtTests.Taken": "Failed"},
                "System.Security.SecurityException : ECall methods must be packaged into a system module. · at UnityEngine.Native.Guarded"))
    else:
        print("· stubs check skipped: no editor with il2cpp's Mono.Cecil")
    open(f"{root}/init.txt", "w").write("InitUtil\nInitTests\n")
    subprocess.run(["dotnet", host_dll, out, "InitTests", f"{root}/InitTests.tsv", "", "", "", f"{root}/init.txt"], capture_output=True, env=graph.HOST_ENV)
    lines = open(f"{root}/InitTests.tsv").read().splitlines()
    expect("host: a test-side assembly's InitializeOnLoad hooks run before the tests, a production one's do not; one that throws is told",
           (graph.read_results(lines)[1], [line for line in lines if line.startswith("init\t")]),
           ({"InitTests.HooksRan": "Passed", "InitTests.ProductionDidNot": "Passed"}, ["init\tHooks.Broken: Exception: broken hook"]))
    graph.OUT = root
    os.makedirs(f"{root}/results", exist_ok=True)
    node = [graph.test_node(name, host_dll, None) for name in ("Exit", "Tests")]
    hang, graph.HANG = graph.HANG, 3
    hung = graph.test_node("Hang", host_dll, None)
    graph.HANG = hang
    expect("test_node: a host whose output stands still is killed; the test in flight fails as a hang, the rest of the batch runs once",
           (hung[1], hung[2]["HangTests.A_Waits"], hung[3].startswith("crashed ×1: hung"),
            sum(line.startswith("Passed\tHangTests.B_After") for line in open(f"{root}/results/Hang.tsv"))),
           ({"HangTests.A_Waits": "Failed", "HangTests.B_After": "Passed", "OtherTests.T": "Passed"},
            "crashed the process: hung: no result in 3s", True, 1))
    graph.HELD = {"Hold": ["HeldTests"]}
    held_node = graph.test_node("Hold", host_dll, None)
    graph.HELD = {}
    expect("test_node: a held fixture's tests have no result, and that is no crash", (held_node[1], held_node[3]), ({"RunTests.T": "Passed"}, ""))
    expect("test_node: a process that exits 17 after its last test passed fails that test, and is told crashed; a clean one is not",
           [(each[1], bool(each[3])) for each in node], [({"ExitTests.T": "Failed"}, True), ({"FooTests.Bar": "Passed"}, False)])
    # UniTask's unobserved exception: Unity only logs it, its tests pass — so here: no crash, the test passes, and the
    # batch's line tells it (not as a crash note, which would send the assembly to Unity); a tab or newline in its message
    # stays in its one field, read as no result
    node, said = graph.test_node("Uni", host_dll, None), []
    say, graph.say = graph.say, said.append
    graph.report("Uni", [node], 0.0)
    assert not said
    graph.SHOW_DETAILS = True
    graph.report("Uni", [node], 0.0)
    graph.SHOW_DETAILS = False
    graph.say = say
    expect("host: an exception UniTask publishes from a finalizer does not take the process down; the batch line tells it",
           (node[1], node[3], "unobserved ×1: InvalidOperationException: never\\tawaited\\nhere" in said[0]), ({"UniTests.T": "Passed"}, "", True))

print("✓ kit-test host check" if not fails else "✗ kit-test host check")
sys.exit(fails)
