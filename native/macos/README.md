# Arrow Annotate for macOS (native preview)

A standalone Swift/AppKit app. Requires macOS 13+ to run and Swift 5.9+ to build.

```sh
cd native/macos
./build-app.sh
open "dist/Arrow Annotate.app"
```

The output is a single-host-architecture, ad-hoc-signed developer bundle, not a notarized public installer. The packaging script only builds on macOS and refuses to replace an existing bundle. Supply a fresh output directory as the optional first argument to rebuild.

1. Select **Capture Region** (⌘R while app is open). On first use, allow Arrow Annotate under Privacy & Security → Screen Recording and reopen if needed. The system's interactive crosshair handles selection; Escape cancels without replacing your work. Or use **Open Image** (⌘O) for a PNG/JPEG/TIFF without granting screen access.
2. Draw on the image, undo any unwanted mark, and type an instruction.
3. **Save & Copy** writes `annotated.png` and `prompt.md` to a new capture folder under `~/Library/Application Support/ArrowAnnotateNative`. The clipboard receives PNG and plain-text prompt representations; whether it pastes text or an image depends on the destination. Both independent files are retained. Use **Open Saved Captures** to see all bundles in Finder. **Copy Saved Image** and **Copy Saved Prompt** copy one representation from the most recent save in this session, separately.

The app does not capture in the background, modify the Python app's data, or send captures over the network. Local image import and drawing are separate from screen recording permissions. This preview does not yet include legacy history import, voice, browser extension, agent integration, or a system-wide hotkey.

## Interactive macOS verification

- Build on macOS; check bundle launch, title, resize, and menu shortcuts.
- Import a known image, draw at opposite corners, undo, and save; compare the output's dimensions and mark placement. Check prompt text and both clipboard representations (TextEdit, then Preview).
- With Screen Recording denied, check guidance and verify image import still works. Grant access, reopen if needed, and capture a harmless fixture on an internal Retina and external display. Check crop size and orientation. Repeat with Escape and confirm the editor retains the prior image and prompt.
- Quit and relaunch; confirm saved files are present in Application Support and the existing Arrow/Python data directory is unchanged.
