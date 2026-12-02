package deterministicebounce.core;

/** Tuning shared by the plugin and the simulator. Times in nanoseconds. */
public record Settings(
        double probesPerSecond,
        double targetedFraction,
        long targetedEarly,
        long targetedLate,
        long window,
        int minProbes,
        double missQuantile,
        long maxNoise,
        long maxBracket,
        long margin,
        double noiseMargin,
        long lateSlack,
        long gap,
        long staleTickEnd,
        long irregularCooldown,
        int readinessSamples,
        double readinessQuantile,
        long delayFallAfter,
        int floorDelay,
        int maxDelay,
        long maxHold,
        int landingMaxAge) {

    public static Settings defaults() {
        return new Settings(
                5.0, // probes per second
                0.5, // half of them aimed just before the predicted edge
                6 * Ticks.MS, // aimed probes: up to 6 ms before the edge
                3 * Ticks.MS, // ... to 3 ms after it
                20_000 * Ticks.MS, // edge window
                24, // probes needed before holding
                0.05, // missed-side quantile for noise
                20 * Ticks.MS, // noisier than this and we don't hold (see max-noise-ms in config.yml)
                15 * Ticks.MS, // edge known less precisely than this and we don't hold
                2 * Ticks.MS, // release at least this long after the edge
                0.5, // plus this fraction of the measured noise
                20 * Ticks.MS, // a release must leave this long before the next edge
                400 * Ticks.MS, // tick-end gap that may mean dropped ticks
                1_000 * Ticks.MS, // no tick-end for this long: stream unusable
                10_000 * Ticks.MS, // after an irregular move, don't rely on the stream for this long
                400, // readiness samples (20 s of moves)
                0.98, // readiness quantile
                30_000 * Ticks.MS, // minimum delay falls after holding lower this long
                1, // server-wide floor on the delay, in ticks
                12, // above this delay, don't hold
                1_000 * Ticks.MS, // never hold a packet longer than this
                40); // a landing older than this many ticks didn't cause the glide-off
    }
}
