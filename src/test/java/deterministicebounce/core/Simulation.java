package deterministicebounce.core;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.PriorityQueue;
import java.util.Random;
import java.util.TreeMap;

/**
 * A model of one client and the server, in server time, used to check the theory end to end.
 *
 * <p>Client: ticks on a fixed grid with period {@code TICK} on its own clock. Frames start at a
 * variable rate. At each frame start it drains every packet that has arrived, answering pings, then
 * runs each tick whose grid time has passed (at most 10; more are dropped). A tick's move and
 * tick-end leave at its frame's start.
 *
 * <p>Server: ticks every 50 ms with some work. A move that arrives is handled before the next tick
 * starts; that tick's glide check ends the glide, and the entity tracker sends the flag in the tick
 * after, so the glide-off leaves at the end of the second tick starting after the move arrived. That
 * is the order measured on Paper 1.21.4, where vanilla's check runs in the connection tick at the end
 * of a tick, after the entity tracker.
 *
 * <p>Network: a minimum latency each way plus jitter, with order kept on each direction (TCP), so
 * a packet can't overtake an earlier one.
 */
final class Simulation {
    record Scenario(
            String name,
            double fps,
            double frameJitter,
            double hitchPerSecond,
            long downMin,
            long upMin,
            double jitterChance,
            long jitterMean,
            double ppm,
            long workMin,
            long workMax,
            int preferredDelay) {}

    record Result(
            Scenario scenario,
            int landings,
            int held,
            int hits,
            int early,
            int late,
            TreeMap<String, Integer> passReasons,
            TreeMap<Integer, Integer> vanillaDelays,
            TreeMap<Integer, Integer> chosenDelays,
            double meanNoiseMs) {

        double holdRate() {
            return (double) held / landings;
        }

        double hitRate() {
            return held == 0 ? 0 : (double) hits / held;
        }

        /** Share of landings whose glide-off reached the client exactly when promised. */
        double deterministicRate() {
            return (double) hits / landings;
        }

        String summary() {
            return String.format(
                    "%-28s landings %4d  held %5.1f%%  hit %6.2f%% (early %d, late %d)  passes %s  D %s  vanilla D %s  noise %.1f ms",
                    scenario.name(),
                    landings,
                    100 * holdRate(),
                    100 * hitRate(),
                    early,
                    late,
                    passReasons,
                    chosenDelays,
                    vanillaDelays,
                    meanNoiseMs);
        }
    }

    private final Scenario sc;
    private final Settings st;
    private final Random rnd;
    private final long duration;

    private long[] frameStart;
    /** For each frame, the first tick run in it or any later frame. */
    private long[] firstTickFrom;
    /** For each tick that ran, the frame start it ran at. -1 if dropped. */
    private long[] tickRunAt;

    Simulation(Scenario sc, Settings st, long seed, long durationNanos) {
        this.sc = sc;
        this.st = st;
        this.rnd = new Random(seed);
        this.duration = durationNanos;
        this.serverPhase = (long) (rnd.nextDouble() * Ticks.TICK);
        buildClient();
    }

    private void buildClient() {
        long period = (long) (Ticks.TICK * (1 - sc.ppm() * 1e-6));
        long grid0 = 1_000 * Ticks.MS + (long) (rnd.nextDouble() * Ticks.TICK);
        int maxTicks = (int) (duration / period) + 20;
        tickRunAt = new long[maxTicks];
        Arrays.fill(tickRunAt, -1);
        List<Long> frames = new ArrayList<>();
        List<Long> firstTick = new ArrayList<>();
        long t = 0;
        int nextTick = 0;
        double frameMean = 1e9 / sc.fps();
        while (t < duration + 2_000 * Ticks.MS) {
            frames.add(t);
            int first = -1;
            int ran = 0;
            while (nextTick < maxTicks && grid0 + nextTick * period <= t) {
                if (ran < 10) {
                    tickRunAt[nextTick] = t;
                    if (first < 0) first = nextTick;
                    ran++;
                }
                nextTick++;
            }
            firstTick.add((long) first);
            long dt = (long) (frameMean * (1 + sc.frameJitter() * (2 * rnd.nextDouble() - 1)));
            if (rnd.nextDouble() < sc.hitchPerSecond() * frameMean / 1e9) {
                dt += (long) ((30 + rnd.nextDouble() * 170) * Ticks.MS);
            }
            t += Math.max(dt, Ticks.MS / 2);
        }
        frameStart = frames.stream().mapToLong(Long::longValue).toArray();
        firstTickFrom = new long[frameStart.length];
        long carry = Long.MAX_VALUE;
        for (int i = frameStart.length - 1; i >= 0; i--) {
            long f = firstTick.get(i);
            if (f >= 0) carry = f;
            firstTickFrom[i] = carry;
        }
    }

    /** The first tick that sees a packet arriving at the client at {@code arrival}. */
    private long visibleTick(long arrival) {
        int i = Arrays.binarySearch(frameStart, arrival);
        if (i < 0) i = -i - 1;
        if (i >= frameStart.length) return Long.MAX_VALUE;
        return firstTickFrom[i];
    }

    private long jitter() {
        long base = (long) (rnd.nextDouble() * 0.5 * Ticks.MS);
        if (rnd.nextDouble() < sc.jitterChance()) {
            base += (long) (-Math.log(1 - rnd.nextDouble()) * sc.jitterMean());
        }
        return base;
    }

