# Windows smoke test: Arrow Annotate native

Run this on a real Windows desktop. A CI build, portable artifact, or Linux core test does not show that Win32 capture, DPI, or the interactive clipboard work. Record Windows version, CPU architecture, display arrangement/scaling, checked-out commit, artifact hash, and each result. Use only a synthetic fixture with no personal content.

## Prepare

1. Extract the entire self-contained Windows artifact to a fresh directory; verify its SHA-256 against the artifact's checksum. Use the executable from that directory, without installing .NET or Python.
2. Keep the original Python Arrow Annotate data in place. Close other global-hotkey utilities, including the old Arrow Annotate instance, before the primary test.
3. Prepare a maximized or borderless fixture (grid or image with numbered corners and contrasting edge colors) on each monitor. Arrange one monitor left of primary; set one monitor to 100% and the other to 150%.

## Check

| Path | Action | Expected result |
| --- | --- | --- |
| First launch | Launch the executable with network off. | Main window is usable without internet, mic, an account, or Python. No original app data changes. |
| Capture button | Start capture, drag an interior region around known fixture corners, and release. | Overlay disappears and the editor shows only the selected region. The screenshot does not include the overlay or main editor. |
| Cancel | Start again, press Esc before dragging, then try Esc during a drag. | Overlay closes, no capture is saved or copied, and the existing editor/input remains usable. |
| Global hotkey | Focus a separate app, move the pointer onto each monitor in turn, and use Ctrl+Shift+Space. | Overlay opens on the expected monitor; repeat after cancellation and after a completed capture. No double-open. |
| Mixed DPI and negative origin | On each monitor capture at all four fixture edges, then repeat right-to-left/bottom-to-top and just off an edge. Inspect the exported PNG at pixel zoom. | Crop lines up with the fixture and dimensions match the physical screen pixels, not logical DPI units. No adjacent-monitor content or black padding. |
| Annotation | Draw across two corners; enter a multiline prompt; review export at original size. | Strokes match the marked positions and are present in the PNG; prompt line breaks are preserved. |
| Clipboard | Copy, then paste as an image into Paint and as text into Notepad without recopying between the two checks if the app exposes a combined copy command. | Image and prompt formats paste correctly. Paste the image at original pixel size and verify the marks. |
| History | Save, close, reopen, open from history, then delete that capture. | PNG and prompt survive restart; deleted entry stays absent; unrelated entries and original Python history remain unchanged. |
| Hotkey collision | With another utility holding Ctrl+Shift+Space, launch native Arrow Annotate. | Collision doesn't crash or masquerade as registered; the Capture button still works. |
| Flows after restart | Close native Arrow Annotate, reopen, and repeat capture and copy. | The hotkey re-registers successfully and capture/files still work. |

Out-of-scope checks must be labeled separately: installers, signing, microphones, browser extension, legacy migration and external agent handoff are only verified if actually shipped and manually exercised. For a performance comparison, use the same fresh machine/display settings, collect at least 10 hotkey-to-visible-overlay timings on both implementations, and report median and slowest measurement without calling it a full benchmark.
