package com.google.android.gms.auth;

import android.content.Intent;

public class UserRecoverableAuthException extends GoogleAuthException {
    private final Intent intent;
    public UserRecoverableAuthException(String message, Intent intent) {
        super(message);
        this.intent = intent;
    }
    public Intent getIntent() { return intent; }
}
