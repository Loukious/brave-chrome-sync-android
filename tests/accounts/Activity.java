package android.app;

public class Activity {
    public boolean destroyed;
    public static final int RESULT_OK = -1;
    public boolean isDestroyed() { return destroyed; }
    public boolean isFinishing() { return false; }
}
