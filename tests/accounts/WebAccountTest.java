package org.chromium.components.signin;

import android.accounts.Account;
import android.accounts.AccountManager;
import android.app.Activity;
import android.content.Context;
import android.os.Handler;
import com.sun.net.httpserver.HttpServer;
import java.io.File;
import java.lang.reflect.Proxy;
import java.net.InetSocketAddress;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.security.Security;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import org.chromium.base.ContextUtils;
import org.chromium.chrome.browser.google_signin.GoogleSigninActivity;
import org.chromium.chrome.browser.google_signin.GoogleSigninResponse;
import org.chromium.chrome.browser.profiles.Profile;
import org.chromium.chrome.browser.settings.SettingsActivity;
import org.chromium.chrome.browser.signin.services.IdentityServicesProvider;
import org.chromium.components.signin.base.AccountInfo;
import org.chromium.components.signin.identitymanager.IdentityManager;
import org.chromium.components.signin.identitymanager.PrimaryAccountChangeEvent;
import org.chromium.google_apis.gaia.GaiaId;
import org.chromium.google_apis.gaia.GoogleServiceAuthErrorState;
import org.chromium.ui.base.WindowAndroid;

/** Host-only scenarios against a local token server and a fake phone Keystore. */
public final class WebAccountTest {
    private static final GaiaId ONE = new GaiaId("101");
    private static final GaiaId TWO = new GaiaId("202");
    private static final Account first = new Account("first@example.test", "com.google");
    private static final Account second = new Account("Se.cond@gmail.com", "com.google");
    private static final List<Map<String, String>> requests = new ArrayList<>();
    private static final List<String> revoked = new ArrayList<>();
    private static int leaked;
    private static AccountInfo primary;

