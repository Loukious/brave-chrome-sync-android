# Brave Chrome Sync for Android

Independent ARM64 Android build of Brave with Shields, Chromium's interface, Google
account management and sync, and the experimental Android extension system enabled
on first launch. The launcher label is **Brave Chrome Sync** and the package is
`io.github.loukious.bravesync`, so it can coexist with Brave and Chrome. This is
an unofficial build, not a Brave or Google product. The Windows counterpart is
[brave-chrome-sync](https://github.com/Loukious/brave-chrome-sync).

**Status:** installed and used on one ARM64 phone with Android 17. Google sign-in,
sync with the Windows build (extensions and sent tabs) and "Verify it's you" for
encrypted data worked there.
Discover stories and uBlock Origin also work, and the updater has installed a published
release.
Automatic builds check the signature, package and files, but do not start the browser.

## Install and update

Download the `.apk` file from the [latest release](https://github.com/Loukious/brave-chrome-sync-android/releases/latest)
and open it on the phone. It needs Android 10 or newer and a 64-bit ARM processor.

The browser then updates itself from this repository's releases, every six hours or
when you tap **Settings → App updates**. [How updates work](docs/UPDATING.md) has the
details.

## Sync backends

| `--sync-backend` | Package | Sign-in and sync |
| --- | --- | --- |
| `google` (default) | `io.github.loukious.bravesync` | Chromium account sync, signed in on Google's web page |
| `google-play` | `io.github.loukious.bravesync.play` | Chromium account sync, tokens from Google Play services |
| `brave` | `io.github.loukious.bravesync.chain` | Brave's own sync chains |

Both Google variants remove Brave's replacements for sign-in and sync (listed in
`patches/google/upstream.txt`). Brave-only data, such as Leo chats and News, is
never sent to the Google account.

With `google` you pick one of the phone's accounts, confirm it once on Google's
sign-in page inside the app, and the browser then gets its tokens with the desktop
client ID and secret. Tokens are stored encrypted with a key that stays in Android's
Keystore. Removing the account from the phone also signs the browser out.

### Google and Brave credentials

Copy `.env.example` to `.env` and fill in your own values. The names match the
Windows build:

| Setting | `google` | `google-play` |
| --- | --- | --- |
| `BRAVE_SERVICES_KEY` | compiled in | compiled in |
| `GOOGLE_API_KEY` | compiled in | compiled in |
| `GOOGLE_DEFAULT_CLIENT_ID` | compiled in | not used |
| `GOOGLE_DEFAULT_CLIENT_SECRET` | compiled in | not used |

Anyone who has the APK can read the compiled-in values. Treat the client secret as
shared with everyone you give the APK to.

`BRAVE_SERVICES_KEY` is Brave's client key, which every official Brave build contains.
Brave's servers refuse hosted extensions such as uBlock Origin without it. The `brave`
backend uses only this one.

Play services identifies an app by its package name and signing certificate
instead. For `google-play`, register both with a Google Cloud Android client. For
the local development key, created by the first packaged build:

```bash
keytool -list -v -storepass android \
  -keystore ~/.local/share/brave-sync-android/development.p12 | grep SHA1
```

### Known limits

- Google decides which apps may use Chrome Sync and its sign-in page. Having
  credentials does not guarantee access, and a refusal appears as a sign-in or
  sync error.
- Encryption keys held in Google's trusted vault are fetched through Google's web page
  ("Verify it's you") with the `google` backend. With `google-play` they cannot be
  retrieved, so data protected this way, which can include passwords, stays locked.
- Passkeys may not work on the sign-in page. Use another verification method there.
- `google-play` needs Play services.

## Interface

The Google variants use Chromium's toolbar, menu, new tab page, private tab page,
first-run screens, settings, colours and icons (`patches/chrome-ui`). They use
Chromium's neutral artwork. Google is the default search engine. The new tab page can
show Google's Discover stories, drawn by this project's own code because Chrome's is
not open source. Sponsored stories are left out. The `brave` backend keeps Brave's interface.

What stays from Brave:

- the Shields panel, opened with **⋮ → Brave Shields** on websites. On tablets it has a
  button in the toolbar;
- **Settings → Brave Shields & privacy**, which replaces Chromium's "Privacy and
  security" page and contains its settings;
- **Extensions** in the menu and in settings. **Settings → Extensions** also offers the
  Manifest V2 extensions that Brave hosts: uBlock Origin, AdGuard, NoScript and uMatrix;
- **Settings → Brave features**: Browser lock, Leo, media and YouTube options, Playlist,
  Wallet, Rewards, VPN, the privacy report, the opening screen, the search widget and
  Brave Origin;
- more options on Chromium's own pages: separate search engine for private tabs, custom and
  quick search engines (**Search engine**), tab options (**Tabs**), parallel downloads
  (**Downloads**), night mode for websites and menu customization (**Appearance**), pull to
  refresh (**Accessibility**), and turning the homepage off (**Homepage**);
- menu rows for these features, below Chromium's own. YouTube videos add one for
  picture-in-picture. **Appearance → Customize menu** hides the ones you do not want;
- the QR code scanner in the address bar;
- the app icon and name, and the word "Brave" in Chromium's texts.

Left out because Chromium's interface replaces them: Brave's new tab page with its
background images and Brave News, the bottom toolbar, and Brave's colours. A built-in
policy turns News off, so settings and `brave://policy` may describe the browser as
managed. Reminders to rate, buy or set up something are gone too.

Leo Premium, VPN and Origin cannot be bought in this app, because Google Play sells them only
to Brave's own. Linking an existing purchase has not been tested.

Brave's sponsored ads and ad notifications stay off until you turn them on, even after
joining Rewards. Elsewhere Brave turns both on by default.

Brave's product analytics (P3A) is off by default, because the welcome screen that
announced it is gone. Private tabs use the same search engine as regular ones until you
choose another. The quick search engines are off until you turn them on.

## Build an APK

Use a Linux x86-64 host with Python 3.11+, Git 2.41+, Node 26.13.1 or newer
in the 26.x line, pnpm 11.28.11, a C++20 compiler, a JDK with `keytool`, and
Android SDK Build Tools 35+ on `PATH` (`aapt`, `aapt2`, `apksigner`, `zipalign`).
See [Brave's Android setup](https://github.com/brave/brave-browser/wiki/Android-Development-Environment)
and [Chromium's requirements](https://chromium.googlesource.com/chromium/src/+/HEAD/docs/android_build_instructions.md).
Use a dedicated case-sensitive volume with 200+ GiB free for a full build.

```bash
export PATH="$ANDROID_HOME/build-tools/35.0.0:$PATH"
python3 scripts/build.py init --work "$HOME/brave-android"
```

On a new Debian/Ubuntu builder, install missing system build dependencies
using the fetched `checkout/src/build/install-build-deps.sh --android`.
Then build, or go straight to this step on a provisioned machine:

```bash
python3 scripts/build.py build --work "$HOME/brave-android" --jobs 8
```

Repeating the command reuses the checkout and Siso outputs, and brings in changed
patches. Use a fresh work directory when changing the source tag or backend. The default pin is Brave
`v1.104.7` / Chromium `160.0.8195.60`. `--nightly` resolves a published Nightly
tag to a commit before checkout. The controller verifies the fetched commit,
replays the patch folders listed for the backend in `BACKENDS`, and uses depth-one Brave and depot_tools checkouts
plus `--no-history` for gclient, with no full-history Git mirror. If dependency
setup is interrupted after Chromium is checked out, the controller verifies
its tag before resuming with Brave's `--lean_sync`. The source tree, SDKs and
native objects still take substantial disk space.

For the prepared WSL machine, `bash scripts/build-wsl.sh` uses the existing
`~/brave-android` symlink, local pnpm, and the store on the Linux build volume.
`bash scripts/build-wsl.sh preflight` checks that setup without downloading or
building anything; `init` fetches dependencies only.
It appends to `~/brave-android/build.log`. See [WSL volume notes](docs/WSL.md).

The browser is compiled like an official release: optimized as a whole, with Chromium's
usage profile for ARM64 phones. The final link is memory-hungry; GitHub runners get 24 GB of swap
for it. Only English is packaged (`patches/0012-…`); websites and translation of pages
are not affected.

## Signing and installation

The `Static` non-component configuration builds `BraveMonoarm64.apk` with
the real Brave patch version and without official service credentials.
Services that require authorization, including some component or extension
downloads, must be tested independently of the extension runtime.

`scripts/package_apk.py` aligns and signs a separate copy. By default it creates
a local development signing identity in `~/.local/share/brave-sync-android/`.
Keep this directory private and retain the key for upgrades. For a distribution
key supply `APK_KEYSTORE`, `APK_ALIAS`, `APK_STORE_PASSWORD` and, when distinct,
`APK_KEY_PASSWORD` in the signing environment. These are excluded from pnpm's
environment. Only builds signed with the certificate in `signer_sha256`
(`config.json`) can update themselves; a fork has to enter its own. APK verification checks the signer against the keystore, package,
label, version, native architecture, Brave assets and alignment.

`dist/` receives the signed APK, `build-metadata.json`, `SHA256SUMS` and
`patched-brave-core.tar.gz`. The source archive only contains committed
brave-core files. To install the pinned build from WSL using Windows platform
tools after checking the hashes:

```bash
(cd dist && sha256sum -c SHA256SUMS)
adb.exe install -r "$(wslpath -w "$PWD"/dist/brave-chrome-sync-*-android-arm64.apk)"
```

Use the same package and signing key for updates. Installation is separate
from compilation. The build does not connect to a phone.

## Checks

```bash
python3 -m unittest discover -s tests -v
python3 scripts/build.py check --work "$HOME/brave-check-pin"
python3 scripts/build.py check --nightly --work "$HOME/brave-check-nightly"
python3 tests/check_accounts.py "$HOME/brave-check-chromium" --download \
  --core "$HOME/brave-check-pin/checkout/src/brave"
python3 tests/check_browser.py "$HOME/brave-check-pin/checkout/src/brave" \
  --libs "$HOME/brave-check-chromium"
```

The signing test uses Android SDK platform 35 and a throwaway fixture. The
source checks exercise Brave's TypeScript argument parser, version and package
selection, and the actual patched C++ startup and policy functions against a
small test feature registry. The account check compiles the checkout's account
provider against Chromium's interfaces, the Android SDK and Play services, then runs it
through simulated account switching, removal, consent and failures. None of
these compile or launch the browser.

On a device, check that Settings → Extensions opens on a fresh profile.
Install a test extension, check its permissions and verify it runs after a cold
restart. Disable `brave://flags/#brave-android-extensions`, restart and confirm
the extension stops. Reset the flag to Default and restart. Check Shields with
a custom filter on a test page and confirm filter-list updates separately.
Open a private tab and confirm it loads and shows no account.

Check the interface in light and dark themes: the site information button in
the address bar, the Shields row in the menu on a website, the home button, settings
and its search, and the first-run screens on a fresh profile.

For a Google variant use a test account: add it, sync a bookmark in each
direction, switch accounts, sign out, and confirm that account passwords are gone
afterwards. For the `brave` backend, join a test chain with another Brave device
and check a bookmark in each direction after a restart.

## Automation

| Workflow | When | What |
| --- | --- | --- |
| `checks.yml` | pushes to `main`, pull requests | Tests, then replays the patches on the pin and the newest Nightly |
| `track-upstream.yml` | daily | Starts `build-release.yml` unless a build is running |
| `build-release.yml` | started by the above or by hand | Builds, signs and publishes a release |

A build picks the newest Brave Nightly at or above the pin, and stops at once if that
version and these patches already have a release. If the patches no longer apply, it
fails within minutes and nothing is published.

GitHub ends a job after six hours, which is too short for Chromium. The compile jobs
therefore run in a row, each handing its complete build tree to the next as a
checkpoint (`scripts/stage.py`, `scripts/checkpoint.py`). To continue a failed run,
start `build-release.yml` with its `upstream_tag`, run ID and last checkpoint number.
`build_stages` in `config.json` limits the number of jobs; run
`python3 scripts/generate_workflow.py` after changing it.

Repository secrets:

| Secret | Used by |
| --- | --- |
| `BRAVE_SERVICES_KEY`, `GOOGLE_API_KEY`, `GOOGLE_DEFAULT_CLIENT_ID`, `GOOGLE_DEFAULT_CLIENT_SECRET` | the compile jobs; readable in the published APK |
| `APK_KEYSTORE_BASE64`, `APK_ALIAS`, `APK_STORE_PASSWORD` | the signing step only, in a job that runs no Brave code |

Pull requests from forks cannot read them. Increase `patch_revision` in `config.json`
when a change should reach installed browsers on the same Brave version.

See [CREDITS.md](CREDITS.md) for the projects this builds on.

The Android patches and controller are provided under [MPL-2.0](LICENSE).
Brave, Chromium and third-party code retain their respective licenses.
