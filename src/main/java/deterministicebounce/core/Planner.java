package deterministicebounce.core;

/**
 * Decides what to do with a glide-off: hold it until a release time, or pass it through now.
 *
 * <p>Every failure passes the packet through, which is what the server did without this plugin.
 */
public final class Planner {
    private Planner() {}

    public record Decision(boolean hold, String reason, long target, long releaseNanos) {
        static Decision pass(String reason, long target, long releaseNanos) {
            return new Decision(false, reason, target, releaseNanos);
        }

        static Decision pass(String reason) {
            return pass(reason, -1, 0);
        }
    }

    /**
     * @param streamProblem from {@link TickStream#problem}, null if fine
     * @param probes observations in the edge window
     * @param edge {@link EdgeEstimator#edge()}
     * @param bracket {@link EdgeEstimator#bracket()}
     * @param noise {@link EdgeEstimator#noise()}
     * @param landingLabel label of the landing that caused this glide-off, or -1 if it wasn't a landing
     * @param currentLabel the stream's current label
     * @param delay ticks from landing to the first tick that sees the glide-off, or -1 if unknown
     * @param nowNanos when the server produced the glide-off
     *
     * <p>A hold releases at the earliest moment the target tick's predecessor surely can't see the
     * packet: the top of the bracket, plus a margin. That leaves the most room for slow delivery. If the server is ready only after that, it
     * releases at once, as long as {@code lateSlack} remains before the target's own edge.
     */
    public static Decision plan(
            Settings s,
            String streamProblem,
            int probes,
            long edge,
            long bracket,
            long noise,
            long landingLabel,
            long currentLabel,
            int delay,
            long nowNanos) {
        if (landingLabel < 0 || currentLabel - landingLabel > s.landingMaxAge()) return Decision.pass("not-landing");
        if (streamProblem != null) return Decision.pass(streamProblem);
        if (probes < s.minProbes()) return Decision.pass("warming-up");
        if (noise > s.maxNoise()) return Decision.pass("noisy");
        if (bracket > s.maxBracket()) return Decision.pass("uncertain");
        if (delay < 0) return Decision.pass("no-delay");
        if (delay > s.maxDelay()) return Decision.pass("too-slow");
        long target = landingLabel + delay;
        long earliest = edge + bracket + Ticks.TICK * (target - 1) + margin(s, noise);
        long latest = edge + Ticks.TICK * target - s.lateSlack();
        long release = Math.max(earliest, nowNanos);
        if (release > latest) return Decision.pass("late", target, release);
        if (release - nowNanos > s.maxHold()) return Decision.pass("hold-too-long", target, release);
        return new Decision(true, "hold", target, release);
    }

    /**
     * How long after the top of the bracket to release: a little, plus some of the noise, since a
     * missed value can be a slow delivery rather than a true miss.
     */
    public static long margin(Settings s, long noise) {
        return s.margin() + (long) (s.noiseMargin() * noise);
    }

    /**
     * The smallest delay for which a reaction is usually ready in time: ready no later than
     * {@code lateSlack} before the target tick's edge. {@code lateness} is
     * {@link ReadinessTracker#lateness} at the readiness quantile.
     */
    public static int minDelay(Settings s, long lateness) {
        return (int) Math.max(1, Math.ceilDiv(lateness + s.lateSlack(), Ticks.TICK));
    }

    /**
     * When to send the next probe. Aimed probes land just around the predicted edge, which is where
     * the edge estimate sharpens; the rest are spread at random so the noise estimate sees every
     * phase.
     */
    public static long nextProbe(Settings s, long nowNanos, boolean haveEdge, long edge, double r1, double r2) {
        long meanGap = (long) (1e9 / s.probesPerSecond());
        if (haveEdge && r1 < s.targetedFraction()) {
            long base = nowNanos + meanGap / 2;
            long sinceEdge = Math.floorMod(base - edge, Ticks.TICK);
            long nextEdge = base - sinceEdge + Ticks.TICK;
            long offset = (long) (-s.targetedEarly() + r2 * (s.targetedEarly() + s.targetedLate()));
            return nextEdge + offset;
        }
        return nowNanos + (long) ((0.5 + r2) * meanGap);
    }
}
