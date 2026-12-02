package deterministicebounce.core;

/** Time units. All times are {@link System#nanoTime()} values on the server. */
public final class Ticks {
    /** One client tick, 50 ms. The client's tick grid runs at exactly this period on its own clock. */
    public static final long TICK = 50_000_000L;
    public static final long MS = 1_000_000L;

    private Ticks() {}

    public static double ms(long nanos) {
        return nanos / 1e6;
    }
}
