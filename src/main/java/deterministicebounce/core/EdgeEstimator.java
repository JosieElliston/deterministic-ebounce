package deterministicebounce.core;

import java.util.ArrayDeque;
import java.util.Arrays;

/**
 * Estimates, in server time, the latest moment a packet can be sent and still be seen by a given
 * client tick.
 *
 * <p>Each observation is a probe: a ping sent at server time {@code s}, whose pong arrived after
 * {@code L} client tick-ends. The client answers pings while draining its packet queue at the start
 * of a frame, before that frame's ticks, so the ping was seen by tick {@code L} and not by tick
 * {@code L-1}.
 *
 * <p>Write {@code e + TICK*L} for the latest send time that tick {@code L} can see, with the fastest
 * possible delivery. Delivery can be slower than fastest but never faster, so every observation
 * gives {@code s - TICK*L <= e}. The {@link #edge() edge} is the maximum of those over the window,
 * and it approaches {@code e} from below. A packet sent after {@code edge() + TICK*L} can't be seen
 * by tick {@code L} unless delivery got faster than anything in the window.
 *
 * <p>The other side: the probe missed tick {@code L-1}, so {@code s - TICK*(L-1)} is a send time
 * that missed. With no noise every such value exceeds every edge value. Slow delivery and late
 * client frames make the two overlap; {@link #noise()} is the size of that overlap, measured at a
 * low quantile of the missed side so that a rare spike doesn't condemn a connection.
 */
public final class EdgeEstimator {
    private final long windowNanos;
    private final double missQuantile;
    private final ArrayDeque<long[]> observations = new ArrayDeque<>();

    private boolean dirty = true;
    private long edge;
    private long noise;

    public EdgeEstimator(long windowNanos, double missQuantile) {
        this.windowNanos = windowNanos;
        this.missQuantile = missQuantile;
    }

    /** Records a probe sent at {@code sendNanos} whose pong came after {@code label} tick-ends. */
    public void add(long sendNanos, long label) {
        observations.addLast(new long[] {sendNanos, label});
        dirty = true;
        expire(sendNanos);
    }

    /** Drops observations sent before {@code nowNanos - window}. */
    public void expire(long nowNanos) {
        while (!observations.isEmpty() && observations.peekFirst()[0] < nowNanos - windowNanos) {
            observations.removeFirst();
            dirty = true;
        }
    }

    public void reset() {
        observations.clear();
        dirty = true;
    }

    public int count() {
        return observations.size();
    }

    /** Latest send time seen by tick 0; add {@code TICK*L} for tick {@code L}. Meaningless when empty. */
    public long edge() {
        recompute();
        return edge;
    }

    /** Overlap between send times that made a tick and send times that missed it; 0 when clean. */
    public long noise() {
        recompute();
        return noise;
    }

    /** Latest send time, from the observations, that tick {@code label} can see. */
    public long latestVisibleSend(long label) {
        return edge() + Ticks.TICK * label;
    }

    private void recompute() {
        if (!dirty) return;
        dirty = false;
        int n = observations.size();
        if (n == 0) {
            edge = 0;
            noise = Long.MAX_VALUE;
            return;
        }
        long max = Long.MIN_VALUE;
        long[] missed = new long[n];
        int i = 0;
        for (long[] o : observations) {
            long made = o[0] - Ticks.TICK * o[1];
            max = Math.max(max, made);
            missed[i++] = made + Ticks.TICK;
        }
        Arrays.sort(missed);
        long missedLow = missed[(int) Math.floor(missQuantile * (n - 1))];
        edge = max;
        noise = Math.max(0, max - missedLow);
    }
}
