package org.chromium.components.signin;

import org.chromium.google_apis.gaia.GoogleServiceAuthError;
import org.chromium.net.NetworkChangeNotifier;

public class ConnectionRetryTest {
    private static class Request implements ConnectionRetry.AuthTask {
        final int failures;
        int runs;
        int succeeded;
        int failed;

        Request(int failures) {
            this.failures = failures;
        }

        @Override
        public AccessTokenData run() throws AuthException {
            if (++runs <= failures) throw new AuthException();
            return new AccessTokenData();
        }

        @Override
        public void onSuccess(AccessTokenData token) {
            succeeded++;
        }

        @Override
        public void onFailure(GoogleServiceAuthError error) {
            assert error.isTransientError();
            failed++;
        }
    }

    public static void main(String[] args) {
        // Online: report the failure at once, so that sync's own timer tries again.
        NetworkChangeNotifier.online = true;
        Request online = new Request(1);
        ConnectionRetry.runAuthTask(online);
        assert online.failed == 1 && online.runs == 1;
        assert NetworkChangeNotifier.observer == null;

        // Offline: wait for the network, then try again.
        NetworkChangeNotifier.online = false;
        Request offline = new Request(1);
        ConnectionRetry.runAuthTask(offline);
        assert offline.failed == 0 && NetworkChangeNotifier.observer != null;
        NetworkChangeNotifier.online = true;
        NetworkChangeNotifier.observer.onConnectionTypeChanged(0);
        assert offline.succeeded == 1 && offline.runs == 2;
        assert NetworkChangeNotifier.observer == null;
    }
}