    private long lastDownArrival = Long.MIN_VALUE;

    /** Client arrival of a probe sent at {@code send}, kept in order like TCP. Probes are sent in order. */
    private long down(long send) {
        long a = Math.max(send + sc.downMin() + jitter(), lastDownArrival);
        lastDownArrival = a;
        return a;
    }

    /** Client arrival of a glide-off. Not ordered against probes, which the loop sends out of order with it. */
    private long downUnordered(long send) {
        return send + sc.downMin() + jitter();
    }

    private long lastUpArrival = Long.MIN_VALUE;

    private long up(long send) {
        long a = Math.max(send + sc.upMin() + jitter(), lastUpArrival);
        lastUpArrival = a;
        return a;
    }

    private long serverPhase;
    private final TreeMap<Long, Long> serverTickEnds = new TreeMap<>();

    /** End of the second server tick starting at or after {@code t}. */
    private long serverReady(long t) {
        long n = Math.floorDiv(t - serverPhase + Ticks.TICK - 1, Ticks.TICK) + 1;
        long start = serverPhase + n * Ticks.TICK;
        return serverTickEnds.computeIfAbsent(
                start, s -> s + sc.workMin() + (long) (rnd.nextDouble() * (sc.workMax() - sc.workMin())));
    }

    private record Avail(long at, Runnable action) {}

    Result run() {
        EdgeEstimator est = new EdgeEstimator(st.window(), st.missQuantile());
        ReadinessTracker readiness = new ReadinessTracker(st.readinessSamples());
        DelayPolicy policy = new DelayPolicy(st.delayFallAfter());
        PriorityQueue<Avail> pending = new PriorityQueue<>((a, b) -> Long.compare(a.at(), b.at()));

        // Upstream: every tick that ran sends a move; the server learns its readiness when ready.
        for (int k = 0; k < tickRunAt.length; k++) {
            if (tickRunAt[k] < 0) continue;
            long arrive = up(tickRunAt[k] + Ticks.MS / 5);
            long ready = serverReady(arrive);
            final int label = k;
            pending.add(new Avail(ready, () -> readiness.add(ready, label)));
        }

        // Landings at random ticks, about one every 2 s, after a warm-up.
        List<Integer> landings = new ArrayList<>();
        for (int k = 400; k < tickRunAt.length - 100; k += 20 + rnd.nextInt(60)) {
            if (tickRunAt[k] >= 0) landings.add(k);
        }

        int held = 0, hits = 0, early = 0, late = 0;
        TreeMap<String, Integer> reasons = new TreeMap<>();
        TreeMap<Integer, Integer> vanilla = new TreeMap<>();
        TreeMap<Integer, Integer> chosen = new TreeMap<>();
        double noiseSum = 0;
        int noiseN = 0;

        // Probes and landings are interleaved in time order. Probe results become known when the
        // pong arrives back at the server.
        long nextProbe = 500 * Ticks.MS;
        int li = 0;
        lastUpArrival = Long.MIN_VALUE; // separate up stream for pongs is fine: order within it only
        while (li < landings.size()) {
            int land = landings.get(li);
            long landArrive = tickRunAt[land] + sc.upMin();
            long produced = serverReady(landArrive + jitter());
            if (nextProbe < produced) {
                long s = nextProbe;
                drain(pending, s);
                est.expire(s);
                nextProbe = Planner.nextProbe(st, s, est.count() > 8, est.edge(), rnd.nextDouble(), rnd.nextDouble());
                long seen = visibleTick(down(s));
                if (seen == Long.MAX_VALUE) continue;
                long pongBack = tickRunAt[(int) seen] + sc.upMin() + jitter();
                pending.add(new Avail(pongBack, () -> est.add(s, seen)));
                continue;
            }
            li++;
            drain(pending, produced);
            est.expire(produced);
            int dMin = est.count() > 0 && readiness.count() > 0
                    ? Planner.minDelay(st, readiness.lateness(est.edge(), st.readinessQuantile()))
                    : -1;
            int d = policy.update(dMin, produced);
            if (d >= 0) d = Math.max(d, Math.max(st.floorDelay(), sc.preferredDelay()));

            long vanillaSeen = visibleTick(downUnordered(produced));
            vanilla.merge((int) (vanillaSeen - land), 1, Integer::sum);

            Planner.Decision dec = Planner.plan(
                    st, null, est.count(), est.edge(), est.bracket(), est.noise(), land, land + 2, d, produced);
            if (est.count() > 0) {
                noiseSum += Ticks.ms(est.noise());
                noiseN++;
            }
            if (!dec.hold()) {
                reasons.merge(dec.reason(), 1, Integer::sum);
                continue;
            }
            held++;
            chosen.merge(d, 1, Integer::sum);
            long seen = visibleTick(downUnordered(dec.releaseNanos()));
            if (seen == dec.target()) hits++;
            else if (seen < dec.target()) early++;
            else late++;
        }
        return new Result(sc, landings.size(), held, hits, early, late, reasons, vanilla, chosen,
                noiseN == 0 ? 0 : noiseSum / noiseN);
    }

    private static void drain(PriorityQueue<Avail> q, long now) {
        while (!q.isEmpty() && q.peek().at() <= now) q.poll().action().run();
    }
}