    private static String server() throws Exception {
        var server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/", exchange -> {
            Map<String, String> form = new HashMap<>();
            for (String pair : new String(exchange.getRequestBody().readAllBytes(),
                    StandardCharsets.UTF_8).split("&")) {
                String[] parts = pair.split("=", 2);
                form.put(parts[0], URLDecoder.decode(parts[1], StandardCharsets.UTF_8));
            }
            String path = exchange.getRequestURI().getPath();
            int status = 200;
            String reply = "{}";
            if (path.equals("/elsewhere")) {
                leaked++;
            } else if (path.equals("/revoke")) {
                revoked.add(form.get("token"));
            } else {
                requests.add(form);
                String key = form.getOrDefault("code", form.getOrDefault("scope", ""));
                switch (key) {
                    case "4/ok+/code" -> reply =
                            "{\"refresh_token\":\"refresh-1\",\"access_token\":\"a\",\"expires_in\":3600}";
                    case "bound" -> reply =
                            "{\"refresh_token\":\"r\",\"refresh_token_type\":\"bound_to_key\"}";
                    case "expired" -> { status = 400; reply = "{\"error\":\"invalid_grant\"}"; }
                    case "forbidden" -> { status = 400; reply = "{\"error\":\"invalid_scope\"}"; }
                    case "client" -> { status = 401; reply = "{\"error\":\"invalid_client\"}"; }
                    case "busy" -> { status = 403; reply = "{\"error\":\"rate_limit_exceeded\"}"; }
                    case "down" -> { status = 502; reply = "<html>proxy</html>"; }
                    case "empty" -> {}
                    case "moved" -> {
                        status = 307;
                        exchange.getResponseHeaders().add("Location", "/elsewhere");
                    }
                    default -> reply = "{\"access_token\":\"access:" + form.get("refresh_token")
                            + "\",\"expires_in\":3600}";
                }
            }
            byte[] data = reply.getBytes(StandardCharsets.UTF_8);
            exchange.sendResponseHeaders(status, data.length);
            exchange.getResponseBody().write(data);
            exchange.close();
        });
        server.start();
        return "http://127.0.0.1:" + server.getAddress().getPort();
    }

    interface Request { void run() throws Exception; }

    private static void expectState(int state, Request request) throws Exception {
        try {
            request.run();
            throw new AssertionError("Unexpected grant");
        } catch (AuthException e) {
            assert e.getAuthError().state == state : e.getAuthError().state;
            String text = e.stringifyCausalChain();
            assert !text.contains(first.name) && !text.contains("refresh") && !text.contains("secret");
        }
    }

    private static void headers() {
        var single = GoogleSigninResponse.parse(
                "action=SIGNIN,id=101,email=a%2Bb%40example.test,authuser=0,authorization_code=4%2Fok+%2Fcode");
        assert single.gaiaId.equals("101") && single.email.equals("a+b@example.test");
        assert single.code.equals("4/ok+/code") : single.code;
        var grouped = GoogleSigninResponse.parse(
                "action=SIGNIN;id=1;email=a@x.test;authorization_code=c1,id=2;email=b@x.test;authorization_code=c2");
        assert grouped.gaiaId.equals("1") && grouped.code.equals("c1");
        assert GoogleSigninResponse.parse(
                "action=SIGNIN,id=1,email=a@x.test,no_authorization_code=true").code.isEmpty();
        for (String bad : List.of("", "action=SIGNOUT,id=1,email=a", "action=SIGNIN,email=a",
                "action=SIGNIN,id=1", "action=SIGNIN,id=a@x,email=b", "action=SIGNIN,id=1,email=%zz")) {
            assert GoogleSigninResponse.parse(bad) == null : bad;
        }
    }

    private static void tokens(String[] config) throws Exception {
        var client = new GoogleTokenClient(config);
        assert client.exchange("4/ok+/code", "device").equals("refresh-1");
        var sent = requests.get(0);
        assert sent.get("client_id").equals("id") && sent.get("client_secret").equals("secret/+=");
        assert sent.get("grant_type").equals("authorization_code");
        assert sent.get("device_id").equals("device") && sent.get("device_type").equals("chrome");
        assert sent.get("scope").equals("https://www.google.com/accounts/OAuthLogin");
        var access = client.refresh("refresh-1", "scope-a scope-b");
        long remaining = access.getExpirationTimeSecs() - System.currentTimeMillis() / 1000;
        assert remaining > 3500 && remaining < 3600 : remaining;
        assert requests.get(1).get("scope").equals("scope-a scope-b");
        for (String code : List.of("bound", "expired", "forbidden", "client")) {
            try {
                client.exchange(code, "device");
                throw new AssertionError(code);
            } catch (GoogleTokenClient.RejectedException expected) {
                assert !expected.code.isEmpty();
            }
        }
        for (String code : List.of("busy", "down", "empty", "moved")) {
            try {
                client.exchange(code, "device");
                throw new AssertionError(code);
            } catch (java.io.IOException expected) {
                // Retried later.
            }
        }
        assert leaked == 0 : "Sent the client secret to a redirect target";
    }

    private static void storage(File file) throws Exception {
        var store = new WebAccountStore(file);
        String device = store.deviceId();
        store.put(new WebAccountStore.Entry(first.name, ONE, "refresh-1", first.name, 5));
        store.put(new WebAccountStore.Entry("second@gmail.com", TWO, "refresh-2", "", 6));
        store.put(new WebAccountStore.Entry(first.name, ONE, "refresh-3", first.name, 7));
        String raw = Files.readString(file.toPath(), StandardCharsets.ISO_8859_1);
        assert !raw.contains("refresh") && !raw.contains("example") && !raw.contains(device);
        var reopened = new WebAccountStore(file);
        assert reopened.deviceId().equals(device) && reopened.list().size() == 2;
        assert reopened.find(ONE).refreshToken.equals("refresh-3");
        assert reopened.find(ONE).authTimeMillis == 7;
        // Closing the browser right after signing out must not bring the account back.
        reopened.setSignedOut(ONE, true);
        assert reopened.list().size() == 2;
        assert new WebAccountStore(file).find(ONE) == null;
        byte[] data = Files.readAllBytes(file.toPath());
        data[data.length / 2] ^= 1;
        Files.write(file.toPath(), data);
        assert new WebAccountStore(file).list().isEmpty();
        Files.write(file.toPath(), new byte[] {1, 2, 3});
        assert new WebAccountStore(file).list().isEmpty();
        store.put(new WebAccountStore.Entry(first.name, ONE, "refresh-1", "", 5));
        FakeKeystore.keys.clear();
        var afterReset = new WebAccountStore(file);
        assert afterReset.list().isEmpty();
        afterReset.put(new WebAccountStore.Entry(first.name, ONE, "refresh-4", "", 5));
        assert new WebAccountStore(file).find(ONE).refreshToken.equals("refresh-4");
        assert WebAccountStore.sameEmail("Se.cond@googlemail.com", "second@gmail.com");
        vaultKeys(new File(file.getPath() + "-keys"));
        assert !WebAccountStore.sameEmail("se.cond@example.test", "second@example.test");
    }

    private static void vaultKeys(File file) throws Exception {
        var store = new WebVaultKeyStore(file);
        assert store.find(ONE) == null;
        byte[] old = "old-vault-key".getBytes(StandardCharsets.UTF_8);
        byte[] latest = "new-vault-key".getBytes(StandardCharsets.UTF_8);
        store.put(ONE, new WebVaultKeyStore.Keys(List.of(old, latest), 7));
        store.put(TWO, new WebVaultKeyStore.Keys(List.of(old), 1));
        assert !Files.readString(file.toPath(), StandardCharsets.ISO_8859_1).contains("vault-key");
        var reopened = new WebVaultKeyStore(file).find(ONE);
        assert java.util.Arrays.equals(reopened.keys.get(1), latest);
        assert reopened.versionAt(0) == 6 && reopened.versionAt(1) == 7;
        store.remove(ONE);
        var after = new WebVaultKeyStore(file);
        assert after.find(ONE) == null && after.find(TWO).lastVersion == 1;
        // Damage means verifying again, not a crash.
        Files.write(file.toPath(), new byte[40]);
        assert new WebVaultKeyStore(file).find(TWO) == null;
    }

    private static void setPrimary(WebAccountManagerDelegate delegate, Account account, GaiaId id) {
        primary = account == null ? null : new AccountInfo.Builder(account.name, id).build();
        delegate.onPrimaryAccountChanged(new PrimaryAccountChangeEvent(
                account == null ? PrimaryAccountChangeEvent.Type.CLEARED
                        : PrimaryAccountChangeEvent.Type.SET));
    }

    private static void lifecycle() throws Exception {
        var store = WebAccountStore.getInstance();
        AccountManager.visible = new Account[] {first, second};
        var delegate = new WebAccountManagerDelegate();
        int[] changes = {0};
        delegate.attachAccountsChangeObserver(() -> changes[0]++);
        IdentityServicesProvider.manager = (IdentityManager) Proxy.newProxyInstance(
                WebAccountTest.class.getClassLoader(), new Class<?>[] {IdentityManager.class},
                (proxy, method, params) -> switch (method.getName()) {
                    case "addObserver", "removeObserver" -> null;
                    case "getPrimaryAccountInfo" -> primary;
                    case "getExtendedAccountInfoForAccountsWithRefreshToken" -> List.of();
                    default -> throw new AssertionError(method);
                });
        Handler.drain();
        delegate.onProfileAdded(new Profile());
        // Accounts on the phone are suggestions only, never signed in by themselves.
        assert delegate.getAccountsSynchronous().length == 0;
        store.put(new WebAccountStore.Entry(first.name, ONE, "refresh-1", first.name, 11));
        store.put(new WebAccountStore.Entry("second@gmail.com", TWO, "refresh-2", second.name, 12));
        Handler.drain();
        assert changes[0] == 2;
        assert delegate.getAccountsSynchronous().length == 2;
        assert ONE.equals(delegate.getAccountGaiaId(first.name));
        assert delegate.getAccessToken(first, "oauth2:mail").getToken().equals("access:refresh-1");
        var platform = delegate.getPlatformAccountsSynchronous().get(0);
        assert delegate.getAccessTokenForPlatformAccount(platform, "mail").getToken()
                .equals("access:refresh-1");
        expectState(GoogleServiceAuthErrorState.INVALID_GAIA_CREDENTIALS,
                () -> delegate.getAccessToken(first, "oauth2:expired"));
        // One refused feature must not sign the user out of everything.
        expectState(GoogleServiceAuthErrorState.SCOPE_LIMITED_UNRECOVERABLE_ERROR,
                () -> delegate.getAccessToken(first, "oauth2:forbidden"));
        expectState(GoogleServiceAuthErrorState.SERVICE_ERROR,
                () -> delegate.getAccessToken(first, "oauth2:client"));
        expectState(GoogleServiceAuthErrorState.CONNECTION_FAILED,
                () -> delegate.getAccessToken(first, "oauth2:down"));

        var settings = new SettingsActivity();
        var pages = new ArrayList<WindowAndroid.IntentCallback>();
        settings.tracker = (intent, callback, error) -> { pages.add(callback); return 1; };
        List<Boolean> results = new ArrayList<>();
        delegate.updateCredentials(first, settings, results::add);
        delegate.updateCredentials(first, new Activity(), results::add);
        Handler.drain();
        pages.remove(0).onIntentCompleted(Activity.RESULT_OK, null);
        delegate.updateCredentials(first, settings, results::add);
        Handler.drain();
        pages.remove(0).onIntentCompleted(0, null);
        assert results.equals(List.of(false, true, false)) : results;
        delegate.confirmCredentials(first, null, reply -> {
            assert reply.getLong("lastAuthenticatedTime") == 11;
        });
        delegate.confirmCredentials(new Account("nobody@example.test", "com.google"), null,
                reply -> { assert reply == null; });
        Handler.drain();

        // Switching keeps the first account available, as Chrome does.
        setPrimary(delegate, first, ONE);
        setPrimary(delegate, null, null);
        setPrimary(delegate, second, TWO);
        Handler.advance();
        assert store.list().size() == 2 && !store.find(ONE).signedOut && revoked.isEmpty();
        // Signing out deletes and revokes the token.
        setPrimary(delegate, null, null);
        assert store.find(TWO).signedOut;
        Handler.advance();
        assert store.find(TWO) == null && revoked.equals(List.of("refresh-2")) : revoked;
        assert delegate.getAccountsSynchronous().length == 1;
        expectState(GoogleServiceAuthErrorState.INVALID_GAIA_CREDENTIALS,
                () -> delegate.getAccessToken(second, "oauth2:mail"));
        // Removing the account from the phone signs the browser out too.
        AccountManager.visible = new Account[] {second};
        AccountManager.observer.onAccountsUpdated(AccountManager.visible);
        assert delegate.getAccountsSynchronous().length == 0;
        assert revoked.equals(List.of("refresh-2", "refresh-1"));
        // An account that was never on the phone is unaffected by the phone's list.
        store.put(new WebAccountStore.Entry(first.name, ONE, "refresh-5", "", 13));
        assert delegate.getAccountsSynchronous().length == 1;
        GoogleSigninActivity.config = null;
        expectState(GoogleServiceAuthErrorState.INVALID_GAIA_CREDENTIALS,
                () -> delegate.getAccessToken(first, "oauth2:mail"));
    }

    public static void main(String[] args) throws Exception {
        Security.addProvider(new FakeKeystore());
        String url = server();
        String[] config = {"id", "secret/+=", url + "/token", url + "/revoke"};
        GoogleSigninActivity.config = config;
        ContextUtils.context = new Context();
        ContextUtils.context.files = new File(args[0]);
        headers();
        tokens(config);
        storage(new File(args[0], "store"));
        lifecycle();
        System.exit(0);
    }
}
