# Production sign-off: Arrow Annotate Native

This checklist applies to the Windows and macOS apps in this branch. It is not a test result. Record the exact Git SHA, GitHub run and artifact, SHA-256 of the downloaded package, OS build, hardware/architecture, and PASS/FAIL with observed evidence per gate. Keep fixtures synthetic; do not capture customer data.

| Gate | Requires | Stop shipping if |
|---|---|---|
| Build and package | Both Windows architectures and both Mac architectures produce verified artifacts. x64 Setup installs, reinstalls, and uninstalls on a disposable CI runner without changing the data fixture. Mac images verify as readable. | Any required build fails, the artifact is missing, or the architecture is wrong. |
| Packaged synthetic flow | Run the per-platform executable with the workflow smoke flag. Verify import, mark, native-resolution PNG output, instruction and reopen. Smoke must run without capturing a live screen or using a real history. | Any published architecture has a failed smoke, or no corresponding native/fixture test where one is required. |
| Real Windows | Clean standard account, no dev runtimes; Windows 11 or any advertised older OS. Test Windows ARM64 on native hardware before advertising native ARM64 support. | Setup, launch, DPI, capture, recovery or clipboard fail. |
| Real macOS | Downloaded DMG on each advertised architecture/OS range; developer-signed and notarized build with normal Gatekeeper policy. | First launch, permission transitions, Retina capture, cancellation or clipboard fail. |
| Distribution trust | Authenticode and timestamp from the expected product publisher. macOS Developer ID signature, hardened runtime, notarization and stapled ticket. Record public certificate identity and verification output, never signing credentials. | Unsigned/untrusted Windows or ad-hoc-only macOS artifacts are presented as public production releases. |
| Feature parity | Release notes disclose what's supported. Validate each advertised capability against the actual package. | An absent or unverified feature is advertised as production-ready. |

## Windows interactive checklist

1. Download and check the artifact checksum. Install as a standard user. Confirm the original Python app can coexist and that no elevation or account is required for typed capture. Disconnect network, launch from the start menu, then confirm a recent capture persists after quit/reopen.
2. On two real screens where possible, use 100% and 150% scaling with one display at a negative desktop coordinate. Capture a fixture on each screen; compare PNG dimensions, content, and mark placement. Start a capture with the app button and global shortcut. Cancel before and during a drag, change foreground or unplug the test monitor, and confirm no image replaces the prior work.
3. Use a colored fixture, add each supported mark, undo, type a multiline instruction, then save. Paste the image and the prompt separately in image and text destinations. Test hotkey collision, missing image/deleted history item and a restart.
4. Upgrade from the supported previous native release, or reinstall if no prior native release exists. Verify native history and original Python history remain separate and intact. Uninstall; confirm app files and Start menu item removed but saved captures remain. Do not infer legacy format migration from preserved files.

## macOS interactive checklist

1. Mount the verified DMG, copy the app to Applications, then launch as a clean standard user. Test with normal Gatekeeper/quarantine behavior for a production-signed build. Open an image first without granting Screen Recording access and verify the editor is usable offline.
2. Deny Screen Recording; confirm guidance appears and image import keeps working. Grant, reopen if prompted, and explicitly capture a fixture on Retina and external screens. Test Escape, negative-coordinate screen placement, crop dimensions, mark placement, and permission revocation.
3. Save a fresh capture with a multiline instruction. Reopen the PNG and prompt from the saved folder after restart. Paste image and prompt separately into compatible apps. Replace the app with a newer native version and confirm saved folders persist. The Python history must be untouched.

## Parity and signing

Voice requires explicit microphone use, permission-denied fallback, model/data provenance, and real microphone/Hinglish verification before it is advertised. Browser annotation requires an installable extension, explicit per-page permission, and stale connection handling. Direct agent handoff requires a reviewed capture and approved destination, actual sign-in and retrieval, and no unattended desktop writes. Document any intentionally unsupported capabilities rather than presenting a typed local capture preview as the complete old app.

Use an owner-approved signing service or configured release runner for production. Verify the expected Windows publisher with `Get-AuthenticodeSignature`, and verify the macOS bundle and installer with `codesign --verify --strict`, `spctl --assess` and `xcrun stapler validate`. Preview workflows have no release-write access and must not accept private signing keys from chat.
