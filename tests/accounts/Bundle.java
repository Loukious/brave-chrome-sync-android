package android.os;

import java.util.HashMap;

public final class Bundle {
    private final HashMap<String, Object> values = new HashMap<>();
    public boolean containsKey(String key) { return values.containsKey(key); }
    public void putString(String key, String value) { values.put(key, value); }
    public String getString(String key) { return (String) values.get(key); }
    public void putBoolean(String key, boolean value) { values.put(key, value); }
    public void putLong(String key, long value) { values.put(key, value); }
    public long getLong(String key) { return (long) values.get(key); }
    public boolean getBoolean(String key, boolean fallback) {
        return (boolean) values.getOrDefault(key, fallback);
    }
}
