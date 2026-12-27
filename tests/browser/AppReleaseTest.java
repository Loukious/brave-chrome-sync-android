package org.chromium.chrome.browser.updates;

import org.json.JSONArray;
import org.json.JSONObject;

/** Release selection rules, run on the JVM with Android's own JSON classes. */
public class AppReleaseTest {
    private static final String DIGEST = "0123456789ab";
    private static final String HASH = "ab".repeat(32);

    private static String tag(String version, int revision, String digest) {
        return "v" + version + "-sync.r" + revision + "." + digest;
    }

    private static AppRelease installed(String tag, String time) throws Exception {
        return AppRelease.installed(
                new JSONObject().put("release_tag", tag).put("built_at", time).toString());
    }

    private static JSONObject release(String tag, String time) throws Exception {
        String base = "https://github.com/" + AppRelease.REPOSITORY + "/releases/download/" + tag;
        JSONArray assets = new JSONArray();
        for (String name :
                new String[] {
                    "brave-chrome-sync-" + tag + "-android-arm64.apk", "SHA256SUMS", "LICENSE"
                }) {
            assets.put(
                    new JSONObject()
                            .put("name", name)
                            .put("size", 9)
                            .put("digest", "sha256:" + HASH)
                            .put("browser_download_url", base + "/" + name));
        }
        return new JSONObject()
                .put("tag_name", tag)
                .put("draft", false)
                .put("prerelease", false)
                .put("published_at", time)
                .put("assets", assets);
    }

    private static String newest(AppRelease installed, JSONObject... releases) throws Exception {
        JSONArray list = new JSONArray();
        for (JSONObject release : releases) list.put(release);
        AppRelease result = AppRelease.newest(list.toString(), installed);
        return result == null ? null : result.tag;
    }

    public static void main(String[] args) throws Exception {
        String now = "2026-01-02T00:00:00Z";
        String later = "2026-01-03T00:00:00Z";
        String earlier = "2026-01-01T00:00:00Z";
        String current = tag("1.104.9", 2, DIGEST);
        AppRelease app = installed(current, now);
        assert app.version().equals("1.104.9");

        // Versions are numbers, not text, and beat the patch revision and the date.
        String next = tag("1.104.10", 1, DIGEST);
        assert next.equals(newest(app, release(current, now), release(next, earlier)));
        String revision = tag("1.104.9", 10, DIGEST);
        assert revision.equals(newest(app, release(revision, earlier)));
        assert next.equals(newest(app, release(revision, later), release(next, earlier)));
        // Never goes back, and does not reinstall itself.
        assert newest(app, release(tag("1.104.8", 9, DIGEST), later)) == null;
        assert newest(app, release(tag("1.104.9", 1, DIGEST), later)) == null;
        assert newest(app, release(current, later)) == null;
        // A rebuild of the same version counts only if it is newer.
        String rebuild = tag("1.104.9", 2, "ba9876543210");
        assert rebuild.equals(newest(app, release(rebuild, later)));
        assert newest(app, release(rebuild, earlier)) == null;

        // Unfinished, unusable or foreign releases are skipped without hiding good ones.
        assert newest(app, release(next, later).put("draft", true)) == null;
        assert newest(app, release(next, later).put("prerelease", true)) == null;
        assert newest(app, release(next, later).put("assets", new JSONArray())) == null;
        assert newest(app, release(next, later).put("tag_name", "nightly")) == null;
        JSONObject foreign = release(next, later);
        for (int i = 0; i < 3; i++) {
            JSONObject asset = foreign.getJSONArray("assets").getJSONObject(i);
            asset.put(
                    "browser_download_url",
                    asset.getString("browser_download_url").replace("Loukious", "someone"));
        }
        assert newest(app, foreign) == null;
        assert revision.equals(newest(app, foreign, new JSONObject(), release(revision, now)));

        // Both sources of the checksum have to agree.
        AppRelease good =
                AppRelease.newest(new JSONArray().put(release(next, later)).toString(), app);
        assert good.size == 9;
        String line = HASH + "  " + good.fileName() + "\n";
        assert HASH.equals(good.apkHash("00  other\n" + line));
        assert good.apkHash("") == null;
        assert good.apkHash(line + line) == null;
        assert good.apkHash("cd".repeat(32) + line.substring(64)) == null;
        assert good.apkHash("../" + line) == null;

        // A compressed copy is smaller, so it is preferred, whatever the order.
        for (int position : new int[] {0, 3}) {
            JSONObject packed = release(next, later);
            JSONArray assets = packed.getJSONArray("assets");
            JSONArray all = new JSONArray();
            JSONObject gzip = new JSONObject(assets.getJSONObject(0).toString());
            gzip.put("name", good.fileName() + ".gz").put("size", 4);
            gzip.put("digest", "sha256:" + "ef".repeat(32));
            gzip.put("browser_download_url", gzip.getString("browser_download_url") + ".gz");
            for (int i = 0; i <= 3; i++) {
                if (i == position) all.put(gzip);
                if (i < 3) all.put(assets.getJSONObject(i));
            }
            packed.put("assets", all);
            AppRelease small = AppRelease.newest(new JSONArray().put(packed).toString(), app);
            assert small.compressed && small.size == 4 && small.url.endsWith(".apk.gz");
            String both = line + "ef".repeat(32) + "  " + small.downloadName() + "\n";
            assert HASH.equals(small.apkHash(both));
            assert "ef".repeat(32).equals(small.downloadHash(both));
            assert small.downloadHash(line) == null;
            assert small.apkHash("ef".repeat(32) + "  " + small.downloadName() + "\n") == null;
            assert small.downloadHash(both.replace("ef", "12")) == null;
        }
        assert !good.compressed && good.url.endsWith(".apk");

        // Builds without a usable identity never update themselves.
        assert AppRelease.installed("{}") == null;
        assert AppRelease.installed("not json") == null;
        assert installed("v1.104.9", now) == null;
        System.out.println("Update selection OK");
    }
}
