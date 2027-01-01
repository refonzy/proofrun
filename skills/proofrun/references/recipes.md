# Verification recipes

Use only the relevant recipe; adapt to the user's actual behavior.

| Target | Minimum meaningful checks |
| --- | --- |
| Browser app | Start using the project's documented entry point; load the page; exercise the requested interaction with valid and invalid data; check actual state, persistence, errors, accessibility/viewport if requested. A 200 or screenshot alone isn't a functional test. |
| Game | Launch actual playable build; input, movement, collision, start-to-end progression, pause/restart and a failure/recovery path; verify relevant mechanics, not only a menu. Check visual quality by inspecting real gameplay when tools allow. |
| Native desktop | Build/package; launch the installed or packaged app; verify primary control and affected settings. Test destructive operations only using throwaway files/processes. Verify archive/signature if relevant; don't confuse ad-hoc signing with notarization. |
| CLI | Invoke the actual executable with realistic fixtures; assert emitted output/files and exit code; try invalid arguments and unsafe paths; verify existing tests. |
| API | Exercise documented local endpoints against disposable fixtures; assert status, response semantics and invalid input handling. No production write just for testing. |
| Library | Add regression assertions for the reported behavior and boundary cases; run existing suite; confirm tests actually execute. |

If UI tools aren't available, run relevant automated tests and explicitly say the live UI remains unverified. Never generate "evidence" screenshots or mark a manual check as automatically passed. If testing reveals something unrelated, record it separately unless fixing it is needed for the user's request.
