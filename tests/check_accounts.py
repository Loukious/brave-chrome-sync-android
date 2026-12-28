"""Check Chromium's Android account provider without building or starting the browser."""
import argparse
import base64
from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import zipfile


SIGNIN = "components/signin/public/android/java/src/org/chromium/components/signin"
JAVA_LIST = "components/signin/public/android/java_sources.gni"
RESPONSE = "android/java/org/chromium/chrome/browser/google_signin/GoogleSigninResponse.java"
RETRY = SIGNIN + "/ConnectionRetry.java"
CAPABILITIES = "components/signin/public/android/java_templates/AccountCapabilitiesConstants.template"
SOURCES = {
    SIGNIN: ["AccountManagerDelegate", "AccountManagerDelegateException", "AccessTokenData",
             "AccountsChangeObserver", "AuthException", "PlatformAccount", "base/AccountCapabilities",
             "base/AccountInfo", "base/CoreAccountInfo", "identitymanager/IdentityManager",
             "identitymanager/PrimaryAccountChangeEvent"],
    "base/android/java/src/org/chromium/base": ["Callback"],
    "google_apis/gaia/android/java/src/org/chromium/google_apis/gaia": ["GaiaId", "CoreAccountId"],
    "net/android/java/src/org/chromium/net": ["ChromiumNetworkAdapter", "NetworkTrafficAnnotationTag"],
    "third_party/jni_zero/java/src/org/jni_zero": ["CalledByNative", "JniType", "UsedReflectively",
                                                 "JNINamespace"],
    "build/android/java/src/org/chromium/build/annotations":
        ["ServiceImpl", "NullMarked", "NullUnmarked", "Nullable", "Contract"],
}


def java_sources():
    return [f"{folder}/{name}.java" for folder, names in SOURCES.items() for name in names]


MIRROR = "https://raw.githubusercontent.com/chromium/chromium/{}/{}"
ORIGIN = "https://chromium.googlesource.com/chromium/src/+/refs/tags/{}/{}?format=TEXT"
AUTH_URL = ("https://dl.google.com/dl/android/maven2/com/google/android/gms/play-services-auth-base/"
            "18.3.0/play-services-auth-base-18.3.0.aar")
AUTH_SHA256 = "a435a7aae89b1977b2441d5bd24b70bf3a002d297b5796163a07c5cfc4f0958e"
# Android's org.json implementation, packaged for the JVM. The SDK's android.jar has only stubs.
JSON_URL = ("https://repo1.maven.org/maven2/com/vaadin/external/google/android-json/"
            "0.0.20131108.vaadin1/android-json-0.0.20131108.vaadin1.jar")
JSON_SHA256 = "dfb7bae2f404cfe0b72b4d23944698cb716b7665171812a0a4d0f5926c0fac79"


def fetch(url, attempts=5):
    """These servers are sometimes overloaded, which must not stop a release."""
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(url, timeout=60) as response:
                return response.read()
        except OSError as error:
            permanent = isinstance(error, urllib.error.HTTPError) and error.code in (403, 404)
            if permanent or attempt == attempts:
                raise
            print(f"{url}: {error}; trying again", flush=True)
            time.sleep(attempt * 5)


def chromium_file(version, name):
    try:
        return fetch(MIRROR.format(version, name), attempts=2)
    except OSError:
        return base64.b64decode(fetch(ORIGIN.format(version, name)), validate=True)


