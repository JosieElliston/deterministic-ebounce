package deterministicebounce.plugin;

import com.github.retrooper.packetevents.event.PacketSendEvent;
import com.github.retrooper.packetevents.protocol.ConnectionState;
import com.github.retrooper.packetevents.protocol.player.ClientVersion;
import com.github.retrooper.packetevents.protocol.entity.data.EntityData;
import com.github.retrooper.packetevents.protocol.entity.data.EntityDataTypes;
import com.github.retrooper.packetevents.protocol.player.User;
import com.github.retrooper.packetevents.wrapper.play.server.WrapperPlayServerEntityMetadata;
import com.github.retrooper.packetevents.wrapper.play.server.WrapperPlayServerPing;
import deterministicebounce.core.DelayPolicy;
import deterministicebounce.core.EdgeEstimator;
import deterministicebounce.core.Planner;
import deterministicebounce.core.ReadinessTracker;
import deterministicebounce.core.Settings;
import deterministicebounce.core.TickStream;
import io.netty.channel.Channel;
import java.util.Iterator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Random;
import java.util.UUID;
import java.util.concurrent.ConcurrentLinkedQueue;
import java.util.concurrent.TimeUnit;

/**
 * One player's connection.
 *
 * <p>Threads: everything not marked otherwise runs on the connection's netty event loop, which is
 * where PacketEvents calls listeners for this player and where probes and releases are scheduled.
 * Fields named {@code pub*} are published from there for the main thread and commands. The
 * readiness tracker and delay policy belong to the main thread.
 */
final class Session {
    /** Ping ids this plugin uses. Grim uses negative shorts; vanilla never sends play-phase pings. */
    static final int PING_TAG = 0x5EB00000;
    static final int PING_MASK = 0x000FFFFF;
    private static final int GLIDE = 0x80;
    private static final long PROBE_EXPIRY = 10_000_000_000L;

    static boolean isOurs(int pingId) {
        return (pingId & ~PING_MASK) == PING_TAG;
    }

    private record Probe(long sendNanos, int epoch, boolean timed, Outcome outcome) {}

    private record Pending(int gen, Outcome outcome) {}

    private final DeterministicEbounce plugin;
    final User user;
    final UUID uuid;
    final String name;
    private final Channel channel;
    private final Random rnd = new Random();

    // Event loop state.
    private final TickStream stream;
    private final EdgeEstimator edge;
    private int entityId;
    private int epoch;
    private int pingSeq;
    private final Map<Integer, Probe> probes = new LinkedHashMap<>();
    private boolean serverGlide;
    private boolean clientGlide;
    private boolean startRequested;
    private long glideStartLabel = -1;
    private int flightDelay = -1;
    private byte lastFlags;
    private Pending pending;
    private int pendingGen;

    // Crossing threads.
    final ConcurrentLinkedQueue<long[]> arrivals = new ConcurrentLinkedQueue<>();
    private final ConcurrentLinkedQueue<double[]> landings = new ConcurrentLinkedQueue<>();
    volatile boolean readinessResetRequested;
    volatile long pubEdge;
    volatile long pubNoise = Long.MAX_VALUE;
    volatile int pubProbes;
    volatile String pubProblem = "no-tick-end";
    volatile long pubLabel;
    volatile long pubIrregular;
    volatile int pubMinDelay = -1;
    /** Readiness quantile minus the edge, as last measured; Long.MIN_VALUE if none. */
    volatile long pubLateness = Long.MIN_VALUE;
    volatile int preferredDelay;
    volatile boolean closed;
    final Stats stats = new Stats();

    // Main thread state.
    final ReadinessTracker readiness;
    final DelayPolicy policy;
    /** The server handled a landing move since the last tick end. */
    boolean landedThisTick;
    private long previousTickStart = Long.MIN_VALUE;

