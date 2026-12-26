package android.os;

import java.util.ArrayDeque;

public final class Handler {
    private static final ArrayDeque<Runnable> queue = new ArrayDeque<>();
    private static final ArrayDeque<Runnable> delayed = new ArrayDeque<>();
    public Handler(Looper looper) {}
    public boolean post(Runnable job) { return queue.add(job); }
    public boolean postDelayed(Runnable job, long millis) {
        assert millis > 0;
        return delayed.add(job);
    }
    public static void drain() {
        while (!queue.isEmpty()) queue.remove().run();
    }
    /** Runs everything that was waiting for a delay. */
    public static void advance() {
        drain();
        while (!delayed.isEmpty()) delayed.remove().run();
        drain();
    }
}
