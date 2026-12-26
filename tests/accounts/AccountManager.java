package android.accounts;

import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.os.Bundle;
import android.os.Handler;
import java.util.List;
import java.util.concurrent.TimeUnit;

public final class AccountManager {
    public static Account[] visible = {};
    public static Bundle response;
    public static OnAccountsUpdateListener observer;
    public static AccountManager get(Context context) { return new AccountManager(); }
    public Account[] getAccountsByType(String type) {
        assert type.equals("com.google");
        return visible;
    }
    public void addOnAccountsUpdatedListener(OnAccountsUpdateListener listener, Handler h,
            boolean immediate, String[] types) {
        assert !immediate && List.of(types).equals(List.of("com.google"));
        observer = listener;
    }
    public static Intent newChooseAccountIntent(Account selected, List<Account> allowed,
            String[] types, String description, String scope, String[] features, Bundle options) {
        assert List.of(types).equals(List.of("com.google"));
        assert "first@example.test".equals(options.getString("authAccount"));
        return new Intent();
    }
    public AccountManagerFuture<Bundle> updateCredentials(Account a, String scope, Bundle options,
            Activity activity, AccountManagerCallback<Bundle> callback, Handler handler) {
        return confirmCredentials(a, options, activity, callback, handler);
    }
    public AccountManagerFuture<Bundle> confirmCredentials(Account a, Bundle options,
            Activity activity, AccountManagerCallback<Bundle> callback, Handler handler) {
        var future = new AccountManagerFuture<Bundle>() {
            public boolean cancel(boolean interrupt) { return false; }
            public boolean isCancelled() { return false; }
            public boolean isDone() { return true; }
            public Bundle getResult() { return response; }
            public Bundle getResult(long timeout, TimeUnit unit) { return response; }
        };
        handler.post(() -> callback.run(future));
        return future;
    }
}
