package org.chromium.components.signin;

import android.accounts.Account;
import android.accounts.AccountManager;
import android.app.Activity;
import android.os.Bundle;
import android.os.Handler;
import com.google.android.gms.auth.GoogleAuthUtil;
import java.lang.reflect.Proxy;
import java.util.ArrayList;
import java.util.List;
import org.chromium.base.ApplicationState;
import org.chromium.base.ApplicationStatus;
import org.chromium.chrome.browser.profiles.Profile;
import org.chromium.chrome.browser.settings.SettingsActivity;
import org.chromium.chrome.browser.signin.services.IdentityServicesProvider;
import org.chromium.components.signin.AccountManagerDelegate.CapabilityResponse;
import org.chromium.components.signin.base.AccountCapabilities;
import org.chromium.components.signin.base.AccountInfo;
import org.chromium.components.signin.identitymanager.IdentityManager;
import org.chromium.components.signin.identitymanager.PrimaryAccountChangeEvent;
import org.chromium.google_apis.gaia.GoogleServiceAuthErrorState;
import org.chromium.ui.base.WindowAndroid;

/** Host-only scenarios. The provider and Chromium interfaces were compiled against real SDKs. */
public final class AccountTest {
    private static final Account first = new Account("first@example.test", "com.google");
    private static final Account second = new Account("second@example.test", "com.google");
    private static final AndroidAccountManagerDelegate delegate = new AndroidAccountManagerDelegate();

    interface Request { void run() throws AuthException; }

    private static void expectFailure(Request request, int state) {
        try {
            request.run();
            throw new AssertionError("Unexpected grant");
        } catch (AuthException e) {
            assert e.getAuthError().state == state;
            assert !e.stringifyCausalChain().contains(first.name);
        }
    }

    public static void main(String[] args) throws Exception {
        int[] changes = {0};
        delegate.attachAccountsChangeObserver(() -> changes[0]++);
        Handler.drain();
        AccountManager.visible = new Account[] {first};
        GoogleAuthUtil.ids.put(first.name, "101");
        var original = delegate.getPlatformAccountsSynchronous().get(0);
        assert original.getEmail().equals(first.name);
        assert delegate.getAccessTokenForPlatformAccount(original, "read").getToken().equals("fixture");
        delegate.invalidateAccessTokenForPlatformAccount("fixture");
        assert "fixture".equals(GoogleAuthUtil.invalidated);
        delegate.createAddAccountIntent(first.name, intent -> { assert intent != null; });
        Handler.drain();
        ApplicationStatus.listener.onApplicationStateChange(ApplicationState.HAS_RUNNING_ACTIVITIES);
        ApplicationStatus.listener.onApplicationStateChange(ApplicationState.HAS_RUNNING_ACTIVITIES);
        assert changes[0] == 1;
        AccountManager.visible = new Account[] {second, first};
        AccountManager.observer.onAccountsUpdated(AccountManager.visible);
        assert changes[0] == 2;
        try {
            delegate.getAccountsSynchronous();
            throw new AssertionError("Published an incomplete snapshot");
        } catch (AccountManagerDelegateException expected) {
            assert original.getId().equals(delegate.getAccountGaiaId(first.name));
        }
        GoogleAuthUtil.ids.put(second.name, "202");
        assert delegate.getAccountsSynchronous().length == 2;

        String fullName = AccountCapabilitiesConstants.IS_SUBJECT_TO_PARENTAL_CONTROLS_CAPABILITY_NAME;
        String key = fullName.substring("accountcapabilities/".length());
        var info = new AccountInfo.Builder(first.name, original.getId())
                .accountCapabilities(new AccountCapabilities(new String[] {fullName}, new boolean[] {true}))
                .build();
        IdentityServicesProvider.manager = (IdentityManager) Proxy.newProxyInstance(
                AccountTest.class.getClassLoader(), new Class<?>[] {IdentityManager.class},
                (proxy, method, params) -> switch (method.getName()) {
                    case "addObserver", "removeObserver", "getPrimaryAccountInfo" -> null;
                    case "getExtendedAccountInfoForAccountsWithRefreshToken" -> List.of(info);
                    default -> throw new AssertionError(method);
                });
        Profile privateProfile = new Profile();
        privateProfile.privateMode = true;
        delegate.onProfileAdded(privateProfile);
        assert delegate.hasCapability(first, key) == CapabilityResponse.EXCEPTION;
        Profile profile = new Profile();
        delegate.onProfileAdded(profile);
        delegate.onExtendedAccountInfoUpdated(info);
        Handler.drain();
        assert changes[0] == 3;
        assert delegate.hasCapability(first, key) == CapabilityResponse.YES;
        assert delegate.hasCapability(second, key) == CapabilityResponse.EXCEPTION;

        int denied = GoogleServiceAuthErrorState.INVALID_GAIA_CREDENTIALS;
        expectFailure(() -> delegate.getAccessToken(first, "oauth2:offline"),
                GoogleServiceAuthErrorState.CONNECTION_FAILED);
        expectFailure(() -> delegate.getAccessToken(first, "oauth2: "), denied);
        expectFailure(() -> delegate.getAccessToken(first, "oauth2:consent"), denied);
        var settings = new SettingsActivity();
        var launches = new ArrayList<WindowAndroid.IntentCallback>();
        settings.tracker = (intent, callback, error) -> {
            assert intent == GoogleAuthUtil.consent;
            launches.add(callback);
            return 42;
        };
        List<Boolean> results = new ArrayList<>();
        AccountManager.response = new Bundle();
        AccountManager.response.putBoolean("booleanResult", true);
        AccountManager.response.putString("authAccount", first.name);
        delegate.updateCredentials(second, settings, results::add);
        delegate.confirmCredentials(second, null, reply -> { assert reply == null; });
        Handler.drain();
        assert launches.isEmpty() && results.equals(List.of(false));
        delegate.updateCredentials(first, settings, results::add);
        Handler.drain();
        launches.remove(0).onIntentCompleted(0, null);
        delegate.updateCredentials(first, settings, results::add);
        Handler.drain();
        launches.remove(0).onIntentCompleted(Activity.RESULT_OK, null);
        assert results.equals(List.of(false, false, true));

        GoogleAuthUtil.duringRequest = () -> delegate.onPrimaryAccountChanged(
                new PrimaryAccountChangeEvent(PrimaryAccountChangeEvent.Type.CLEARED));
        expectFailure(() -> delegate.getAccessToken(first, "oauth2:read"), denied);
        GoogleAuthUtil.duringRequest = null;
        GoogleAuthUtil.ids.put(first.name, "303");
        delegate.getAccountsSynchronous();
        expectFailure(() -> delegate.getAccessTokenForPlatformAccount(original, "read"), denied);
        assert delegate.hasCapability(first, key) == CapabilityResponse.EXCEPTION;
        AccountManager.visible = new Account[] {second};
        delegate.getAccountsSynchronous();
        assert delegate.getAccountGaiaId(first.name) == null;
        expectFailure(() -> delegate.getAccessToken(first, "oauth2:read"), denied);
        delegate.onProfileDestroyed(profile);
    }
}
