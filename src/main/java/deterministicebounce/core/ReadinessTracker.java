package deterministicebounce.core;

import java.util.Arrays;

/**
 * Measures how late, relative to the client's tick grid, the server is ready to send a reaction to a
 * client tick, and from that the smallest delay it can promise.
 *
 * <p>For each move the client sends from tick {@code L}, the server would send a glide-off at the end
 * of the first server tick that starts after the move arrives. Call that time {@code te}. The sample
 * kept is {@code te - TICK*L}, which doesn't depend on the edge estimate, so samples survive the
 * estimate moving. Lateness against tick {@code L} is that minus the {@link EdgeEstimator#edge()}.
 */
public final class ReadinessTracker {
    private final long[] ring;
    private int size;
    private int next;

    public ReadinessTracker(int capacity) {
        ring = new long[capacity];
    }

    public void add(long tickEndNanos, long label) {
        ring[next] = tickEndNanos - Ticks.TICK * label;
        next = (next + 1) % ring.length;
        size = Math.min(size + 1, ring.length);
    }

    public void reset() {
        size = 0;
        next = 0;
    }

    public int count() {
        return size;
    }

    /**
     * The {@code quantile} of how long after {@code edge + TICK*L} the server is ready to send a
     * reaction to tick {@code L}.
     */
    public long lateness(long edge, double quantile) {
        long[] sorted = Arrays.copyOf(ring, size);
        Arrays.sort(sorted);
        int i = (int) Math.ceil(quantile * (size - 1));
        return sorted[i] - edge;
    }
}
