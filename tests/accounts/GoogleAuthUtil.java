package com.google.android.gms.auth;

import android.accounts.Account;
import android.content.Context;
import android.content.Intent;
import java.io.IOException;
import java.util.HashMap;
import java.util.Map;

public final class GoogleAuthUtil {
    public static final Map<String, String> ids = new HashMap<>();
    public static final Intent consent = new Intent();
    public static String invalidated;
    public static Runnable duringRequest;

    public static String getAccountId(Context context, String name) { return ids.get(name); }
    public static void clearToken(Context context, String token) { invalidated = token; }
    public static String getToken(Context context, Account account, String scope)
            throws GoogleAuthException, IOException {
        if (duringRequest != null) duringRequest.run();
        return switch (scope) {
            case "oauth2:offline" -> throw new IOException(account.name);
            case "oauth2:consent" -> throw new UserRecoverableAuthException(account.name, consent);
            case "oauth2:read" -> "fixture";
            default -> throw new AssertionError("Unexpected scope: " + scope);
        };
    }
}
