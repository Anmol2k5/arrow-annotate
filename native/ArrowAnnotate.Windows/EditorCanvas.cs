using System.Windows;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Imaging;

namespace ArrowAnnotate.Windows;

internal sealed class EditorCanvas : FrameworkElement
{
    private readonly List<Stroke> _strokes = new();
    private Stroke? _active;
    private BitmapSource? _image;

    internal enum Tool { Pen, Box, Arrow }
    private sealed record Stroke(Tool Kind, List<Point> Points);

    internal Tool CurrentTool { get; set; }
    internal bool HasImage => _image is not null;
    internal event Action? DrawingChanged;

    internal EditorCanvas()
    {
        Focusable = true;
        Cursor = Cursors.Cross;
        ClipToBounds = true;
        SnapsToDevicePixels = true;
        AutomationPropertiesSetup();
    }

    private void AutomationPropertiesSetup() =>
        System.Windows.Automation.AutomationProperties.SetName(this, "Screenshot annotation canvas");

    internal void SetImage(BitmapSource image)
    {
        _image = image;
        _strokes.Clear();
        _active = null;
        if (IsMouseCaptured) ReleaseMouseCapture();
        InvalidateVisual();
    }

    internal void ClearImage()
    {
        _image = null;
        _strokes.Clear();
        _active = null;
        if (IsMouseCaptured) ReleaseMouseCapture();
        InvalidateVisual();
    }

    internal void Undo()
    {
        if (_strokes.Count == 0) return;
        _strokes.RemoveAt(_strokes.Count - 1);
        InvalidateVisual();
        DrawingChanged?.Invoke();
    }

    private Rect ImageRect()
    {
        if (_image is null || ActualWidth <= 0 || ActualHeight <= 0) return Rect.Empty;
        double scale = Math.Min(ActualWidth / _image.PixelWidth, ActualHeight / _image.PixelHeight);
        double w = _image.PixelWidth * scale;
        double h = _image.PixelHeight * scale;
        return new Rect((ActualWidth - w) / 2, (ActualHeight - h) / 2, w, h);
    }

    private Point ImagePoint(Point p, Rect rect)
    {
        if (_image is null || rect.Width <= 0 || rect.Height <= 0) return new Point();
        return new Point(
            Math.Clamp((p.X - rect.Left) * _image.PixelWidth / rect.Width, 0, _image.PixelWidth),
            Math.Clamp((p.Y - rect.Top) * _image.PixelHeight / rect.Height, 0, _image.PixelHeight));
    }

    internal bool TryBeginStroke(Point p)
    {
        var rect = ImageRect();
        if (_image is null || rect.IsEmpty || !rect.Contains(p)) return false;
        var target = ImagePoint(p, rect);
        _active = new Stroke(CurrentTool, new List<Point> { target, target });
        InvalidateVisual();
        return true;
    }

    internal void ContinueStroke(Point p)
    {
        if (_active is null) return;
        var rect = ImageRect();
        if (rect.IsEmpty) return;
        var target = ImagePoint(p, rect);
        var points = _active.Points;
        if (_active.Kind == Tool.Pen)
        {
            if ((target - points[^1]).Length >= 0.5) points.Add(target);
        }
        else points[^1] = target;
        InvalidateVisual();
    }

    internal void FinishStroke(Point p)
    {
        if (_active is null) return;
        ContinueStroke(p);
        var stroke = _active;
        _active = null;
        if (stroke.Kind == Tool.Pen || (stroke.Points[0] - stroke.Points[^1]).Length >= 2)
        {
            _strokes.Add(stroke);
            DrawingChanged?.Invoke();
        }
        InvalidateVisual();
    }

    protected override void OnMouseLeftButtonDown(MouseButtonEventArgs e)
    {
        if (!ImageRect().Contains(e.GetPosition(this))) return;
        Focus();
        if (!CaptureMouse()) return;
        if (!TryBeginStroke(e.GetPosition(this)))
        {
            ReleaseMouseCapture();
            return;
        }
        e.Handled = true;
    }

    protected override void OnMouseMove(MouseEventArgs e)
    {
        if (_active is null || !IsMouseCaptured) return;
        ContinueStroke(e.GetPosition(this));
        e.Handled = true;
    }

