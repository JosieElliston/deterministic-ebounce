package deterministicebounce.core;

/**
 * Labels a client's packets with the client tick they came from.
 *
 * <p>Since 1.21.2 the client sends {@code client_tick_end} at the end of every tick, and TCP keeps
 * order, so the number of tick-ends received before a packet is its tick's label. A move sent
 * during tick {@code L} has label {@code L}. A pong with label {@code L} answered a ping that
 * tick {@code L} could see.
 *
 * <p>The stream is checked, not trusted. A vanilla client sends at most one move per tick, plus one
 * from outside any tick right after confirming a teleport. More than that is marked irregular, and
 * the plugin stops relying on the stream for a while. Some client mods do this; Grim's wiki lists
 * Shoulder Surfing Reloaded as tripping the same check.
 */
public final class TickStream {
    public enum Move {
        /** A move from a client tick. */
        TICK,
        /** A tick move whose onGround went from false to true. */
        LANDING,
        /** The move a client sends from its packet handler right after confirming a teleport. */
        TELEPORT,
    }

    private final long gapNanos;
    private final long irregularCooldownNanos;

    private long label;
    private int movesSinceTickEnd;
    private boolean afterTeleportConfirm;
    private boolean onGround = true;
    private long lastTickEndNanos = Long.MIN_VALUE;
    private long lastIrregularNanos = Long.MIN_VALUE;
    private long irregularCount;
    private long lastLandingLabel = -1;

    public TickStream(long gapNanos, long irregularCooldownNanos) {
        this.gapNanos = gapNanos;
        this.irregularCooldownNanos = irregularCooldownNanos;
    }

    /** The current label: tick-ends received so far. */
    public long label() {
        return label;
    }

    /**
     * A tick-end arrived. Returns true if it came long enough after the previous one that the client
     * may have dropped ticks: a vanilla client that falls more than 10 ticks behind skips the rest,
     * which shifts its labels against its tick grid.
     */
    public boolean onTickEnd(long nowNanos) {
        boolean gap = lastTickEndNanos != Long.MIN_VALUE && nowNanos - lastTickEndNanos > gapNanos;
        label++;
        movesSinceTickEnd = 0;
        lastTickEndNanos = nowNanos;
        return gap;
    }

    public void onTeleportConfirm() {
        afterTeleportConfirm = true;
    }

    public Move onMove(boolean moveOnGround, long nowNanos) {
        if (afterTeleportConfirm) {
            afterTeleportConfirm = false;
            return Move.TELEPORT;
        }
        movesSinceTickEnd++;
        if (movesSinceTickEnd > 1) {
            lastIrregularNanos = nowNanos;
            irregularCount++;
        }
        boolean landed = moveOnGround && !onGround;
        onGround = moveOnGround;
        if (landed) {
            lastLandingLabel = label;
            return Move.LANDING;
        }
        return Move.TICK;
    }

    /** Label of the latest landing, or -1. */
    public long lastLandingLabel() {
        return lastLandingLabel;
    }

    public boolean seenTickEnd() {
        return lastTickEndNanos != Long.MIN_VALUE;
    }

    /** Null when the stream can be relied on, else why not. */
    public String problem(long nowNanos, long staleNanos) {
        if (lastTickEndNanos == Long.MIN_VALUE) return "no-tick-end";
        if (nowNanos - lastTickEndNanos > staleNanos) return "tick-end-stale";
        if (lastIrregularNanos != Long.MIN_VALUE && nowNanos - lastIrregularNanos < irregularCooldownNanos) {
            return "irregular-stream";
        }
        return null;
    }

    public long irregularCount() {
        return irregularCount;
    }
}