    Session(DeterministicEbounce plugin, User user, Channel channel, int entityId) {
        this.plugin = plugin;
        this.user = user;
        this.uuid = user.getUUID();
        this.name = user.getName();
        this.channel = channel;
        this.entityId = entityId;
        Settings s = settings();
        this.stream = new TickStream(s.gap(), s.irregularCooldown());
        this.edge = new EdgeEstimator(s.window(), s.missQuantile());
        this.readiness = new ReadinessTracker(s.readinessSamples());
        this.policy = new DelayPolicy(s.delayFallAfter());
        Integer pref = plugin.preferredDelay(uuid);
        this.preferredDelay = pref == null ? 0 : pref;
    }

    private Settings settings() {
        return plugin.config().settings();
    }

    private Mode mode() {
        return plugin.config().mode();
    }

    // ---- probes ----

    void startProbing() {
        scheduleProbe();
    }

    private void scheduleProbe() {
        if (closed) return;
        long now = System.nanoTime();
        long at = Planner.nextProbe(settings(), now, edge.count() >= 8, edge.edge(), rnd.nextDouble(), rnd.nextDouble());
        channel.eventLoop().schedule(this::probe, Math.max(0, at - now), TimeUnit.NANOSECONDS);
    }

    private void probe() {
        if (closed || !channel.isActive()) return;
        try {
            if (mode() != Mode.OFF && user.getEncoderState() == ConnectionState.PLAY) sendPing(null, true, true);
        } finally {
            scheduleProbe();
        }
    }

    /**
     * Sends a ping. Timed pings are flushed at once and their send time feeds the edge estimate.
     * Untimed ones ride along with the server's next flush and only say which tick saw the packets
     * written just before them.
     */
    /** A ping; {@code timed} ones also measure the edge. Written without a flush if {@code !flush}. */
    private void sendPing(Outcome outcome, boolean timed, boolean flush) {
        int id = PING_TAG | (pingSeq++ & PING_MASK);
        long now = System.nanoTime();
        for (Iterator<Probe> it = probes.values().iterator(); it.hasNext(); ) {
            Probe p = it.next();
            if (now - p.sendNanos() < PROBE_EXPIRY) break;
            it.remove();
        }
        probes.put(id, new Probe(now, epoch, timed, outcome));
        WrapperPlayServerPing ping = new WrapperPlayServerPing(id);
        if (flush) user.sendPacketSilently(ping);
        else user.writePacketSilently(ping);
    }

    void onPong(int id) {
        Probe p = probes.remove(id);
        if (p == null) return;
        long label = stream.label();
        if (p.timed() && p.epoch() == epoch) {
            edge.add(p.sendNanos(), label);
            publish();
        }
        if (p.outcome() != null) {
            p.outcome().seen = label;
            finish(p.outcome());
        }
    }

    // ---- client stream ----

    void onTickEnd(long now) {
        if (stream.onTickEnd(now)) resetEstimates();
        if ((stream.label() & 7) == 0) publish();
    }

    void onTeleportConfirm() {
        stream.onTeleportConfirm();
    }

    /** {@code position} is null for a move without one. */
    void onMove(boolean onGround, double[] position, long now) {
        TickStream.Move kind = stream.onMove(onGround, now);
        if (kind == TickStream.Move.TELEPORT || mode() == Mode.OFF) return;
        arrivals.add(new long[] {now, stream.label()});
        if (kind == TickStream.Move.LANDING && position != null && plugin.config().endGlideOnLanding()) {
            while (landings.size() > 16) landings.poll();
            landings.add(position);
        }
    }

    /**
     * Main thread, as the server handles a move: whether it is a landing seen on the event loop.
     * Matched by position, since the main thread can't see the packet's onGround or label.
     */
    boolean isLanding(double x, double y, double z) {
        for (double[] p : landings) {
            if (Math.abs(p[0] - x) < 1e-7 && Math.abs(p[1] - y) < 1e-7 && Math.abs(p[2] - z) < 1e-7) {
                // Landings before this one were handled already, or never will be.
                while (landings.peek() != p) landings.poll();
                landings.poll();
                return true;
            }
        }
        return false;
    }

