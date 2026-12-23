// Select NUnit fixtures from the current source graph. Project-to-project references stay
// in memory so a previous branch's DLL cannot hide a new type, test or inheritance edge.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.Json;
using System.Threading.Tasks;
using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp;
using Microsoft.CodeAnalysis.CSharp.Syntax;

record Project(string[] Files, string[] References, string[] Dependencies, string[] Defines, string[] Fixtures);
record Request(Dictionary<string, Project> Projects, Dictionary<string, string> Changes);

class TypeSelection
{
    readonly Request request;
    readonly Dictionary<string, PortableExecutableReference> metadata = new();
    readonly Dictionary<string, CSharpCompilation> compilations = new();
    readonly HashSet<string> changes = new();
    readonly Dictionary<INamedTypeSymbol, bool> affected = new(SymbolEqualityComparer.Default);
    readonly Dictionary<INamedTypeSymbol, bool> uses = new(SymbolEqualityComparer.Default);

    TypeSelection(Request input) => request = input;

    TypeSelection(TypeSelection shared)
    {
        request = shared.request;
        compilations = shared.compilations;
        changes = shared.changes;
    }

    CSharpCompilation Compile(string name)
    {
        if (compilations.TryGetValue(name, out var known))
            return known;

        var project = request.Projects[name];
        var options = CSharpParseOptions.Default.WithPreprocessorSymbols(project.Defines);
        var trees = project.Files.AsParallel().AsOrdered().WithDegreeOfParallelism(6)
            .Select(path => CSharpSyntaxTree.ParseText(File.ReadAllText(path), options, path)).ToArray();
        var references = new List<MetadataReference>();
        foreach (var path in project.References)
        {
            if (!metadata.TryGetValue(path, out var reference))
                metadata[path] = reference = MetadataReference.CreateFromFile(path);
            references.Add(reference);
        }
        foreach (var dependency in project.Dependencies)
            references.Add(Compile(dependency).ToMetadataReference());

        return compilations[name] = CSharpCompilation.Create(name, trees, references,
            new CSharpCompilationOptions(OutputKind.DynamicallyLinkedLibrary, allowUnsafe: true));
    }

    static string Key(INamedTypeSymbol type) =>
        type.ContainingAssembly.Name + ":" + type.OriginalDefinition.ToDisplayString(SymbolDisplayFormat.FullyQualifiedFormat);

    void ReadChanges()
    {
        foreach (var compilation in compilations.Values)
        foreach (var tree in compilation.SyntaxTrees)
        {
            if (!request.Changes.TryGetValue(tree.FilePath, out var before))
                continue;
            var current = tree.GetCompilationUnitRoot();
            var old = CSharpSyntaxTree.ParseText(before, (CSharpParseOptions)tree.Options).GetCompilationUnitRoot();
            var model = compilation.GetSemanticModel(tree);
            var previous = TopLevelTypes(old);
            var declarations = TopLevelTypes(current);
            bool fileChanged = false;
            foreach (var declaration in declarations)
            {
                var symbol = model.GetDeclaredSymbol(declaration);
                if (symbol == null)
                    throw new InvalidDataException("Unresolved declaration in " + tree.FilePath);
                if (!previous.Any(t => SyntaxFactory.AreEquivalent(t, declaration)))
                {
                    changes.Add(Key(symbol));
                    fileChanged = true;
                }
            }
            // Namespace and import edits can change binding without editing a declaration.
            if (!fileChanged && !SyntaxFactory.AreEquivalent(old, current))
                foreach (var declaration in declarations)
                    changes.Add(Key(model.GetDeclaredSymbol(declaration)));
            if (declarations.Count == 0 || current.ContainsDiagnostics ||
                previous.Any(t => !declarations.Any(d => d.Identifier.ValueText == t.Identifier.ValueText)))
                throw new InvalidDataException("Removed or unsupported declaration in " + tree.FilePath);
        }
    }

    static List<BaseTypeDeclarationSyntax> TopLevelTypes(CompilationUnitSyntax file) =>
        file.DescendantNodes().OfType<BaseTypeDeclarationSyntax>()
            .Where(t => t.Parent is not TypeDeclarationSyntax).ToList();