    protected override void OnMouseLeftButtonUp(MouseButtonEventArgs e)
    {
        if (_active is null) return;
        FinishStroke(e.GetPosition(this));
        ReleaseMouseCapture();
        e.Handled = true;
    }

    protected override void OnLostMouseCapture(MouseEventArgs e)
    {
        base.OnLostMouseCapture(e);
        _active = null;
        InvalidateVisual();
    }

    protected override void OnRender(DrawingContext drawingContext)
    {
        drawingContext.DrawRectangle(
            SystemColors.ControlDarkBrush, null, new Rect(0, 0, ActualWidth, ActualHeight));
        var rect = ImageRect();
        if (_image is null || rect.IsEmpty) return;
        drawingContext.PushClip(new RectangleGeometry(rect));
        drawingContext.PushTransform(new MatrixTransform(
            rect.Width / _image.PixelWidth, 0, 0, rect.Height / _image.PixelHeight, rect.X, rect.Y));
        DrawImage(drawingContext, preview: true);
        drawingContext.Pop();
        drawingContext.Pop();
    }

    private void DrawImage(DrawingContext context, bool preview)
    {
        if (_image is null) return;
        context.DrawImage(_image, new Rect(0, 0, _image.PixelWidth, _image.PixelHeight));
        double width = Math.Clamp(Math.Min(_image.PixelWidth, _image.PixelHeight) * 0.006, 3, 11);
        var halo = RoundedPen(Brushes.Black, width + 2);
        var fore = RoundedPen(Brushes.OrangeRed, width);
        foreach (var stroke in _strokes)
        {
            DrawStroke(context, halo, stroke);
            DrawStroke(context, fore, stroke);
        }
        if (preview && _active is not null)
        {
            DrawStroke(context, halo, _active);
            DrawStroke(context, fore, _active);
        }
    }

    private static Pen RoundedPen(Brush brush, double width)
    {
        var pen = new Pen(brush, width)
        {
            StartLineCap = PenLineCap.Round,
            EndLineCap = PenLineCap.Round,
            LineJoin = PenLineJoin.Round
        };
        pen.Freeze();
        return pen;
    }

    private static void DrawStroke(DrawingContext context, Pen pen, Stroke stroke)
    {
        var start = stroke.Points[0];
        var end = stroke.Points[^1];
        if (stroke.Kind == Tool.Box)
        {
            context.DrawRectangle(null, pen, new Rect(start, end));
            return;
        }
        if (stroke.Kind == Tool.Arrow)
        {
            var direction = end - start;
            double length = direction.Length;
            if (length < 2) return;
            direction /= length;
            var normal = new Vector(-direction.Y, direction.X);
            double size = Math.Min(length / 2, Math.Max(12, pen.Thickness * 4));
            var mid = end - direction * size;
            context.DrawLine(pen, start, end);
            context.DrawLine(pen, end, mid + normal * (size / 2));
            context.DrawLine(pen, end, mid - normal * (size / 2));
            return;
        }
        if (stroke.Points.Count <= 2 && start == end)
        {
            context.DrawEllipse(pen.Brush, null, start, pen.Thickness / 2, pen.Thickness / 2);
            return;
        }
        var geometry = new StreamGeometry();
        using (var builder = geometry.Open())
        {
            builder.BeginFigure(start, isFilled: false, isClosed: false);
            builder.PolyLineTo(stroke.Points.GetRange(1, stroke.Points.Count - 1), true, false);
        }
        geometry.Freeze();
        context.DrawGeometry(null, pen, geometry);
    }

    internal BitmapSource Export()
    {
        if (_image is null) throw new InvalidOperationException("Capture or open an image first.");
        if (_strokes.Count == 0) return _image;
        var visual = new DrawingVisual();
        using (var context = visual.RenderOpen()) DrawImage(context, preview: false);
        var bitmap = new RenderTargetBitmap(_image.PixelWidth, _image.PixelHeight, 96, 96, PixelFormats.Pbgra32);
        bitmap.Render(visual);
        bitmap.Freeze();
        return bitmap;
    }
}