    void onStartGlideRequest() {
        startRequested = true;
        clientGlide = true;
        glideStartLabel = stream.label();
        flightDelay = effectiveDelay();
    }

    /**
     * The client may have dropped ticks, which shifts labels against its tick grid. Everything
     * measured against labels starts over.
     */
    private void resetEstimates() {
        edge.reset();
        epoch++;
        arrivals.clear();
        readinessResetRequested = true;
        publish();
    }

    private void publish() {
        long now = System.nanoTime();
        edge.expire(now);
        pubProbes = edge.count();
        pubEdge = edge.edge();
        pubNoise = edge.noise();
        pubProblem = problem(now);
        pubLabel = stream.label();
        pubIrregular = stream.irregularCount();
    }

    /** Null when nothing stops a hold, else why. */
    private String problem(long now) {
        String server = plugin.serverProblem;
        if (server != null) return server;
        // Before 1.21.2 the client sends no tick-end; a translating proxy (ViaBackwards) makes them
        // up next to the moves, a packet off the real tick boundary, so labels and edges are off
        // by up to a tick (2026-12-02 matrix: 64 of 79 holds late for a 1.21.1 client).
        ClientVersion v = user.getClientVersion();
        if (v != null && v.isOlderThan(ClientVersion.V_1_21_2)) return "old-client";
        return stream.problem(now, settings().staleTickEnd());
    }

    int effectiveDelay() {
        int min = pubMinDelay;
        if (min < 0) return -1;
        return Math.max(min, Math.max(preferredDelay, settings().floorDelay()));
    }

    // ---- server stream ----

    void onJoinOrRespawn(int newEntityId) {
        if (newEntityId >= 0) entityId = newEntityId;
        if (pending != null) drop("respawn");
        serverGlide = false;
        clientGlide = false;
        startRequested = false;
        glideStartLabel = -1;
        lastFlags = 0;
    }

    int entityId() {
        return entityId;
    }

    void onTeleportSent(PacketSendEvent e) {
        if (pending == null) return;
        int gen = pending.gen();
        e.getTasksAfterSend().add(() -> release(gen, "teleport"));
    }

    /** The server is sending this player their own entity data. */
    void onSelfMetadata(PacketSendEvent e) {
        WrapperPlayServerEntityMetadata w = new WrapperPlayServerEntityMetadata(e);
        @SuppressWarnings("unchecked")
        EntityData<Byte> flagsData = null;
        for (EntityData<?> d : w.getEntityMetadata()) {
            if (d.getIndex() == 0 && d.getValue() instanceof Byte) {
                @SuppressWarnings("unchecked")
                EntityData<Byte> b = (EntityData<Byte>) d;
                flagsData = b;
            }
        }
        if (flagsData == null) return;
        byte flags = flagsData.getValue();
        lastFlags = flags;
        long now = System.nanoTime();

        if ((flags & GLIDE) != 0) {
            if (!serverGlide && !startRequested) {
                glideStartLabel = stream.label();
                flightDelay = effectiveDelay();
            }
            startRequested = false;
            serverGlide = true;
            if (pending != null) drop("glide-restarted");
            clientGlide = true;
            return;
        }
        serverGlide = false;
        if (!clientGlide) return;
        if (pending != null) {
            // Still hiding an earlier glide-off: keep the bit set, pass the rest of the flags.
            flagsData.setValue((byte) (flags | GLIDE));
            e.markForReEncode(true);
            return;
        }
        Mode mode = mode();
        if (mode == Mode.OFF) {
            clientGlide = false;
            return;
        }

        Settings s = settings();
        long landing = stream.lastLandingLabel();
        boolean fromLanding = landing >= 0 && landing >= glideStartLabel;
        int delay = flightDelay >= 0 ? flightDelay : effectiveDelay();
        edge.expire(now);
        Planner.Decision d = Planner.plan(
                s,
                problem(now),
                edge.count(),
                edge.edge(),
                edge.bracket(),
                edge.noise(),
                fromLanding ? landing : -1,
                stream.label(),
                delay,
                now);
        Outcome o = new Outcome(now, mode, d, fromLanding ? landing : -1, delay, edge.noise(), edge.count());
        o.bracket = edge.bracket();
        o.lateness = pubLateness;
        if (fromLanding && edge.count() > 0) o.readyAfterEdge = now - (edge.edge() + deterministicebounce.core.Ticks.TICK * landing);

        if (d.hold() && mode == Mode.HOLD) {
            flagsData.setValue((byte) (flags | GLIDE));
            e.markForReEncode(true);
            int gen = ++pendingGen;
            pending = new Pending(gen, o);
            long wait = Math.max(0, d.releaseNanos() - System.nanoTime());
            channel.eventLoop().schedule(() -> release(gen, "planned"), wait, TimeUnit.NANOSECONDS);
        } else {
            clientGlide = false;
            // Find out which tick saw it: a ping written just ahead of it goes out in the same
            // flush, so the same frame drains both. (Not after it: tasks after send run once the
            // packet is flushed, so a ping written then waits for the next flush, a tick later.)
            sendPing(o, false, false);
        }
    }

