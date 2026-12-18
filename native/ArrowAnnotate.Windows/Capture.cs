using System;
using System.ComponentModel;
using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Input;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;

namespace ArrowAnnotate.Windows;

/// <summary>User-triggered, single-monitor selection from a single frozen desktop frame.</summary>
public static class Capture
{
    private static bool _selecting;

    /// <summary>Returns an unscaled crop in physical pixels, or null if the user cancels.</summary>
    public static BitmapSource? SelectRegion(Window? owner = null)
    {
        if (!OperatingSystem.IsWindows())
            throw new PlatformNotSupportedException("Desktop capture requires Windows.");
        (owner?.Dispatcher ?? Application.Current?.Dispatcher ?? Dispatcher.CurrentDispatcher).VerifyAccess();
        if (_selecting)
            return null;

        _selecting = true;
        var restore = owner is { IsVisible: true };
        var restoreFocus = owner is { IsActive: true };
        try
        {
            // Resolve this before hiding the app or creating the overlay. Win32 coordinates
            // match the capture DC when the process uses the PerMonitorV2 application manifest.
            var cursor = CaptureNativeMethods.CursorPosition();
            var monitor = CaptureNativeMethods.MonitorBounds(cursor);
            if (restore)
            {
                owner!.Hide();
                _ = CaptureNativeMethods.DwmFlush();
            }

            var screenshot = CaptureNativeMethods.ReadMonitor(monitor);
            var overlay = new SelectionWindow(monitor, screenshot);
            overlay.ShowDialog();
            return overlay.Selection;
        }
        finally
        {
            try
            {
                if (restore && !owner!.Dispatcher.HasShutdownStarted)
                {
                    // Cancelling while another app was active must not steal its focus.
                    var showActivated = owner.ShowActivated;
                    try
                    {
                        owner.ShowActivated = restoreFocus;
                        owner.Show();
                        if (restoreFocus)
                            owner.Activate();
                    }
                    finally
                    {
                        owner.ShowActivated = showActivated;
                    }
                }
            }
            finally
            {
                _selecting = false;
            }
        }
    }

    private sealed class SelectionWindow : Window
    {
        private readonly CaptureNativeMethods.ScreenRect _monitor;

        public SelectionWindow(CaptureNativeMethods.ScreenRect monitor, BitmapSource screenshot)
        {
            _monitor = monitor;
            Title = "Select a region – Esc to cancel";
            WindowStyle = WindowStyle.None;
            ResizeMode = ResizeMode.NoResize;
            WindowStartupLocation = WindowStartupLocation.Manual;
            ShowInTaskbar = false;
            Topmost = true;
            HorizontalContentAlignment = HorizontalAlignment.Stretch;
            VerticalContentAlignment = VerticalAlignment.Stretch;
            // Do not let a previous app window's ownership clip the selection to that monitor.
            // Start hidden/small at the intended location; position the HWND in raw pixels.
            Left = monitor.Left;
            Top = monitor.Top;
            Width = 1;
            Height = 1;
            var canvas = new SelectionSurface(monitor, screenshot, Complete);
            Content = canvas;
            SourceInitialized += (_, _) => PositionOverlay();
            Loaded += (_, _) =>
            {
                PositionOverlay();
                _ = Activate();
                _ = canvas.Focus();
            };
            DpiChanged += (_, _) => _ = Dispatcher.BeginInvoke(DispatcherPriority.Loaded,
                new Action(() => { if (IsVisible) PositionOverlay(); }));
            PreviewKeyDown += (_, e) =>
            {
                if (e.Key != Key.Escape)
                    return;
                e.Handled = true;
                Close();
            };
        }

        public BitmapSource? Selection { get; private set; }

        private void PositionOverlay()
        {
            var handle = new WindowInteropHelper(this).Handle;
            if (handle != IntPtr.Zero)
                _ = CaptureNativeMethods.SetWindowPos(handle, new IntPtr(-1), _monitor.Left, _monitor.Top,
                    _monitor.Width, _monitor.Height, 0x0010 | 0x0200);
        }

        private void Complete(BitmapSource crop)
        {
            Selection = crop;
            Close();
        }
    }

    private sealed class SelectionSurface : FrameworkElement
    {
        private static readonly SolidColorBrush Dim = FrozenBrush(Color.FromArgb(145, 0, 0, 0));
        private static readonly Pen Outline = FrozenPen(Color.FromRgb(83, 172, 255));
        private readonly CaptureNativeMethods.ScreenRect _monitor;
        private readonly BitmapSource _screenshot;
        private readonly Action<BitmapSource> _complete;
        private CaptureNativeMethods.ScreenPoint _start;
        private CaptureNativeMethods.ScreenPoint _end;
        private bool _dragging;

