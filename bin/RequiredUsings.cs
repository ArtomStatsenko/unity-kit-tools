using System;
using System.Collections.Immutable;
using System.IO;
using System.Linq;
using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp;
using Microsoft.CodeAnalysis.CSharp.Syntax;
using Microsoft.CodeAnalysis.Diagnostics;
using Microsoft.CodeAnalysis.Text;

// A rejection filter only. kit-asm still compares emitted DLLs for every edit it accepts.
[DiagnosticAnalyzer(LanguageNames.CSharp)]
public sealed class RequiredUsings : DiagnosticAnalyzer
{
    private static readonly DiagnosticDescriptor Required = new DiagnosticDescriptor(
        "KITASM001", "Required import", "{0} {1}", "Compilation", DiagnosticSeverity.Warning, true);

    private static readonly DiagnosticDescriptor Covered = new DiagnosticDescriptor(
        "KITASM002", "Covered import", "{0} {1}", "Compilation", DiagnosticSeverity.Warning, true);

    public override ImmutableArray<DiagnosticDescriptor> SupportedDiagnostics => ImmutableArray.Create(Required, Covered);

    public override void Initialize(AnalysisContext context)
    {
        context.ConfigureGeneratedCodeAnalysis(GeneratedCodeAnalysisFlags.None);
        context.RegisterCompilationAction(Check);
    }

    // An import can only matter in a configuration that actually contains it. In each such
    // configuration require the same code in its namespace (or compilation unit).
    private static bool CoversImport(SyntaxNode root, UsingDirectiveSyntax import)
    {
        var token = root.FindToken(import.SpanStart);
        if (root.FindTrivia(import.SpanStart).IsKind(SyntaxKind.DisabledTextTrivia))
            return true;
        if (token.SpanStart != import.SpanStart)
            return false;
        var other = token.Parent as UsingDirectiveSyntax;
        return other != null && other.Parent.IsEquivalentTo(import.Parent);
    }

    private static SyntaxNode[] OtherConfigurations(SyntaxTree tree, System.Threading.CancellationToken cancel)
    {
        var options = (CSharpParseOptions)tree.Options;
        var symbols = tree.GetRoot(cancel).DescendantTrivia()
            .Select(t => t.GetStructure()).OfType<ConditionalDirectiveTriviaSyntax>()
            .SelectMany(d => d.Condition.DescendantNodesAndSelf().OfType<IdentifierNameSyntax>())
            .Select(n => n.Identifier.ValueText).Distinct().ToArray();
        // Bound the combination count; imports without a coverage proof stay in the file.
        if (symbols.Length > 5)
            return null;
        var fixedSymbols = options.PreprocessorSymbolNames.Except(symbols).ToArray();
        var text = tree.GetText(cancel);
        return Enumerable.Range(0, 1 << symbols.Length)
            .Select(mask => fixedSymbols.Concat(symbols.Where((s, i) => (mask & (1 << i)) != 0)))
            .Select(defines => CSharpSyntaxTree.ParseText(text, options.WithPreprocessorSymbols(defines),
                tree.FilePath, cancellationToken: cancel).GetRoot(cancel)).ToArray();
    }

    private static void Check(CompilationAnalysisContext context)
    {
        var manifest = context.Options.AdditionalFiles.Last(f => Path.GetFileName(f.Path) == "kit-asm-usings.txt");
        var trees = context.Compilation.SyntaxTrees.ToDictionary(tree => tree.FilePath, StringComparer.Ordinal);
        var cancel = context.CancellationToken;
        int file = 0;
        foreach (var row in manifest.GetText(cancel).Lines)
        {
            var fields = row.ToString().Split('\t');
            if (fields.Length > 1 && trees.TryGetValue(fields[0], out var tree))
            {
                var source = tree.GetText(cancel);
                var root = tree.GetRoot(cancel);
                var conditional = fields[1] == "conditional";
                var alternatives = conditional ? OtherConfigurations(tree, cancel) : null;
                foreach (var field in fields.Skip(conditional ? 2 : 1))
                {
                    int index = int.Parse(field, System.Globalization.CultureInfo.InvariantCulture);
                    if (conditional)
                    {
                        var line = source.Lines[index];
                        var start = line.Start + line.ToString().TakeWhile(char.IsWhiteSpace).Count();
                        var import = root.FindToken(start).Parent as UsingDirectiveSyntax;
                        if (import == null || import.SpanStart != start || !line.Span.Contains(import.Span) ||
                            alternatives == null || !alternatives.All(r => CoversImport(r, import)))
                            continue;
                        context.ReportDiagnostic(Diagnostic.Create(Covered, Location.None, file, index));
                    }
                    var edited = tree.WithChangedText(source.WithChanges(new TextChange(source.Lines[index].Span, "")));
                    var trial = context.Compilation.ReplaceSyntaxTree(tree, edited);
                    if (trial.GetSemanticModel(edited).GetDiagnostics(cancellationToken: cancel)
                        .Any(d => d.Severity == DiagnosticSeverity.Error))
                        context.ReportDiagnostic(Diagnostic.Create(Required, Location.None, file, index));
                }
            }
            file++;
        }
    }
}
