package deterministicebounce.core;

/**
 * Smooths the minimum delay over time: it rises at once, so releases aren't late, and falls only
 * after the lower value has held for a while, so a player's bounce timing doesn't flicker.
 */
public final class DelayPolicy {
    private final long fallAfterNanos;
    private int current = -1;
    private long lowerSince = -1;

    public DelayPolicy(long fallAfterNanos) {
        this.fallAfterNanos = fallAfterNanos;
    }

    public int update(int measured, long nowNanos) {
        if (measured < 0) return current;
        if (current < 0 || measured > current) {
            current = measured;
            lowerSince = -1;
        } else if (measured < current) {
            if (lowerSince < 0) {
                lowerSince = nowNanos;
            } else if (nowNanos - lowerSince >= fallAfterNanos) {
                current = measured;
                lowerSince = -1;
            }
        } else {
            lowerSince = -1;
        }
        return current;
    }

    public int current() {
        return current;
    }

    public void reset() {
        current = -1;
        lowerSince = -1;
    }
}