def download(src, core):
    """Fetch only the files compiled below, for machines without a Chromium checkout."""
    version = json.loads((core / "package.json").read_text())["config"]["projects"]["chrome"]["tag"]
    src = src / version
    for name in [*java_sources(), CAPABILITIES, RETRY, "build/android/gyp/compile_java.py",
                 "components/signin/internal/identity_manager/account_capabilities_list.h"]:
        path = src / name
        if not path.exists():
            data = chromium_file(version, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
    return src


def library(path, url, sha256):
    """Download a pinned library once."""
    if not path.exists():
        data = fetch(url)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    if hashlib.sha256(path.read_bytes()).hexdigest() != sha256:
        raise ValueError(f"Unexpected library contents: {path}")
    return path


def check_retry(src, core):
    """A failed token request must come back while online, or sync waits for it forever."""
    patch = core / "patches" / (RETRY.replace("/", "-") + ".patch")
    if not patch.exists():
        return
    base, gaia = "org.chromium.base.", "org.chromium.google_apis.gaia."
    signin = "org.chromium.components.signin."
    stubs = {
        "androidx.annotation.MainThread": "@interface MainThread {}",
        "org.chromium.build.annotations.NullMarked": "@interface NullMarked {}",
        "org.chromium.build.annotations.Nullable":
            "@java.lang.annotation.Target(java.lang.annotation.ElementType.TYPE_USE) @interface Nullable {}",
        base + "Log": "class Log { public static void w(String tag, String text, Object... args) {} }",
        base + "ThreadUtils": "class ThreadUtils { public static void assertOnUiThread() {} }",
        base + "task.AsyncTask":
            "abstract class AsyncTask<T> { public static final Object THREAD_POOL_EXECUTOR = null;"
            " public abstract T doInBackground(); public abstract void onPostExecute(T result);"
            " public void executeOnExecutor(Object executor) { onPostExecute(doInBackground()); } }",
        gaia + "GoogleServiceAuthErrorState":
            "class GoogleServiceAuthErrorState { public static final int NONE = 0, CONNECTION_FAILED = 3; }",
        gaia + "GoogleServiceAuthError":
            "class GoogleServiceAuthError { final int state;"
            " public GoogleServiceAuthError(int state) { this.state = state; }"
            " public int getState() { return state; }"
            " public boolean isTransientError() { return state == 3; } }",
        signin + "AccessTokenData": "class AccessTokenData {}",
        signin + "AuthException":
            "class AuthException extends Exception { public String stringifyCausalChain() { return null; }"
            f" public {gaia}GoogleServiceAuthError getAuthError()"
            f" {{ return new {gaia}GoogleServiceAuthError(3); }} }}",
        "org.chromium.net.NetworkChangeNotifier":
            "class NetworkChangeNotifier { public interface ConnectionTypeObserver {"
            " void onConnectionTypeChanged(int type); }"
            " public static boolean online; public static ConnectionTypeObserver observer;"
            " public static boolean isInitialized() { return true; }"
            " public static boolean isOnline() { return online; }"
            " public static void addConnectionTypeObserver(ConnectionTypeObserver o) { observer = o; }"
            " public static void removeConnectionTypeObserver(ConnectionTypeObserver o) { observer = null; } }",
    }
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        source = folder / RETRY
        source.parent.mkdir(parents=True)
        source.write_bytes((src / RETRY).read_bytes())
        if "|| NetworkChangeNotifier.isOnline()" not in source.read_text():
            subprocess.run(["git", "apply", patch.resolve()], cwd=folder, check=True)
        files = [source, Path(__file__).parent / "accounts/ConnectionRetryTest.java"]
        for name, body in stubs.items():
            package, cls = name.rsplit(".", 1)
            path = folder / (cls + ".java")
            path.write_text(f"package {package}; public {body}\n")
            files.append(path)
        subprocess.run(["javac", "-proc:none", "-d", folder, *files], check=True)
        subprocess.run(["java", "-ea", "-cp", folder, signin + "ConnectionRetryTest"], check=True)
    print("ConnectionRetry: failures while online and offline OK")


def compile_delegate(src, core, android, auth, json_jar):
    # The patched checkout lists the provider it was built with.
    listed = re.findall(r'signin/(\w+)\.java"', (core / JAVA_LIST).read_text())
    web = "WebAccountManagerDelegate" in listed
    provider = "WebAccountManagerDelegate" if web else "AndroidAccountManagerDelegate"
    service = core / SIGNIN / (provider + ".java")
    # Exercise Chromium's own @ServiceImpl scanner without importing gclient's
    # Android device runtime (not installed until the dependency sync finishes).
    scanner = (src / "build/android/gyp/compile_java.py").read_text()
    parser = scanner[scanner.index("_PACKAGE_RE ="):scanner.index("def _CreateGlobFilter")]
    namespace = {"re": re}
    exec(compile(parser, "compile_java.py", "exec"), namespace)
    services = defaultdict(list)
    namespace["ParseJavaSource"](service.read_text(), services)
    prefix = "org.chromium.components.signin."
    if services != {prefix + "AccountManagerDelegate": [prefix + provider]}:
        raise ValueError(f"Unexpected Android account service registration: {services}")

    files = [core / SIGNIN / (item + ".java") for item in listed]
    files += [src / item for item in java_sources()]
    if web:
        files.append(core / RESPONSE)
    browser = "org.chromium.chrome.browser."
    profiles = browser + "profiles."
    tracker = "org.chromium.ui.base.IntentRequestTracker"
    activity = (" extends android.app.Activity { public " + tracker + " tracker;"
                " public " + tracker + " getIntentRequestTracker() { return tracker; } }")
    # Stand-ins only for generated flags/enums, annotations and unrelated
    # Chromium application plumbing. Android and GMS classes come from real jars.
    stubs = {
        "androidx.annotation.IntDef": "@interface IntDef { long[] value(); }",
        "com.google.errorprone.annotations.DoNotMock": "@interface DoNotMock { String value(); }",
        "org.chromium.base.ContextUtils":
            "class ContextUtils { public static android.content.Context context;"
            " public static android.content.Context getApplicationContext() { return context; } }",
        "org.chromium.base.task.TaskTraits":
            "interface TaskTraits { int BEST_EFFORT_MAY_BLOCK = 1, USER_VISIBLE_MAY_BLOCK = 2; }",
        "org.chromium.base.task.PostTask":
            "class PostTask { public static void postTask(int traits, Runnable task) { task.run(); } }",
        "org.chromium.base.ApplicationState":
            "interface ApplicationState { int HAS_RUNNING_ACTIVITIES = 1; }",
        "org.chromium.base.ApplicationStatus":
            "class ApplicationStatus { public interface ApplicationStateListener {"
            " void onApplicationStateChange(int state); } public static ApplicationStateListener listener;"
            " public static void registerApplicationStateListener(ApplicationStateListener l) { listener = l; } }",
        profiles + "Profile":
            "class Profile { public boolean privateMode; public boolean isOffTheRecord() { return privateMode; }"
            " public boolean shutdownStarted() { return false; } public boolean isInitialProfile() { return true; } }",
        profiles + "ProfileManager":
            "class ProfileManager { public interface Observer { void onProfileAdded(Profile profile);"
            " void onProfileDestroyed(Profile profile); } public static void addObserver(Observer o) {}"
            " public static boolean isInitialized() { return false; }"
            " public static java.util.List<Profile> getLoadedProfiles() { return java.util.List.of(); } }",
        browser + "signin.services.IdentityServicesProvider":
            "class IdentityServicesProvider { public static IdentityServicesProvider get() {"
            " return new IdentityServicesProvider(); } public static " + prefix + "identitymanager.IdentityManager manager;"
            " public " + prefix + "identitymanager.IdentityManager getIdentityManager(" + profiles + "Profile p)"
            " { return manager; } }",
        "org.chromium.ui.base.WindowAndroid":
            "class WindowAndroid { public interface IntentCallback {"
            " void onIntentCompleted(int code, android.content.Intent data); } }",
        tracker: "interface IntentRequestTracker { int showCancelableIntent(android.content.Intent i,"
                 " WindowAndroid.IntentCallback c, Integer error); }",
        browser + "init.AsyncInitializationActivity": "class AsyncInitializationActivity" + activity,
        browser + "settings.SettingsActivity": "class SettingsActivity" + activity,
        "org.chromium.components.extensions.ExtensionsBuildflags":
            "class ExtensionsBuildflags { public static final boolean ENABLE_EXTENSIONS_CORE = true; }",
        prefix + "Tribool": "@interface Tribool { int UNKNOWN = -1, FALSE = 0, TRUE = 1; }",
        prefix + "SigninConstants": 'class SigninConstants { public static final String NO_HOSTED_DOMAIN_FOUND = "none"; }',
        prefix + "AccountEmailDisplayHook":
            "interface AccountEmailDisplayHook { static boolean canHaveEmailAddressDisplayed(String s) { return true; } }",
        prefix + "AccountUtils":
            'class AccountUtils { public static final String GOOGLE_ACCOUNT_TYPE = "com.google";'
            ' public static android.accounts.Account createAccountFromEmail(String s) {'
            ' return new android.accounts.Account(s, GOOGLE_ACCOUNT_TYPE); } }',
        prefix + "SigninFeatureMap":
            "class SigninFeatureMap { static SigninFeatureMap sMigrateAccountManagerDelegate;"
            " native boolean isEnabled(); }",
        "org.chromium.google_apis.gaia.GoogleServiceAuthError":
            "class GoogleServiceAuthError { public final int state;"
            " public GoogleServiceAuthError(int state) { this.state = state; } }",
        "org.chromium.google_apis.gaia.GoogleServiceAuthErrorState":
            "class GoogleServiceAuthErrorState { public static final int INVALID_GAIA_CREDENTIALS = 1,"
            " CONNECTION_FAILED = 3, SERVICE_ERROR = 12, SCOPE_LIMITED_UNRECOVERABLE_ERROR = 14; }",
    }
    if web:
        stubs[browser + "google_signin.GoogleSigninActivity"] = (
            "class GoogleSigninActivity { public static String[] config;"
            " public static String[] getClientConfig() { return config; }"
            " public static android.content.Intent createIntent(android.content.Context c, String email,"
            " org.chromium.google_apis.gaia.GaiaId id) { return new android.content.Intent(); } }")
    for name in ("MainThread", "WorkerThread", "AnyThread", "VisibleForTesting"):
        stubs["androidx.annotation." + name] = "@interface " + name + " {}"
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        # Use Chromium's real Android capability names and prefix, including platform guards.
        (folder / "build").mkdir()
        (folder / "build/build_config.h").write_text("#define BUILDFLAG(x) x\n#define IS_ANDROID 1\n")
        constants = folder / "AccountCapabilitiesConstants.java"
        subprocess.run(["cpp", "-x", "c", "-P", "-I", folder, "-I", src, src / CAPABILITIES,
                        "-o", constants], check=True)
        files.append(constants)
        with zipfile.ZipFile(auth) as aar:
            jar = folder / "auth-base.jar"
            jar.write_bytes(aar.read("classes.jar"))
        for name, body in stubs.items():
            package, cls = name.rsplit(".", 1)
            path = folder / (cls + ".java")
            path.write_text(f"package {package}; public {body}\n")
            files.append(path)
        subprocess.run(["javac", "-proc:none", "-d", folder, "-cp",
                        os.pathsep.join(map(str, (android, jar))), *files], check=True)
        # Compile the runtime doubles separately so they cannot mask a wrong Android/GMS signature.
        fixtures = Path(__file__).parent / "accounts"
        test = "WebAccountTest" if web else "AccountTest"
        doubles = [p for p in fixtures.glob("*.java")
                   if p.stem == test or not p.stem.endswith("Test")]
        classpath = os.pathsep.join(map(str, (folder, json_jar, android, jar)))
        subprocess.run(["javac", "-proc:none", "-d", folder, "-cp", classpath, *doubles], check=True)
        # The Android doubles replace android.* classes only; the JDK is untouched.
        subprocess.run(["java", "-ea", "-cp", classpath, prefix + test, folder], check=True)
    print(f"{provider}: registration, Android signatures and simulated account lifecycle OK")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("src", type=Path, help="Chromium src directory")
    parser.add_argument("--core", type=Path, help="Patched brave-core checkout")
    parser.add_argument("--android", type=Path, help="Android SDK platform android.jar")
    parser.add_argument("--libs", type=Path, help="Where to keep two pinned libraries (default: SRC)")
    parser.add_argument("--download", action="store_true",
                        help="Fetch the few required Chromium files into SRC (needs --core)")
    args = parser.parse_args()
    if args.download and not args.core:
        parser.error("--download needs --core")
    core = args.core or args.src / "brave"
    libs = args.libs or args.src
    src = download(args.src, core) if args.download else args.src
    check_retry(src, core)
    compile_delegate(src, core,
                     args.android or Path(os.environ["ANDROID_HOME"]) / "platforms/android-35/android.jar",
                     library(libs / "auth-base.aar", AUTH_URL, AUTH_SHA256),
                     library(libs / "android-json.jar", JSON_URL, JSON_SHA256))