        public SelectionSurface(CaptureNativeMethods.ScreenRect monitor, BitmapSource screenshot, Action<BitmapSource> complete)
        {
            _monitor = monitor;
            _screenshot = screenshot;
            _complete = complete;
            Focusable = true;
            Cursor = Cursors.Cross;
            System.Windows.Automation.AutomationProperties.SetName(this,
                "Drag to select a screen region. Press Escape to cancel.");
        }

        protected override void OnRender(DrawingContext dc)
        {
            if (RenderSize.Width <= 0 || RenderSize.Height <= 0)
                return;
            var bounds = new Rect(RenderSize);
            dc.DrawImage(_screenshot, bounds);
            var crop = _dragging ? CropRectangle() : Int32Rect.Empty;
            if (crop.IsEmpty)
            {
                dc.DrawRectangle(Dim, null, bounds);
                return;
            }

            var xScale = bounds.Width / _monitor.Width;
            var yScale = bounds.Height / _monitor.Height;
            var selection = new Rect(crop.X * xScale, crop.Y * yScale, crop.Width * xScale, crop.Height * yScale);
            dc.DrawRectangle(Dim, null, new Rect(0, 0, bounds.Width, selection.Top));
            dc.DrawRectangle(Dim, null, new Rect(0, selection.Bottom, bounds.Width, Math.Max(0, bounds.Bottom - selection.Bottom)));
            dc.DrawRectangle(Dim, null, new Rect(0, selection.Top, selection.Left, selection.Height));
            dc.DrawRectangle(Dim, null, new Rect(selection.Right, selection.Top, Math.Max(0, bounds.Right - selection.Right), selection.Height));
            dc.DrawRectangle(null, Outline, selection);
        }

        protected override void OnMouseLeftButtonDown(MouseButtonEventArgs e)
        {
            if (_dragging || !CaptureNativeMethods.GetCursorPos(out var point))
                return;

            _start = _end = point;
            _ = Focus();
            _dragging = CaptureMouse();
            if (_dragging)
                e.Handled = true;
            InvalidateVisual();
        }

        protected override void OnMouseMove(MouseEventArgs e)
        {
            if (!_dragging || !CaptureNativeMethods.GetCursorPos(out var point))
                return;
            _end = point;
            InvalidateVisual();
        }

        protected override void OnMouseLeftButtonUp(MouseButtonEventArgs e)
        {
            if (!_dragging)
                return;
            var positioned = CaptureNativeMethods.GetCursorPos(out _end);
            var region = positioned ? CropRectangle() : Int32Rect.Empty;
            _dragging = false;
            ReleaseMouseCapture();
            e.Handled = true;
            if (region.Width < 2 || region.Height < 2)
            {
                InvalidateVisual();
                return;
            }

            var clipped = new CroppedBitmap(_screenshot, region);
            // Materialize just the selection; the result must not retain the original monitor image.
            var stride = checked(region.Width * 4);
            var pixels = new byte[checked(stride * region.Height)];
            clipped.CopyPixels(pixels, stride, 0);
            var result = BitmapSource.Create(region.Width, region.Height, 96, 96, PixelFormats.Bgr32, null, pixels, stride);
            result.Freeze();
            _complete(result);
        }

        protected override void OnLostMouseCapture(MouseEventArgs e)
        {
            base.OnLostMouseCapture(e);
            if (_dragging)
            {
                _dragging = false;
                InvalidateVisual();
            }
        }

        private Int32Rect CropRectangle()
        {
            var left = Math.Clamp(Math.Min(_start.X, _end.X), _monitor.Left, _monitor.Right);
            var right = Math.Clamp(Math.Max(_start.X, _end.X), _monitor.Left, _monitor.Right);
            var top = Math.Clamp(Math.Min(_start.Y, _end.Y), _monitor.Top, _monitor.Bottom);
            var bottom = Math.Clamp(Math.Max(_start.Y, _end.Y), _monitor.Top, _monitor.Bottom);
            return left == right || top == bottom ? Int32Rect.Empty :
                new Int32Rect(left - _monitor.Left, top - _monitor.Top, right - left, bottom - top);
        }

        private static SolidColorBrush FrozenBrush(Color color)
        {
            var brush = new SolidColorBrush(color);
            brush.Freeze();
            return brush;
        }

