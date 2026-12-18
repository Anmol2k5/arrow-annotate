# Arrow Annotate native preview

Standalone desktop apps in the same repository. No Arrow integration. This branch starts at the public `v0.4.4` release and does not replace the existing Python app or modify its capture history.

- **Windows:** C# / .NET 10 LTS / WPF, with a Win32 capture and hotkey adapter.
- **macOS:** Swift / AppKit, with the platform's interactive region capture.

The two implementations share a user flow, not a runtime or a database: capture or open an image, add visual marks and a typed instruction, then save the result and copy it for manual handoff. Capture is explicit, local, and not streamed or uploaded. The native preview does not log into model providers or send prompts automatically.

## Windows preview

On a supported Windows 11 build, build with the .NET 10 LTS SDK:

```powershell
dotnet build native/ArrowAnnotate.sln -c Release
dotnet run --project native/ArrowAnnotate.Windows -c Release
dotnet run --project native/ArrowAnnotate.Tests -c Release
```

The Actions workflow supplies unsigned self-contained portable packages and an unsigned x64 Setup candidate. CI tests the x64 packaged app and runs Setup, reinstall, and uninstall with isolated fixtures. Unzip the full directory and open `ArrowAnnotate.Windows.exe`. Use **Capture region** or **Ctrl+Shift+Space**, drag to pick a region, and use **Esc** to cancel. Add marks or text, then select **Save & copy image + prompt**. History is separate under `%LOCALAPPDATA%\ArrowAnnotateNative`. See [Windows smoke checklist](docs/windows-smoke.md).

## macOS preview

On macOS 13+ with the Swift toolchain: `cd native/macos && bash build-app.sh && open "dist/Arrow Annotate.app"`. The Actions workflow builds separate Apple Silicon and Intel app bundles and disk images, then smoke-tests the packaged app. These are ad-hoc signed previews, not notarized releases. See [macOS launch and permission notes](macos/README.md).

## Scope and provenance

This is a preview of the core capture-to-clipboard flow, not a production replacement for v0.4.4. Existing microphone, browser-extension and MCP integration, provider sign-in, direct agent dispatch, signed distribution, auto-update and legacy migration are not shipped by the native preview. No Python user data is imported, deleted, or migrated automatically. A green CI build does not validate the physical display permissions, mixed DPI or clipboard on a user's computer.

The platform split is inspired by [OpenClicky's Windows port](https://github.com/darkworks/openclicky/blob/main/windows/PORTING.md). No OpenClicky source or assets were incorporated.

For production promotion, use the [release sign-off checklist](docs/production-validation.md). The synthetic CI smoke tests never capture a real screen; they are not an interactive sign-off.