    private void release(int gen, String why) {
        if (pending == null || pending.gen() != gen || closed) return;
        Outcome o = pending.outcome();
        pending = null;
        clientGlide = false; // before sending, so our own listener lets it through
        o.releaseWhy = why;
        o.releasedNanos = System.nanoTime();
        byte flags = (byte) (lastFlags & ~GLIDE);
        // The ping goes just ahead of the glide-off, in the same flush, so the client drains it in
        // the same frame or, at worst, the one before. A ping after it could land a frame later and
        // log an early glide-off as a hit.
        sendPing(o, true, false);
        // Not silent: other plugins tracking the glide state (an anticheat's prediction) must see it.
        user.sendPacket(new WrapperPlayServerEntityMetadata(
                entityId, List.of(new EntityData<>(0, EntityDataTypes.BYTE, flags))));
    }

    private void drop(String why) {
        Outcome o = pending.outcome();
        pending = null;
        o.dropped = why;
        finish(o);
    }

    private void finish(Outcome o) {
        stats.record(o);
        plugin.stats().record(o);
        plugin.log(o, name, user.getClientVersion() == null ? "?" : user.getClientVersion().getReleaseName());
    }

    // ---- main thread ----

    /** Called at the end of each server tick, on the main thread. */
    void mainTick(long tickStart, long tickEnd, long tickNumber) {
        Settings s = settings();
        if (readinessResetRequested) {
            readinessResetRequested = false;
            readiness.reset();
            policy.reset();
            pubMinDelay = -1;
        }
        // A move that arrived before the previous tick started was handled before that tick. The
        // glide check ran in that tick (vanilla's, or ours at its end), and the entity tracker sends
        // the flag in this one, so a glide-off for it goes out in this tick's flush.
        long[] a;
        while (previousTickStart != Long.MIN_VALUE && (a = arrivals.peek()) != null && a[0] < previousTickStart) {
            arrivals.poll();
            readiness.add(tickEnd, a[1]);
        }
        previousTickStart = tickStart;
        if (tickNumber % 20 == 0 && pubProbes >= s.minProbes() && readiness.count() >= 40) {
            long lateness = readiness.lateness(pubEdge, s.readinessQuantile());
            pubLateness = lateness;
            int min = Planner.minDelay(s, lateness);
            pubMinDelay = policy.update(min, tickEnd);
        }
    }

    void close() {
        closed = true;
        arrivals.clear();
    }
}