        private static Pen FrozenPen(Color color)
        {
            var pen = new Pen(FrozenBrush(color), 1);
            pen.Freeze();
            return pen;
        }

    }
}

/// <summary>Registers Ctrl+Shift+Space on the UI window; it never hooks or logs keystrokes.</summary>
public sealed class GlobalHotkey : IDisposable
{
    private const int Id = 0x4130; // Application-private RegisterHotKey identifier.
    private const int WmHotkey = 0x0312;
    private const uint ModShift = 0x0004;
    private const uint ModControl = 0x0002;
    private const uint ModNoRepeat = 0x4000;
    private const uint VkSpace = 0x20;
    private readonly Window _window;
    private readonly Action _callback;
    private HwndSource? _source;
    private IntPtr _handle;
    private bool _disposed;

    public GlobalHotkey(Window window, Action callback)
    {
        _window = window;
        _callback = callback;
        _window.Closed += OnClosed;
    }

    public bool Register()
    {
        _window.Dispatcher.VerifyAccess();
        ObjectDisposedException.ThrowIf(_disposed, this);
        if (_source is not null)
            return true;
        if (!OperatingSystem.IsWindows())
            return false;

        var handle = new WindowInteropHelper(_window).EnsureHandle();
        var source = HwndSource.FromHwnd(handle);
        if (source is null || !CaptureNativeMethods.RegisterHotKey(handle, Id, ModShift | ModControl | ModNoRepeat, VkSpace))
            return false;

        _handle = handle;
        _source = source;
        _source.AddHook(ProcessMessage);
        return true;
    }

    private IntPtr ProcessMessage(IntPtr hwnd, int message, IntPtr wParam, IntPtr lParam, ref bool handled)
    {
        if (!_disposed && message == WmHotkey && wParam.ToInt64() == Id)
        {
            handled = true;
            _ = _window.Dispatcher.BeginInvoke(DispatcherPriority.Normal,
                new Action(() => { if (!_disposed) _callback(); }));
        }
        return IntPtr.Zero;
    }

    private void OnClosed(object? sender, EventArgs e) => Dispose();

    public void Dispose()
    {
        _window.Dispatcher.VerifyAccess();
        if (_disposed)
            return;
        _disposed = true;
        _window.Closed -= OnClosed;
        if (_source is not null)
        {
            if (!_source.IsDisposed)
                _source.RemoveHook(ProcessMessage);
            _ = CaptureNativeMethods.UnregisterHotKey(_handle, Id);
            _source = null;
        }
    }
}

internal static class CaptureNativeMethods
{
    [StructLayout(LayoutKind.Sequential)]
    internal struct ScreenPoint
    {
        public int X;
        public int Y;
    }

