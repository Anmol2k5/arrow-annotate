using System.IO;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using ArrowAnnotate.Core;

namespace ArrowAnnotate.Windows;

internal static class NativeSmokeTest
{
    private const int Width = 64;
    private const int Height = 40;
    private const string Instruction = "Mark the center • केंद्र";

    internal static int Run(bool useSystemClipboard)
    {
        if (useSystemClipboard &&
            !string.Equals(Environment.GetEnvironmentVariable("GITHUB_ACTIONS"), "true",
                StringComparison.OrdinalIgnoreCase))
        {
            Console.Error.WriteLine("System clipboard smoke is restricted to GitHub Actions.");
            return 64;
        }

        var root = Path.Combine(Path.GetTempPath(), "arrow-annotate-smoke-" + Guid.NewGuid().ToString("N"));
        try
        {
            Capture.VerifyGeometry();
            var canvas = new EditorCanvas();
            canvas.SetImage(FixtureImage());
            // Different aspect ratios exercise both scaling and vertical letterbox mapping.
            canvas.Measure(new Size(256, 240));
            canvas.Arrange(new Rect(0, 0, 256, 240));
            canvas.UpdateLayout();
            Expect(!canvas.TryBeginStroke(new Point(10, 20)), "Letterbox rejected");

            int changed = 0;
            canvas.DrawingChanged += () => changed++;
            canvas.CurrentTool = EditorCanvas.Tool.Arrow;
            Expect(canvas.TryBeginStroke(new Point(32, 120)), "Arrow starts on image");
            canvas.ContinueStroke(new Point(120, 120));
            canvas.FinishStroke(new Point(224, 120));
            Expect(changed == 1, "An annotation was recorded");
            canvas.CurrentTool = EditorCanvas.Tool.Box;
            Expect(canvas.TryBeginStroke(new Point(8, 48)), "Box starts on image");
            canvas.FinishStroke(new Point(24, 72));
            Expect(changed == 2, "A second annotation was recorded");
            canvas.Undo();
            Expect(changed == 3, "Undo removed the second annotation");

            var exported = canvas.Export();
            CheckBitmap(exported);
            var store = new CaptureStore(root);
            var saved = CaptureFile.Save(store, exported, Instruction);
            Expect(File.Exists(saved.ImagePath), "PNG was saved");
            var reopened = new CaptureStore(root).List().Single();
            Expect(reopened.Id == saved.Id && reopened.ImagePath == saved.ImagePath &&
                reopened.Instruction == Instruction && reopened.CreatedAt == saved.CreatedAt,
                "Capture reopened with identical metadata");
            CheckBitmap(CaptureFile.Read(reopened.ImagePath));

            string prompt = CaptureStore.FormatPrompt(reopened);
            Expect(prompt.Contains(Instruction, StringComparison.Ordinal) &&
                prompt.Contains(reopened.ImagePath, StringComparison.Ordinal), "Prompt includes image and instruction");
            var clipboard = CaptureClipboard.CreateData(exported, prompt);
            Expect(clipboard.GetText(TextDataFormat.UnicodeText) == prompt, "Clipboard Unicode text");
            CheckBitmap(clipboard.GetImage() ?? throw new InvalidOperationException("Missing clipboard image"));

            if (useSystemClipboard)
            {
                try
                {
                    CaptureClipboard.Copy(exported, prompt);
                    Expect(Clipboard.GetText(TextDataFormat.UnicodeText) == prompt, "System clipboard text");
                    var pasted = Clipboard.GetImage() ?? throw new InvalidOperationException("Missing system clipboard image");
                    CheckBitmap(pasted);
                }
                finally { Clipboard.Clear(); }
            }

            Expect(store.Delete(saved.Id), "Delete saved capture");
            Expect(store.List().Count == 0 && !File.Exists(saved.ImagePath), "Deletion persisted");
            Console.WriteLine("Arrow Annotate smoke passed: editor, pixels, storage, and clipboard data.");
            return 0;
        }
        catch (Exception error)
        {
            Console.Error.WriteLine(error);
            return 2;
        }
        finally
        {
            if (Directory.Exists(root))
            {
                try { Directory.Delete(root, recursive: true); }
                catch (IOException error) { Console.Error.WriteLine(error.Message); }
                catch (UnauthorizedAccessException error) { Console.Error.WriteLine(error.Message); }
            }
        }
    }

    private static BitmapSource FixtureImage()
    {
        var pixels = new byte[Width * Height * 4];
        Array.Fill(pixels, (byte)255);
        var image = BitmapSource.Create(Width, Height, 96, 96, PixelFormats.Bgra32, null, pixels, Width * 4);
        image.Freeze();
        return image;
    }

    private static void CheckBitmap(BitmapSource image)
    {
        Expect(image.PixelWidth == Width && image.PixelHeight == Height, "Original pixel dimensions preserved");
        var bgra = image.Format == PixelFormats.Bgra32 ? image :
            new FormatConvertedBitmap(image, PixelFormats.Bgra32, null, 0);
        var sample = new byte[4];
        bgra.CopyPixels(new Int32Rect(32, 20, 1, 1), sample, 4, 0);
        Expect(sample[2] >= 180 && sample[1] <= 130 && sample[0] <= 100 && sample[3] == 255,
            "Arrow stroke visibly changed the center pixel");
        bgra.CopyPixels(new Int32Rect(2, 5, 1, 1), sample, 4, 0);
        Expect(sample.All(channel => channel >= 240), "Undo restored the background pixel");
    }

    private static void Expect(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException("Arrow smoke failed: " + message);
    }
}
