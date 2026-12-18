using System.IO;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using ArrowAnnotate.Core;

namespace ArrowAnnotate.Windows;

internal static class CaptureFile
{
    internal static CaptureEntry Save(CaptureStore store, BitmapSource image, string instruction)
    {
        var encoder = new PngBitmapEncoder();
        encoder.Frames.Add(BitmapFrame.Create(image));
        using var png = new MemoryStream();
        encoder.Save(png);
        return store.Save(png.ToArray(), instruction.Trim());
    }

    internal static BitmapSource Read(string path)
    {
        using var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read);
        if (stream.Length > 80 * 1024 * 1024)
            throw new InvalidDataException("Choose an image below 80 MB.");
        var decoder = BitmapDecoder.Create(stream, BitmapCreateOptions.PreservePixelFormat,
            BitmapCacheOption.OnDemand);
        var frame = decoder.Frames[0];
        if ((long)frame.PixelWidth * frame.PixelHeight > 45_000_000)
            throw new InvalidDataException("Choose an image below 45 megapixels.");
        int stride = checked(frame.PixelWidth * 4);
        var pixels = new byte[checked(stride * frame.PixelHeight)];
        var converted = frame.Format == PixelFormats.Bgra32 ? (BitmapSource)frame :
            new FormatConvertedBitmap(frame, PixelFormats.Bgra32, null, 0);
        converted.CopyPixels(pixels, stride, 0);
        var image = BitmapSource.Create(frame.PixelWidth, frame.PixelHeight, 96, 96,
            PixelFormats.Bgra32, null, pixels, stride);
        image.Freeze();
        return image;
    }
}

internal static class CaptureClipboard
{
    internal static DataObject CreateData(BitmapSource image, string? prompt = null)
    {
        var data = new DataObject();
        if (prompt is not null) data.SetText(prompt, TextDataFormat.UnicodeText);
        data.SetImage(image);
        return data;
    }

    internal static void Copy(BitmapSource image, string? prompt = null) =>
        Clipboard.SetDataObject(CreateData(image, prompt), true);
}