    [StructLayout(LayoutKind.Sequential)]
    internal struct ScreenRect
    {
        public int Left;
        public int Top;
        public int Right;
        public int Bottom;
        public readonly int Width => Right - Left;
        public readonly int Height => Bottom - Top;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct MonitorInfo
    {
        public uint Size;
        public ScreenRect Monitor;
        public ScreenRect WorkArea;
        public uint Flags;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct BitmapInfoHeader
    {
        public uint Size;
        public int Width;
        public int Height;
        public ushort Planes;
        public ushort BitCount;
        public uint Compression;
        public uint ImageSize;
        public int XPelsPerMeter;
        public int YPelsPerMeter;
        public uint ColorsUsed;
        public uint ImportantColors;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct BitmapInfo
    {
        public BitmapInfoHeader Header;
        public uint Color;
    }

    internal static ScreenPoint CursorPosition() =>
        GetCursorPos(out var cursor) ? cursor : throw Win32Failure("Could not read the pointer position");

    internal static ScreenRect MonitorBounds(ScreenPoint cursor)
    {
        var monitor = MonitorFromPoint(cursor, 2); // MONITOR_DEFAULTTONEAREST
        if (monitor == IntPtr.Zero)
            throw new InvalidOperationException("No display is available for capture.");
        var info = new MonitorInfo { Size = (uint)Marshal.SizeOf<MonitorInfo>() };
        if (!GetMonitorInfo(monitor, ref info))
            throw Win32Failure("Could not read display bounds");
        return info.Monitor;
    }

    internal static BitmapSource ReadMonitor(ScreenRect rect)
    {
        var width = rect.Width;
        var height = rect.Height;
        if (width <= 0 || height <= 0)
            throw new InvalidOperationException("The selected display is empty.");
        var stride = checked(width * 4);
        var size = checked(stride * height);
        // Bound transient allocations if a display driver reports unreasonable dimensions.
        if (size > 256 * 1024 * 1024)
            throw new InvalidOperationException("The selected display is too large to capture.");

        var screen = GetDC(IntPtr.Zero);
        if (screen == IntPtr.Zero)
            throw Win32Failure("Could not access the desktop");
        IntPtr memory = IntPtr.Zero, bitmap = IntPtr.Zero, previous = IntPtr.Zero;
        try
        {
            memory = CreateCompatibleDC(screen);
            if (memory == IntPtr.Zero)
                throw Win32Failure("Could not create a capture surface");
            var info = new BitmapInfo
            {
                Header = new BitmapInfoHeader
                {
                    Size = (uint)Marshal.SizeOf<BitmapInfoHeader>(),
                    Width = width,
                    Height = -height, // Top-down rows.
                    Planes = 1,
                    BitCount = 32,
                    ImageSize = (uint)size,
                },
            };
            bitmap = CreateDIBSection(screen, ref info, 0, out var bits, IntPtr.Zero, 0);
            if (bitmap == IntPtr.Zero || bits == IntPtr.Zero)
                throw Win32Failure("Could not allocate the screenshot buffer");
            previous = SelectObject(memory, bitmap);
            if (previous == IntPtr.Zero || previous == new IntPtr(-1))
                throw Win32Failure("Could not prepare the screenshot buffer");
            const uint srcCopyAndCaptureBlt = 0x00CC0020 | 0x40000000;
            if (!BitBlt(memory, 0, 0, width, height, screen, rect.Left, rect.Top, srcCopyAndCaptureBlt))
                throw Win32Failure("Screen capture failed");
            if (!GdiFlush())
                throw Win32Failure("Could not finish screen capture");

            // Copy before deleting the DIB; Bgr32 ignores undefined alpha bytes from the DC.
            var pixels = new byte[size];
            Marshal.Copy(bits, pixels, 0, size);
            var image = BitmapSource.Create(width, height, 96, 96, PixelFormats.Bgr32, null, pixels, stride);
            image.Freeze();
            return image;
        }
        finally
        {
            if (previous != IntPtr.Zero && previous != new IntPtr(-1))
                _ = SelectObject(memory, previous);
            if (bitmap != IntPtr.Zero)
                _ = DeleteObject(bitmap);
            if (memory != IntPtr.Zero)
                _ = DeleteDC(memory);
            _ = ReleaseDC(IntPtr.Zero, screen);
        }
    }

    private static Win32Exception Win32Failure(string message) =>
        new(Marshal.GetLastWin32Error(), message);

    [DllImport("user32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    internal static extern bool GetCursorPos(out ScreenPoint point);

    [DllImport("user32.dll")]
    private static extern IntPtr MonitorFromPoint(ScreenPoint point, uint flags);

    [DllImport("user32.dll", EntryPoint = "GetMonitorInfoW", ExactSpelling = true, SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool GetMonitorInfo(IntPtr monitor, ref MonitorInfo info);

    [DllImport("user32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    internal static extern bool SetWindowPos(IntPtr window, IntPtr insertAfter, int x, int y, int width, int height, uint flags);

    [DllImport("dwmapi.dll")]
    internal static extern int DwmFlush();

    [DllImport("user32.dll")]
    private static extern IntPtr GetDC(IntPtr window);

    [DllImport("user32.dll")]
    private static extern int ReleaseDC(IntPtr window, IntPtr dc);

    [DllImport("gdi32.dll")]
    private static extern IntPtr CreateCompatibleDC(IntPtr source);

    [DllImport("gdi32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool DeleteDC(IntPtr dc);

    [DllImport("gdi32.dll", SetLastError = true)]
    private static extern IntPtr CreateDIBSection(IntPtr dc, ref BitmapInfo info, uint usage, out IntPtr bits, IntPtr section, uint offset);

    [DllImport("gdi32.dll")]
    private static extern IntPtr SelectObject(IntPtr dc, IntPtr obj);

    [DllImport("gdi32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool DeleteObject(IntPtr obj);

    [DllImport("gdi32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool BitBlt(IntPtr dest, int x, int y, int width, int height, IntPtr src, int srcX, int srcY, uint rasterOp);

    [DllImport("gdi32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool GdiFlush();

    [DllImport("user32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    internal static extern bool RegisterHotKey(IntPtr window, int id, uint modifiers, uint key);

    [DllImport("user32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    internal static extern bool UnregisterHotKey(IntPtr window, int id);
}
