package deterministicebounce.plugin;

import deterministicebounce.core.Planner;
import deterministicebounce.core.Ticks;

/** One glide-off: what was planned, what was done, and which client tick first saw it. */
final class Outcome {
    final long producedNanos;
    final long producedMillis = System.currentTimeMillis();
    final Mode mode;
    final Planner.Decision decision;
    /** Label of the landing that caused it, or -1. */
    final long landing;
    final int delay;
    final long noise;
    final int probes;

    /** "planned", "teleport", or null if the server's own packet went through. */
    String releaseWhy;
    long releasedNanos;
    /** First client tick that saw it, -1 until the bracketing pong is back. */
    long seen = -1;
    /** Diagnostics: the edge bracket, the delay policy's lateness quantile, and this glide-off's own
     * lateness (produced minus the landing tick's edge), all in nanoseconds; Long.MIN_VALUE if unknown. */
    long bracket = Long.MIN_VALUE;
    long lateness = Long.MIN_VALUE;
    long readyAfterEdge = Long.MIN_VALUE;
    /** Set if a hold was abandoned. */
    String dropped;

    Outcome(long producedNanos, Mode mode, Planner.Decision decision, long landing, int delay, long noise, int probes) {
        this.producedNanos = producedNanos;
        this.mode = mode;
        this.decision = decision;
        this.landing = landing;
        this.delay = delay;
        this.noise = noise;
        this.probes = probes;
    }

    boolean held() {
        return releaseWhy != null;
    }

    /** "hit", "early", "late" for holds; "passed" otherwise; "dropped" if abandoned. */
    String result() {
        if (dropped != null) return "dropped";
        if (!held()) return "passed";
        if (seen == decision.target()) return "hit";
        return seen < decision.target() ? "early" : "late";
    }

    String json(String player, String clientVersion) {
        StringBuilder b = new StringBuilder(256);
        b.append('{');
        field(b, "t", producedMillis);
        str(b, "player", player);
        str(b, "client", clientVersion);
        str(b, "mode", mode.id());
        str(b, "decision", decision.hold() ? "hold" : "pass");
        str(b, "reason", decision.reason());
        str(b, "result", result());
        field(b, "landing", landing);
        field(b, "delay", delay);
        field(b, "target", decision.target());
        field(b, "seen", seen);
        if (landing >= 0 && seen >= 0) field(b, "seen_after_landing", seen - landing);
        if (held()) {
            str(b, "release", releaseWhy);
            num(b, "held_ms", Ticks.ms(releasedNanos - producedNanos));
        }
        if (decision.releaseNanos() != 0) num(b, "planned_wait_ms", Ticks.ms(decision.releaseNanos() - producedNanos));
        if (dropped != null) str(b, "dropped", dropped);
        num(b, "noise_ms", noise == Long.MAX_VALUE ? -1 : Ticks.ms(noise));
        field(b, "probes", probes);
        if (bracket != Long.MIN_VALUE && bracket != Long.MAX_VALUE) num(b, "bracket_ms", Ticks.ms(bracket));
        if (lateness != Long.MIN_VALUE) num(b, "lateness98_ms", Ticks.ms(lateness));
        if (readyAfterEdge != Long.MIN_VALUE) num(b, "ready_after_edge_ms", Ticks.ms(readyAfterEdge));
        b.setLength(b.length() - 1);
        return b.append('}').toString();
    }

    private static void field(StringBuilder b, String k, long v) {
        b.append('"').append(k).append("\":").append(v).append(',');
    }

    private static void num(StringBuilder b, String k, double v) {
        b.append('"').append(k).append("\":").append(String.format(java.util.Locale.ROOT, "%.2f", v)).append(',');
    }

    private static void str(StringBuilder b, String k, String v) {
        b.append('"').append(k).append("\":\"");
        for (char c : String.valueOf(v).toCharArray()) {
            if (c == '"' || c == '\\') b.append('\\');
            if (c >= ' ') b.append(c);
        }
        b.append("\",");
    }
}
