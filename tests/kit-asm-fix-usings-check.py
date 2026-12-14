#!/usr/bin/env python3
"""Exercise import detection and removal with the SDK compiler and the real IDE0005 analyzer."""
import os
from pathlib import Path
import runpy
import shutil
import tempfile

if not shutil.which("dotnet"):
    print("skipped: kit-asm fix using checks need the .NET SDK")
    raise SystemExit()

module = runpy.run_path(str(Path(__file__).resolve().parents[1] / "bin" / "kit-asm"))
asm = module["plan_remaining_usings"].__globals__
_, csc, analyzers = asm["sdk_roslyn"]()
packs = Path(csc).parents[4] / "packs" / "Microsoft.NETCore.App.Ref"
ref_dir = max(packs.glob("*/ref/net*"), key=lambda p: tuple(map(int, p.parents[1].name.split("-")[0].split("."))))
flags = ["-target:library", "-nostdlib", *(f'-r:"{p}"' for p in ref_dir.glob("*.dll"))]
with tempfile.TemporaryDirectory() as root:
    os.chdir(root)
    Path("Assets").mkdir()
    source = Path("Assets/Test.cs")
    source.write_text("""using System.Text;
using System.Globalization;
using UnityEngine;
using Specific;
using Fallback;
namespace Fixture {
    public static class Test {
        public static async System.Threading.Tasks.Task Check() {
            "text".Trim();
            await System.Threading.Tasks.Task.CompletedTask;
        }
        public static Marker CreateMarker() => new Marker();
        public static int Selected() => "text".SelectValue();
    }
}
""")
    Path("Assets/Extensions.cs").write_text("""
namespace UnityEngine {
    public class AsyncOperation {}
    public static class Extensions {
        public static object GetAwaiter(this AsyncOperation operation) => null;
    }
}
namespace Specific {
    public static class Extensions { public static int SelectValue(this string value) => 1; }
}
namespace Fallback {
    public class Marker {}
    public static class Extensions { public static int SelectValue(this object value) => 2; }
}
""")
    name = "Fixture"
    files = [str(p.resolve()) for p in Path("Assets").glob("*.cs")]
    asm.update(REPO=root, TMP=root, BASE=root, CSC=csc, DOTNET="dotnet", OURS={name: "Assets"},
               rsp_lines=lambda *args: (flags, files), input_snapshot=lambda _: {str(source): source.read_bytes()})
    ok, found, errors = asm["unused_usings"](name, csc, analyzers)
    assert ok and found == [(os.path.normpath(str(source)), 1), (os.path.normpath(str(source)), 2)], (found, errors)
    original = source.read_bytes()
    first_pass = {source.as_posix(): [1, 2]}
    assert not asm["apply_usings"](first_pass)
    after_first_pass = source.read_bytes()

    # Both versions compile with the same diagnostics, but the fallback calls a different method.
    parts = asm["rsp_lines"](name)
    before = asm["compile_signature"](name, parts, root)
    asm["write_edit"](source.as_posix(), after_first_pass, after_first_pass.decode().replace("using Specific;", ""))
    after = asm["compile_signature"](name, parts, root)
    assert before and after and before[0] != after[0] and before[1:] == after[1:]
    asm["write_edit"](source.as_posix(), source.read_bytes(), after_first_pass.decode())

    compared = []
    signature = asm["compile_signature"]
    def track_comparison(name, parts, directory, **kwargs):
        trial = next(Path(p) for p in parts[1] if Path(p).name == "Test.cs")
        compared.append(trial.read_text())
        return signature(name, parts, directory, **kwargs)
    asm["compile_signature"] = track_comparison
    asm["restore_edits"]()
    plan = asm["plan_remaining_usings"]({name: {"dir": "Assets"}}, [name], [source.as_posix()], {}, first_pass)
    assert source.read_bytes() == original
    assert not asm["apply_usings"](first_pass)
    asm["apply_remaining_usings"](plan)
    assert all("using Fallback;" in trial for trial in compared), "required type should be rejected before emit"
    assert any("using Specific;" not in trial for trial in compared), "overload change must reach the DLL comparison"
    assert plan == {name: [(source.as_posix(), 1, "using UnityEngine;")]}, plan
    assert asm["original_line"](source.as_posix(), 1, first_pass) == 3
    assert source.read_bytes() == after_first_pass.replace(b"using UnityEngine;" + os.linesep.encode(), b"")
    assert asm["restore_edits"]() == 1 and source.read_bytes() == original
    # One file can contain both removable and held imports. The editor import
    # also applies after #endif; an inactive sibling namespace is outside its scope.
    flags.append("-define:UNITY_EDITOR")
    conditional = """using System.Text;
namespace Safe {
#if UNITY_EDITOR
    using System.Linq;
#else
    using System.Threading;
#endif
    class Local {}
}
namespace Hidden {
#if MOBILE
    class Device { StringBuilder value; }
#endif
}
namespace Mixed {
#if UNITY_EDITOR
    using System.Collections.Generic;
#if MOBILE
    class Device { List<int> value; }
#endif
#endif
}
"""
    source.write_text(conditional)
    path = source.as_posix()
    plan = asm["plan_remaining_usings"]({name: {"dir": "Assets"}}, [name], [path], {}, {})
    assert plan == {name: [(path, 4, "using System.Linq;")]}, plan
    assert source.read_text() == conditional
    asm["apply_remaining_usings"](plan)
    assert source.read_text() == conditional.replace("    using System.Linq;\n", "")
    asm["restore_edits"]()
    # The same unqualified name resolves through an import only in the Player.
    source.write_text("using Fallback;\nnamespace Game {\n"
                      '/// <summary><see cref="MissingDocType"/></summary>\n'
                      "public class App { public Marker Get() => new Marker(); }\n}\n")
    Path("Assets/Extensions.cs").write_text("namespace Fallback { public class Marker {} }\n"
                                           "#if UNITY_EDITOR\nnamespace Game { public class Marker {} }\n#endif\n")
    info = {name: {"dir": "Assets"}}
    asm["DEPS"] = {name: set()}
    assert (path, 1) in asm["held_using_lines"]([(name, path, 1)], info)
    assert not asm["plan_remaining_usings"](info, [name], [path], {}, {})
    player = Path("Library/Bee/artifacts/100P.dag/Fixture.rsp")
    player.parent.mkdir(parents=True)
    player.write_text("\n".join([*flags[:-1], "-define:UNITY_STANDALONE", "-warnaserror+", *(f'"{f}"' for f in files)]))
    signature_with_docs = asm["compile_signature"](name, asm["profile_parts"](str(player), name)[:2], root)
    assert signature_with_docs and all(any(f"warning {code}" in line for line in signature_with_docs[2])
                                       for code in ("CS1591", "CS1574"))
    assert not asm["plan_remaining_usings"](info, [name], [path], {}, {})
    source.write_text("using System.Text;\n" + source.read_text())
    assert asm["plan_remaining_usings"](info, [name], [path], {}, {}) == {name: [(path, 1, "using System.Text;")]}
    # An old dependency DLL still contains a type that has since become Editor-only.
    dep = Path("Lib/Types.cs")
    dep.parent.mkdir()
    old = "namespace Game { public class Marker {} }"
    dep.write_text(old)
    dll = player.with_name("Types.ref.dll")
    assert asm["compile_run"]("Types", parts=(flags[:-1], [str(dep)]), output=str(dll))[0]
    dep.write_text("#if UNITY_EDITOR\n" + old + "\n#endif\nnamespace Lib { public class Common {} }\n")
    Path("Assets/Extensions.cs").write_text("namespace Fallback { public class Marker {} }\n")
    asm["OURS"]["Types"] = str(dep.parent)
    asm["DEPS"].update({name: {"Types"}, "Types": set()})
    player_flags = [*flags[:-1], "-define:UNITY_STANDALONE"]
    player.with_name("Types.rsp").write_text("\n".join([*player_flags, f'"{dep.as_posix()}"']))
    player.write_text("\n".join([*player_flags, f'-r:"{dll.as_posix()}"', *(f'"{f}"' for f in files)]))
    editor_dll = Path(root, "Types.dll")
    assert asm["compile_run"]("Types", parts=(flags, [str(dep)]), output=str(editor_dll))[0]
    flags.append(f'-r:"{editor_dll}"')
    assert asm["plan_remaining_usings"](info, [name], [path], {}, {}) == {name: [(path, 1, "using System.Text;")]}
    asm["EDITOR_ONLY"].add(name)
    assert not asm["held_using_lines"]([(name, path, 1)], info)
    os.chdir(Path(__file__).resolve().parents[1])
print("✓ fix removes grouped unused imports and the awaiter false negative, preserving overload resolution")
