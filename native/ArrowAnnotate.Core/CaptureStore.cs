using System.Text.Json;

namespace ArrowAnnotate.Core;

public sealed record CaptureEntry(string Id, DateTimeOffset CreatedAt, string Instruction, string ImagePath);

public sealed class CaptureStore
{
    private static readonly byte[] PngSignature = [137, 80, 78, 71, 13, 10, 26, 10];
    private const string ImageName = "annotated.png";
    private const string MetadataName = "capture.json";
    private readonly string _root;

    public CaptureStore(string root)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(root);
        _root = Path.GetFullPath(root);
    }

    public CaptureEntry Save(byte[] png, string instruction)
    {
        ArgumentNullException.ThrowIfNull(png);
        ArgumentNullException.ThrowIfNull(instruction);
        if (!png.AsSpan().StartsWith(PngSignature))
            throw new ArgumentException("Expected an encoded PNG image.", nameof(png));
        var id = Guid.NewGuid().ToString("N");
        var final = Path.Combine(_root, id);
        var pending = Path.Combine(_root, ".pending-" + id);
        var meta = new CaptureEntry(id, DateTimeOffset.UtcNow, instruction, ImageName);
        Directory.CreateDirectory(pending);
        try
        {
            WriteFile(Path.Combine(pending, ImageName), png);
            WriteFile(Path.Combine(pending, MetadataName), JsonSerializer.SerializeToUtf8Bytes(meta));
            Directory.Move(pending, final);
        }
        finally
        {
            TryDeleteDirectory(pending);
        }
        return meta with { ImagePath = Path.Combine(final, ImageName) };
    }

    public IReadOnlyList<CaptureEntry> List()
    {
        if (!Directory.Exists(_root)) return Array.Empty<CaptureEntry>();
        var captures = new List<CaptureEntry>();
        foreach (var folder in Directory.EnumerateDirectories(_root))
        {
            var id = Path.GetFileName(folder);
            if (!IsId(id)) continue;
            try
            {
                if (IsLink(folder)) continue;
                var manifest = Path.Combine(folder, MetadataName);
                var image = Path.Combine(folder, ImageName);
                if (IsLink(manifest) || IsLink(image)) continue;
                using var bytes = File.OpenRead(manifest);
                var meta = JsonSerializer.Deserialize<CaptureEntry>(bytes);
                if (meta is null || meta.Id != id || meta.ImagePath != ImageName || meta.Instruction is null)
                    continue;
                captures.Add(meta with { ImagePath = image });
            }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException or JsonException)
            {
                // Incomplete or corrupt entries are not exposed through List.
            }
        }
        return captures.OrderByDescending(e => e.CreatedAt).ThenBy(e => e.Id, StringComparer.Ordinal).ToArray();
    }

    public bool Delete(string id)
    {
        if (!IsId(id)) return false;
        var path = Path.Combine(_root, id);
        if (!Directory.Exists(path) || IsLink(path)) return false;
        var trash = Path.Combine(_root, ".deleting-" + Guid.NewGuid().ToString("N"));
        try { Directory.Move(path, trash); }
        catch (DirectoryNotFoundException) { return false; }
        Directory.Delete(trash, recursive: true);
        return true;
    }

    public static string FormatPrompt(CaptureEntry entry)
    {
        ArgumentNullException.ThrowIfNull(entry);
        return "# Arrow Annotate" + Environment.NewLine + Environment.NewLine
             + "Image: " + entry.ImagePath + Environment.NewLine + Environment.NewLine
             + "## Instruction" + Environment.NewLine + entry.Instruction.Trim() + Environment.NewLine;
    }

    private static bool IsId(string? id) => Guid.TryParseExact(id, "N", out var value)
        && string.Equals(id, value.ToString("N"), StringComparison.Ordinal);
    private static bool IsLink(string path) => (File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0;

    private static void WriteFile(string path, byte[] bytes)
    {
        using var file = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None);
        file.Write(bytes);
        file.Flush(flushToDisk: true);
    }

    private static void TryDeleteDirectory(string path)
    {
        try { if (Directory.Exists(path)) Directory.Delete(path, recursive: true); }
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
    }
}
