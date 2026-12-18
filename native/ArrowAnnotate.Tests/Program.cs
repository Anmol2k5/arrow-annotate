using System;
using System.IO;
using System.Linq;
using ArrowAnnotate.Core;

var png = Convert.FromBase64String(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGMQMYr6DwACngGgfe0KRgAAAABJRU5ErkJggg==");
var sandbox = Path.Combine(Path.GetTempPath(), "arrow-native-tests-" + Guid.NewGuid().ToString("N"));
var root = Path.Combine(sandbox, "history");
Directory.CreateDirectory(sandbox);
var failed = 0;

void Run(string name, Action test)
{
    try
    {
        test();
        Console.WriteLine($"PASS {name}");
    }
    catch (Exception ex)
    {
        ++failed;
        Console.Error.WriteLine($"FAIL {name}: {ex}");
    }
}

static void Check(bool value, string message)
{
    if (!value)
        throw new InvalidOperationException(message);
}

try
{
    var sample = "Review the crop.\nPreserve the 150% scaling.";
    Run("Save and reopen a PNG and multiline instruction", () =>
    {
        var store = new CaptureStore(root);
        Check(store.List().Count == 0, "A fresh history should be empty.");
        var first = store.Save(png, sample);
        Check(!string.IsNullOrWhiteSpace(first.Id), "Capture ID is empty.");
        Check(first.CreatedAt > DateTimeOffset.MinValue, "Timestamp was not set.");
        Check(File.Exists(first.ImagePath), "The PNG path does not exist.");
        Check(File.ReadAllBytes(first.ImagePath).SequenceEqual(png), "Saved PNG bytes changed.");
        var reopened = new CaptureStore(root).List().Single();
        Check(reopened.Id == first.Id, "Capture ID changed on reopen.");
        Check(reopened.Instruction == sample, "The multiline instruction changed.");
        Check(File.ReadAllBytes(reopened.ImagePath).SequenceEqual(png), "Reopened PNG bytes changed.");
    });
    Run("Prompt contains instruction rather than discarding it", () =>
    {
        var store = new CaptureStore(Path.Combine(sandbox, "prompt"));
        var entry = store.Save(png, "Compare the yellow highlights.");
        var prompt = CaptureStore.FormatPrompt(entry);
        Check(prompt.Contains(entry.Instruction, StringComparison.Ordinal), "Instruction missing from prompt.");
        Check(CaptureStore.FormatPrompt(entry) == prompt, "Prompt format was not deterministic.");
    });
    Run("Invalid input and tampered metadata cannot expose a capture", () =>
    {
        var store = new CaptureStore(Path.Combine(sandbox, "corrupt"));
        try
        {
            store.Save([0, 1, 2], "Not a PNG");
            throw new InvalidOperationException("A non-PNG payload was accepted.");
        }
        catch (ArgumentException) { }
        Check(store.List().Count == 0, "Invalid input created a history entry.");
        var entry = store.Save(png, "Keep until metadata is changed.");
        var manifest = Path.Combine(Path.GetDirectoryName(entry.ImagePath)!, "capture.json");
        var data = File.ReadAllText(manifest).Replace("annotated.png", "../../../outside.png");
        File.WriteAllText(manifest, data);
        Check(store.List().Count == 0, "A tampered relative image path appeared in history.");
    });
    Run("Deleting one capture preserves unrelated captures and files", () =>
    {
        var path = Path.Combine(sandbox, "deletion");
        var store = new CaptureStore(path);
        var first = store.Save(png, "Delete this");
        var survivor = store.Save(png, "Keep this");
        Check(first.Id != survivor.Id, "Separate captures reused an ID.");
        Check(first.ImagePath != survivor.ImagePath, "Separate captures reused a PNG path.");
        var outside = Path.Combine(sandbox, "sentinel.txt");
        File.WriteAllText(outside, "keep");
        bool rejected = false;
        try
        {
            rejected = !store.Delete("../sentinel.txt");
        }
        catch (ArgumentException)
        {
            rejected = true;
        }
        Check(rejected, "A traversal ID was accepted.");
        Check(File.ReadAllText(outside) == "keep", "Deletion escaped history.");
        Check(store.Delete(first.Id), "Existing ID was not deleted.");
        Check(!File.Exists(first.ImagePath), "Deleted capture PNG still exists.");
        Check(!store.Delete(first.Id), "A second delete incorrectly reported success.");
        var reopened = new CaptureStore(path).List().Single();
        Check(reopened.Id == survivor.Id, "Wrong capture survived deletion.");
        Check(File.Exists(reopened.ImagePath), "Unrelated capture PNG was removed.");
    });
}
finally
{
    if (Directory.Exists(sandbox))
        Directory.Delete(sandbox, recursive: true);
}
Console.WriteLine(failed == 0 ? "All Arrow Annotate core smoke tests passed." : $"{failed} test(s) failed.");
return failed == 0 ? 0 : 1;
