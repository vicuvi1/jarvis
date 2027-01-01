# Jarvis for Android

A small app around the phone page your PC already serves (`plugins/companion/web`). The page is the
screens; the app adds what a page can't do:

- **It listens with the screen off and in other apps.** "Listen for “Jarvis”" starts a service that holds
  the live line to the PC (`LineService`, `Line`), with a notification that says what Jarvis is doing and
  has "Stop listening".
- It keeps clear of the phone's bars and the keyboard, opens the camera, the photo picker and files, and
  saves files from the PC in Downloads.
- **It rings when Jarvis calls**, also while it is closed and the phone is locked (`Inbox`, `RingService`,
  `RingActivity`): it asks your PC itself, so no Google service is needed. What it missed while your PC or the phone was
  out of reach comes as a note once they find each other again.
- At the first start it scans the code of the PC's panel "Your phone".

The page and the app talk through one door: `window.jarvisApp` (`Bridge.kt`, and
`plugins/companion/web/in-app.js` on the page's side). In a browser the page works as before.

## Where things are

| File | What it does |
| --- | --- |
| `MainActivity` | The window with the page; permissions, files, the screen for "can't reach your PC" |
| `SetupActivity`, `ScanActivity` | The first start: scan the code or type the address |
| `LineService` | Keeps the line while the app is in the background; reconnects; pauses for phone calls |
| `Line` | One WebRTC line to the PC (same steps as the page's `live.js`) |
| `Inbox`, `RingService`, `RingActivity` | A waiting request at the PC, the ringing, and the screen with Answer and Decline |
| `Sealed` | What the app keeps to hear the PC while it is closed, locked with a key of Android's own store |
| `AppUpdate` | "New update ready": gets the newer app from the PC and gives it to Android |
| `Bridge` | The door to the page, only for the PC's address |
| `logic/` | Rules without Android in them, with tests: the address check, messages, states, waiting times |

## The page and the app, old and new

The page comes from the PC, so it is usually newer than the app. Each side must work with an older
other side: whatever a side doesn't know is dropped (`readFromPage` returns null; the page ignores a
message type it has no line for), and the page only asks what the app said it can (`can` in the answer
to "version", `appCan` in `in-app.js`).

| | A browser | App 0.9.6 – 0.9.8 | App from 0.10.0 |
| --- | --- | --- | --- |
| Call and listening for the name with the screen off | the page's own line, screen on | the app's line | the app's line |
| An answer to "open" says which call it answers (`n`) | — | no: the newest waiter gets it, as before | yes |
| The page asks where the service is when it comes back ("session") | — | never asked; the "ended" message still ends it while the page is alive | yes: "Stop" in the notification also counts for a page that slept |
| "Open settings" after a refused microphone ("settings") | not shown | not shown | shown |
| A wait before calling again | fixed steps | fixed steps | the same steps, each up to a fifth shorter or longer |
| The page says that it rings for a call of Jarvis itself ("rings"); else the app rings | — | never rings | yes, also when the page looks open but the phone was just locked |
| An ended session comes back on a late "connected" | — | not through the service (it drops its session first) | never, also by the rule itself (`Session.after`) |

Stop wins over everything, then a phone call, then a dropped line (the list is at `Session.after`).
After a restart of the phone nothing listens by itself: `BootReceiver` only offers a notification to
tap. Swiping the app away ends a call and keeps listening for the name, with its notification and
"Stop listening".

## Build

You need a JDK (17 or newer), Gradle 9 and the Android SDK with `platforms;android-36`,
`build-tools;36.0.0` and `platform-tools`. Gradle downloads the libraries from Google and Maven Central,
never parts of the SDK.

In PowerShell, from this folder (with the tools in `android-tools` in your user folder):

```powershell
$env:JAVA_HOME = "$env:USERPROFILE\android-tools\jdk"
$env:ANDROID_HOME = "$env:USERPROFILE\android-tools\sdk"
& "$env:USERPROFILE\android-tools\gradle-9.9.4\bin\gradle.bat" assembleDebug   # app\build\outputs\apk\debug\app-debug.apk
& "$env:USERPROFILE\android-tools\gradle-9.9.4\bin\gradle.bat" testDebugUnitTest lintDebug
```

The app you keep on your phone is the release build. It is signed with your own key, which is not in
the repository: say where its `keystore.properties` is (with `storeFile`, `storePassword`, `keyAlias`,
`keyPassword`), then build.

```powershell
$env:JARVIS_KEYSTORE_PROPERTIES = "$env:USERPROFILE\android-tools\keys\keystore.properties"
& "$env:USERPROFILE\android-tools\gradle-9.9.4\bin\gradle.bat" assembleRelease  # app\build\outputs\apk\release\app-release.apk
```

Without that variable the release build has no signature and a phone won't install it. The version is
Jarvis's own, from `pyproject.toml`.

The debug build has another name (`app.jarvis.phone.debug`), also runs in the emulator (x86_64), and
lets a test server be plain http at `127.0.0.1` (the PC's port, lent with
`adb reverse tcp:PORT tcp:PORT`). The release build knows only https to a `.ts.net` name.

### On GitHub

`.github/workflows/android.yml` builds the app with each change of this folder, runs its tests, and tries it on an
emulator with the S23 Ultra's screen: pairing, a call from Jarvis with the app open, closed and the phone locked,
Answer, Decline, a call to Jarvis, and the chat light and dark (`tests/test_android_app.py`). Its pictures are kept with
the run. It is never signed with your key, so the app on your phone still comes from your PC.

### For a release

`python scripts/phone_app.py` does the release build above and puts it in `phone/` as
`Jarvis-<version>.apk`; with `--push` also on the branch `phone-app`, where the release workflow takes it
from. Jarvis's installer carries that file, and the PC gives it to the phone: for the first install (the
page in the phone's browser offers it) and as "New update ready" in the app. So run it with `--push`
before a release whenever something in this folder changed.

Android updates the app only with one signed with the same key. The first time it asks; after that the
app may do it by itself.

## Install

1. At the PC open Settings, Your phone, scan the code with the phone's camera and tap "Get the Jarvis app".
   Or copy `app-release.apk` to the phone.
2. Open it on the phone. Android asks once whether it may install apps from that source: allow it.
3. With USB debugging on, `adb install -r app-release.apk` does the same.

Then, with Tailscale on: at the PC open Settings, Your phone and show the code; in the app tap
"Scan the code", choose a PIN, and tap "Listen for “Jarvis”". Android asks for the microphone, for
notifications, and once whether Jarvis may run without battery limits (say yes, or Samsung stops it
after a while).

## Good to know

- Android lets the microphone start only while the app is open. After the phone restarts, a
  notification offers to go on; a tap opens the app and it listens again.
- "Stop listening" (in the app or in the notification) is the end until you start it again.
- Jarvis's voice plays like music does: on the loudspeaker, or in headphones when some are connected,
  at the media volume.
- When Jarvis calls and nothing rings: open the app once (Android lets nothing start before that), allow notifications and
  "no battery limits", and press "Check the calls" under Your phone at the PC.
- When a call only makes a sound on the locked phone: allow "full screen notifications" for Jarvis in the phone's settings. The
  app asks for it when it is missing.
- Timers, finished tasks and late answers come as notifications while the app is closed, over the same connection as its calls.
- Fonts: Source Serif 4 and Urbanist (SIL Open Font License), converted from the page's own files
  (`web/fonts`, `ui/web/fonts`) to `.ttf`, because Android can't read `.woff2`.