    // Resolve base types in the declaring compilation. A test can use a derived
    // class without referencing the assembly that declares its base.
    INamedTypeSymbol Definition(INamedTypeSymbol type)
    {
        if (type == null || type.TypeKind == TypeKind.Error || type.ContainingAssembly == null ||
            !compilations.TryGetValue(type.ContainingAssembly.Name, out var compilation))
            return null;
        var definition = type.OriginalDefinition;
        if (SymbolEqualityComparer.Default.Equals(definition.ContainingAssembly, compilation.Assembly))
            return definition;
        var syntax = definition.DeclaringSyntaxReferences.FirstOrDefault();
        return syntax == null ? definition :
            compilation.GetSemanticModel(syntax.SyntaxTree).GetDeclaredSymbol(syntax.GetSyntax()) as INamedTypeSymbol;
    }

    bool Affected(INamedTypeSymbol type)
    {
        if (type == null || type.TypeKind == TypeKind.Error || type.ContainingAssembly == null ||
            !compilations.ContainsKey(type.ContainingAssembly.Name))
            return false;
        var key = type.OriginalDefinition;
        if (affected.TryGetValue(key, out var found))
            return found;
        affected[key] = false;
        var definition = Definition(type);
        return affected[key] = changes.Contains(Key(key)) || Affected(definition.BaseType) ||
            definition.Interfaces.Any(Affected) || Affected(definition.ContainingType);
    }

    bool UsesChange(INamedTypeSymbol type)
    {
        if (type == null || type.ContainingAssembly == null ||
            !compilations.TryGetValue(type.ContainingAssembly.Name, out var compilation))
            return false;
        var key = type.OriginalDefinition;
        if (uses.TryGetValue(key, out var found))
            return found;
        uses[key] = false;
        var definition = Definition(type);
        if (Affected(type) || UsesChange(definition.BaseType))
            return uses[key] = true;

        foreach (var part in definition.DeclaringSyntaxReferences)
        {
            var model = compilation.GetSemanticModel(part.SyntaxTree);
            foreach (var node in part.GetSyntax().DescendantNodes().OfType<SimpleNameSyntax>())
            {
                var symbol = model.GetSymbolInfo(node).Symbol;
                if (symbol is IAliasSymbol alias)
                    symbol = alias.Target;
                if (Affected(symbol as INamedTypeSymbol) || Affected(symbol?.ContainingType) ||
                    Affected(model.GetTypeInfo(node).Type as INamedTypeSymbol))
                    return uses[key] = true;
            }
        }
        return false;
    }

    static bool TestAttribute(AttributeData attribute) => attribute.AttributeClass?.Name is
        "TestAttribute" or "TestCaseAttribute" or "TestCaseSourceAttribute" or "UnityTestAttribute"
        or "TestFixtureAttribute" or "TestFixtureSourceAttribute" or "TheoryAttribute";

    bool Fixture(INamedTypeSymbol type)
    {
        for (var part = type; part != null; part = Definition(part.BaseType))
            if (part.GetAttributes().Any(TestAttribute) || part.GetMembers().OfType<IMethodSymbol>()
                .Any(method => method.GetAttributes().Any(TestAttribute)))
                return true;
        return false;
    }

    Dictionary<string, HashSet<string>> Select()
    {
        var tests = request.Projects.Where(pair => pair.Value.Fixtures != null).ToList();
        foreach (var pair in tests)
            Compile(pair.Key);
        ReadChanges();
        var selected = new Dictionary<string, HashSet<string>>();
        Parallel.ForEach(tests, new ParallelOptions { MaxDegreeOfParallelism = 6 }, pair =>
        {
            var (name, project) = pair;
            var worker = new TypeSelection(this);
            var known = project.Fixtures.ToHashSet();
            var compilation = compilations[name];
            var matches = new HashSet<string>();
            foreach (var tree in compilation.SyntaxTrees)
            {
                var model = compilation.GetSemanticModel(tree);
                foreach (var declaration in tree.GetRoot().DescendantNodes().OfType<TypeDeclarationSyntax>())
                {
                    var type = model.GetDeclaredSymbol(declaration);
                    if (type == null || type.IsAbstract && !type.IsStatic)
                        continue;
                    string fullName = type.ToDisplayString();
                    if ((known.Contains(fullName) || worker.Fixture(type)) && worker.UsesChange(type))
                    {
                        if (type.IsGenericType || type.ContainingType != null)
                            throw new InvalidDataException("Unsupported fixture name " + fullName);
                        matches.Add(fullName);
                    }
                }
            }
            if (matches.Count != 0)
                lock (selected) selected.Add(name, matches);
        });
        return selected;
    }

    static void Main()
    {
        var input = JsonSerializer.Deserialize<Request>(Console.In.ReadToEnd());
        Console.WriteLine(JsonSerializer.Serialize(new TypeSelection(input).Select()));
    }
}
