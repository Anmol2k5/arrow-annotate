using System.ComponentModel;
using System.IO;
using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using ArrowAnnotate.Core;
using Microsoft.Win32;

namespace ArrowAnnotate.Windows;

public sealed class MainWindow : Window
{
    private readonly EditorCanvas _canvas = new();
    private readonly Grid _canvasHost = new();
    private readonly TextBox _instruction = new();
    private readonly ListBox _history = new();
    private readonly TextBlock _status = new();
    private readonly TextBlock _imageInfo = new();
    private readonly TextBlock _empty = new();
    private readonly Button _save = new();
    private readonly Button _copy = new();
    private readonly Button _copyImage = new();
    private readonly Button _delete = new();
    private readonly CaptureStore _store;
    private CaptureEntry? _entry;
    private GlobalHotkey? _hotkey;
    private bool _busy;
    private bool _dirty;
    private bool _updating;

    public MainWindow()
    {
        Title = "Arrow Annotate";
        Width = 1150;
        Height = 760;
        MinWidth = 720;
        MinHeight = 535;
        WindowStartupLocation = WindowStartupLocation.CenterScreen;
        Background = SystemColors.WindowBrush;
        Foreground = SystemColors.WindowTextBrush;
        FontSize = 14;
        _store = new CaptureStore(Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "ArrowAnnotateNative"));

