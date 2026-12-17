# The Mac app

`app/`.

- `app/`: the Mac app.
- `main.swift` starts `coteam ui`, shows the page in a WKWebView (no whole-page find: its Find menu opens the chat's
  search), shows the page's toasts as native notifications (the `notify` script message handler; it replies false when
  macOS refuses, and the page draws its card, or, while hidden, asks again on its next poll) and runs `coteam shutdown`
  on quit; `build.sh` builds `Coteam.app` from it, `Info.plist` and `icon.png`.
- It supports only the current and previous macOS (minimum 26.4: WebKit's CSS zoom matches Chrome from there), so the
  page may use what that WebKit has. Try it with `COTEAM_HOME` and `COTEAM_APP_PORT` set: it replaces any `coteam ui`
  already on its port.
- The one exception to stdlib only: `app/` is a small native Mac app in Swift (a Chrome `--app` window can't have its
  own Dock icon); no Xcode project, no packages.
