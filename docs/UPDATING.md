# How the browser updates itself

Only the `google` backend, signed with the release key, updates itself. The code is in
`patches/updates`.

## Checking

An Android job checks every six hours, also while the browser is closed. It reads the
public list of releases of `Loukious/brave-chrome-sync-android` without an account.
**Settings → App updates** checks at once and shows the installed build.

Releases are named `v<Brave version>-sync.r<patch revision>.<digest>`. The higher Brave
version wins, then the higher patch revision, then the later release date. Drafts,
prereleases, incomplete releases and older versions are ignored. A file is used only if
it comes from this repository.

## Downloading

The background job downloads on unmetered networks only. On mobile data it shows a
notification instead. An interrupted download continues where it stopped.

Releases have the APK twice: as it is, and as a much smaller `.apk.gz`. The browser downloads
the small one when there is one and unpacks it, which briefly needs space for both.

The file must match the release's `SHA256SUMS` and, when present, the checksum GitHub
itself reports. The unpacked APK must match `SHA256SUMS` too. It must have the same package name and signing certificate as the
installed browser, and must not be older.

## Installing

Android closes an app to update it. The background job therefore installs only while the
browser is not on screen, and otherwise tries again later. Tabs, accounts and settings
stay.

Android needs one permission first: tap **App updates** and allow the browser to
"install unknown apps". From Android 12 on, updates then normally install without
another question. Android 10 and 11 always ask, through a notification or a dialog.

## What this protects against

Android refuses an update that is not signed with the same key, so even someone who could
replace the release files could not get another app installed. The key is stored in this
repository's Actions secrets and in the maintainer's own backup. Whoever controls both the
repository and its workflows can publish updates. Losing the key means installed browsers
can no longer be updated, only reinstalled.

There is no automatic way back to an older version, because Android does not allow it
without removing the app's data.