        Content = BuildUi();
        SourceInitialized += (_, _) => RegisterHotkey();
        Closed += (_, _) => _hotkey?.Dispose();
        Closing += ConfirmClose;
        AddShortcut(Key.O, ModifierKeys.Control, ImportImage);
        AddShortcut(Key.S, ModifierKeys.Control, () => Persist());
        AddShortcut(Key.C, ModifierKeys.Control | ModifierKeys.Shift, CopyCapture);
        AddShortcut(Key.Z, ModifierKeys.Control, () => _canvas.Undo());
        _canvas.DrawingChanged += MarkDirty;
        _instruction.TextChanged += (_, _) => { if (!_updating) MarkDirty(); };
        Loaded += (_, _) => RefreshHistory();
        UpdateControls();
    }

    private UIElement BuildUi()
    {
        var screen = new Grid { Margin = new Thickness(22, 18, 22, 16) };
        screen.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        screen.RowDefinitions.Add(new RowDefinition());
        screen.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });

        var header = new DockPanel { LastChildFill = true, Margin = new Thickness(0, 0, 0, 14) };
        var actions = new StackPanel { Orientation = Orientation.Horizontal };
        DockPanel.SetDock(actions, Dock.Right);
        var captureButton = ActionButton("_Capture region", RunCapture);
        captureButton.ToolTip = "Global shortcut: Ctrl+Shift+Space";
        actions.Children.Add(captureButton);
        actions.Children.Add(ActionButton("_Open image…", ImportImage));
        header.Children.Add(actions);
        var titles = new StackPanel();
        titles.Children.Add(new TextBlock
        {
            Text = "Arrow Annotate", FontSize = 27, FontWeight = FontWeights.SemiBold
        });
        titles.Children.Add(new TextBlock { Text = "Capture, mark, and describe what you want changed." });
        header.Children.Add(titles);
        screen.Children.Add(header);

        var workspace = new Grid();
        workspace.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(212) });
        workspace.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(14) });
        workspace.ColumnDefinitions.Add(new ColumnDefinition());
        Grid.SetRow(workspace, 1);
        screen.Children.Add(workspace);

        var historyPane = new DockPanel { LastChildFill = true };
        var historyTitle = new TextBlock
        {
            Text = "Saved captures", FontWeight = FontWeights.SemiBold,
            Margin = new Thickness(0, 0, 0, 8)
        };
        DockPanel.SetDock(historyTitle, Dock.Top);
        historyPane.Children.Add(historyTitle);
        ConfigureButton(_delete, "Delete selected…", DeleteCapture);
        DockPanel.SetDock(_delete, Dock.Bottom);
        historyPane.Children.Add(_delete);
        AutomationProperties.SetName(_history, "Saved captures");
        _history.MouseDoubleClick += (_, _) => OpenSelected();
        _history.KeyDown += (_, e) =>
        {
            if (e.Key != Key.Enter) return;
            OpenSelected();
            e.Handled = true;
        };
        _history.SelectionChanged += (_, _) => UpdateControls();
        historyPane.Children.Add(_history);
        var historyActions = ActionButton("Open selected", OpenSelected);
        DockPanel.SetDock(historyActions, Dock.Bottom);
        historyPane.Children.Insert(2, historyActions);
        workspace.Children.Add(historyPane);

        var editor = new Grid();
        editor.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        editor.RowDefinitions.Add(new RowDefinition());
        editor.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        Grid.SetColumn(editor, 2);
        workspace.Children.Add(editor);

        var tools = new WrapPanel { Margin = new Thickness(0, 0, 0, 8) };
        tools.Children.Add(ToolButton("Pen", EditorCanvas.Tool.Pen, true));
        tools.Children.Add(ToolButton("Box", EditorCanvas.Tool.Box, false));
        tools.Children.Add(ToolButton("Arrow", EditorCanvas.Tool.Arrow, false));
        tools.Children.Add(ActionButton("Undo stroke", _canvas.Undo));
        _imageInfo.Margin = new Thickness(8, 6, 0, 2);
        tools.Children.Add(_imageInfo);
        editor.Children.Add(tools);

        _canvasHost.Children.Add(_canvas);
        _empty.Text = "Capture a screen region or open an image to begin.\nDrag to draw with Pen, Box, or Arrow.";
        _empty.TextAlignment = TextAlignment.Center;
        _empty.TextWrapping = TextWrapping.Wrap;
        _empty.HorizontalAlignment = HorizontalAlignment.Center;
        _empty.VerticalAlignment = VerticalAlignment.Center;
        _empty.IsHitTestVisible = false;
        _empty.Padding = new Thickness(15);
        _empty.Background = SystemColors.WindowBrush;
        _canvasHost.Children.Add(_empty);
        Grid.SetRow(_canvasHost, 1);
        editor.Children.Add(_canvasHost);

        var composer = new Grid { Margin = new Thickness(0, 10, 0, 0) };
        composer.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        composer.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        composer.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        var label = new Label
        {
            Content = "_Instruction (optional)",
            Target = _instruction,
            Padding = new Thickness(0, 0, 0, 4)
        };
        composer.Children.Add(label);
        _instruction.AcceptsReturn = true;
        _instruction.TextWrapping = TextWrapping.Wrap;
        _instruction.VerticalScrollBarVisibility = ScrollBarVisibility.Auto;
        _instruction.MinHeight = 65;
        _instruction.MaxHeight = 110;
        _instruction.MaxLength = 20_000;
        _instruction.Padding = new Thickness(6);
        Grid.SetRow(_instruction, 1);
        composer.Children.Add(_instruction);
        var commands = new StackPanel
        {
            Orientation = Orientation.Horizontal,
            HorizontalAlignment = HorizontalAlignment.Right,
            Margin = new Thickness(0, 7, 0, 0)
        };
        ConfigureButton(_save, "_Save capture", () => Persist());
        ConfigureButton(_copy, "Save & copy image + prompt", CopyCapture);
        ConfigureButton(_copyImage, "Copy image only", CopyImageOnly);
        commands.Children.Add(_save);
        commands.Children.Add(_copyImage);
        commands.Children.Add(_copy);
        Grid.SetRow(commands, 2);
        composer.Children.Add(commands);
        Grid.SetRow(composer, 2);
        editor.Children.Add(composer);

        _status.Text = "Captures stay on this computer. The app never sends them automatically.";
        _status.TextWrapping = TextWrapping.Wrap;
        _status.Margin = new Thickness(0, 10, 0, 0);
        AutomationProperties.SetName(_status, "Editor status");
        Grid.SetRow(_status, 2);
        screen.Children.Add(_status);
        return screen;
    }

    private static Button ActionButton(string content, Action action)
    {
        var button = new Button();
        ConfigureButton(button, content, action);
        return button;
    }

    private static void ConfigureButton(Button button, string content, Action action)
    {
        button.Content = content;
        button.Margin = new Thickness(0, 0, 6, 4);
        button.Padding = new Thickness(10, 4, 10, 4);
        button.MinHeight = 31;
        button.Click += (_, _) => action();
    }

    private RadioButton ToolButton(string name, EditorCanvas.Tool tool, bool selected)
    {
        var button = new RadioButton
        {
            GroupName = "DrawingTool",
            Content = name,
            IsChecked = selected,
            Margin = new Thickness(0, 8, 12, 4)
        };
        button.Checked += (_, _) => _canvas.CurrentTool = tool;
        return button;
    }

    private void AddShortcut(Key key, ModifierKeys modifiers, Action action)
    {
        var command = new RoutedCommand();
        CommandBindings.Add(new CommandBinding(command, (_, _) =>
        {
            if (key == Key.Z && _instruction.IsKeyboardFocusWithin) _instruction.Undo();
            else action();
        }));
        InputBindings.Add(new KeyBinding(command, key, modifiers));
    }

    private void RegisterHotkey()
    {
        try
        {
            _hotkey = new GlobalHotkey(this, RunCapture);
            if (!_hotkey.Register()) Report("Global capture shortcut is unavailable. Use Capture region instead.");
        }
        catch (Exception ex)
        {
            Report("Couldn't register the capture shortcut: " + ex.Message);
        }
    }

    private void RunCapture()
    {
        if (_busy) return;
        _busy = true;
        try
        {
            if (!CanDiscard()) return;
            var image = Capture.SelectRegion(this);
            if (image is null) return;
            LoadImage(image, null);
            if (!IsVisible) Show();
            Activate();
            Report("Capture ready. Draw on it, add an instruction, then save or copy.");
        }
        catch (Exception ex)
        {
            Report("Couldn't capture this screen: " + ex.Message);
        }
        finally
        {
            _busy = false;
        }
    }

    private bool CanDiscard()
    {
        if (!_dirty) return true;
        return MessageBox.Show(this, "Discard the unsaved capture or edits?", "Unsaved capture",
            MessageBoxButton.YesNo, MessageBoxImage.Warning, MessageBoxResult.No) == MessageBoxResult.Yes;
    }

    private void ConfirmClose(object? sender, CancelEventArgs e)
    {
        if (!CanDiscard()) e.Cancel = true;
    }

    private void ImportImage()
    {
        if (_busy || !CanDiscard()) return;
        var dialog = new OpenFileDialog
        {
            Title = "Open screenshot",
            Filter = "Image files (*.png;*.jpg;*.jpeg;*.bmp)|*.png;*.jpg;*.jpeg;*.bmp",
            CheckFileExists = true,
            Multiselect = false
        };
        if (dialog.ShowDialog(this) != true) return;
        try
        {
            LoadImage(ReadBitmap(dialog.FileName), null);
            Report("Image ready. The original file won't be changed.");
        }
        catch (Exception ex)
        {
            Report("Couldn't open this image: " + ex.Message);
        }
    }

    private static BitmapSource ReadBitmap(string path)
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
        var converted = new FormatConvertedBitmap(frame, PixelFormats.Bgra32, null, 0);
        converted.CopyPixels(pixels, stride, 0);
        var image = BitmapSource.Create(frame.PixelWidth, frame.PixelHeight, 96, 96,
            PixelFormats.Bgra32, null, pixels, stride);
        image.Freeze();
        return image;
    }

    private void LoadImage(BitmapSource image, CaptureEntry? entry)
    {
        _updating = true;
        try
        {
            _canvas.SetImage(image);
            _entry = entry;
            _instruction.Text = entry?.Instruction ?? string.Empty;
            _imageInfo.Text = $"{image.PixelWidth:N0} × {image.PixelHeight:N0} px";
            _dirty = entry is null;
            UpdateControls();
        }
        finally { _updating = false; }
    }

    private void MarkDirty()
    {
        if (!_canvas.HasImage) return;
        _dirty = true;
        UpdateControls();
    }

    private CaptureEntry? Persist()
    {
        if (!_canvas.HasImage) return null;
        if (!_dirty && _entry is not null) return _entry;
        try
        {
            var encoder = new PngBitmapEncoder();
            encoder.Frames.Add(BitmapFrame.Create(_canvas.Export()));
            using var png = new MemoryStream();
            encoder.Save(png);
            var entry = _store.Save(png.ToArray(), _instruction.Text.Trim());
            _entry = entry;
            _dirty = false;
            RefreshHistory();
            UpdateControls();
            Report("Saved to this computer.");
            return entry;
        }
        catch (Exception ex)
        {
            Report("Couldn't save this capture: " + ex.Message);
            return null;
        }
    }

    private void CopyImageOnly()
    {
        if (!_canvas.HasImage) return;
        try
        {
            var data = new DataObject();
            data.SetImage(_canvas.Export());
            Clipboard.SetDataObject(data, true);
            Report("Annotated image copied.");
        }
        catch (Exception ex)
        {
            Report("Couldn't copy the image: " + ex.Message);
        }
    }

    private void CopyCapture()
    {
        if (!_canvas.HasImage) return;
        var entry = Persist();
        if (entry is null) return;
        try
        {
            var data = new DataObject();
            data.SetText(CaptureStore.FormatPrompt(entry), TextDataFormat.UnicodeText);
            data.SetImage(_canvas.Export());
            Clipboard.SetDataObject(data, true);
            Report("Image and prompt copied. Apps that only accept text will paste the prompt.");
        }
        catch (ExternalException ex)
        {
            Report("Capture saved, but the clipboard was busy. Close other clipboard tools and retry. " + ex.Message);
        }
        catch (Exception ex)
        {
            Report("Capture saved, but couldn't copy: " + ex.Message);
        }
    }

    private sealed record HistoryRow(CaptureEntry Entry)
    {
        public override string ToString()
        {
            var firstLine = Entry.Instruction.Split('\n')[0].Trim();
            if (firstLine.Length > 31) firstLine = firstLine[..30] + "…";
            if (string.IsNullOrWhiteSpace(firstLine)) firstLine = "Untitled capture";
            return firstLine + "\n" + Entry.CreatedAt.ToLocalTime().ToString("g");
        }
    }

    private void RefreshHistory()
    {
        try
        {
            var entries = _store.List().Select(x => new HistoryRow(x)).ToArray();
            _history.ItemsSource = entries;
            if (_entry is not null)
                _history.SelectedItem = entries.FirstOrDefault(x => x.Entry.Id == _entry.Id);
        }
        catch (Exception ex)
        {
            Report("Couldn't load capture history: " + ex.Message);
        }
    }

    private void OpenSelected()
    {
        if (_history.SelectedItem is not HistoryRow row || !CanDiscard()) return;
        try
        {
            LoadImage(ReadBitmap(row.Entry.ImagePath), row.Entry);
            Report("Saved capture opened. Changes will be saved as a new capture.");
        }
        catch (Exception ex)
        {
            Report("Couldn't open the saved capture: " + ex.Message);
        }
    }

    private void DeleteCapture()
    {
        if (_history.SelectedItem is not HistoryRow row) return;
        if (MessageBox.Show(this, "Permanently delete the selected saved capture?", "Delete saved capture",
                MessageBoxButton.YesNo, MessageBoxImage.Warning, MessageBoxResult.No) != MessageBoxResult.Yes)
            return;
        try
        {
            if (!_store.Delete(row.Entry.Id))
            {
                Report("The selected capture was already missing.");
                RefreshHistory();
                return;
            }
            if (_entry?.Id == row.Entry.Id)
            {
                // Keep the current image available without the deleted history entry.
                _entry = null;
                if (!_dirty) ClearEditor();
            }
            RefreshHistory();
            UpdateControls();
            Report("Saved capture deleted.");
        }
        catch (Exception ex)
        {
            Report("Couldn't delete the saved capture: " + ex.Message);
        }
    }

    private void ClearEditor()
    {
        _updating = true;
        try
        {
            _canvas.ClearImage();
            _entry = null;
            _dirty = false;
            _instruction.Clear();
            _imageInfo.Text = string.Empty;
        }
        finally { _updating = false; }
    }

    private void Report(string message) => _status.Text = message;

    private void UpdateControls()
    {
        _instruction.IsEnabled = _canvas.HasImage;
        _empty.Visibility = _canvas.HasImage ? Visibility.Collapsed : Visibility.Visible;
        _save.IsEnabled = _canvas.HasImage && (_entry is null || _dirty);
        _copy.IsEnabled = _canvas.HasImage;
        _copyImage.IsEnabled = _canvas.HasImage;
        _delete.IsEnabled = _history.SelectedItem is HistoryRow;
    }
}
