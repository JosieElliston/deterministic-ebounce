package deterministicebounce.core;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

import org.junit.jupiter.api.Test;

class CoreTest {
    private static final long MS = Ticks.MS;

    @Test
    void edgeWithoutNoiseIsExact() {
        EdgeEstimator e = new EdgeEstimator(60_000 * MS, 0.05);
        long edge = 1_000 * MS + 17 * MS; // tick L sees sends up to edge + 50L
        for (int i = 0; i < 2000; i++) {
            long s = 2_000 * MS + i * 13 * MS / 10;
            long label = Math.floorDiv(s - edge + Ticks.TICK - 1, Ticks.TICK);
            e.add(s, label);
        }
        assertTrue(edge - e.edge() < MS, "edge off by " + Ticks.ms(edge - e.edge()) + " ms");
        assertTrue(e.edge() <= edge);
        assertTrue(e.noise() < MS);
    }

    @Test
    void streamFlagsTwoMovesInOneTick() {
        TickStream t = new TickStream(400 * MS, 10_000 * MS);
        long now = 0;
        t.onTickEnd(now);
        t.onMove(false, now);
        t.onTickEnd(now += 50 * MS);
        assertNull(t.problem(now, 1_000 * MS));
        t.onMove(false, now);
        t.onMove(false, now);
        assertEquals("irregular-stream", t.problem(now, 1_000 * MS));
        assertNull(t.problem(now + 10_001 * MS - 1, Long.MAX_VALUE));
    }

    @Test
    void teleportMoveIsNotATick() {
        TickStream t = new TickStream(400 * MS, 10_000 * MS);
        t.onTickEnd(0);
        t.onMove(false, 0);
        t.onTeleportConfirm();
        assertEquals(TickStream.Move.TELEPORT, t.onMove(true, 0));
        assertNull(t.problem(0, 1_000 * MS));
    }

    @Test
    void landingIsLabelled() {
        TickStream t = new TickStream(400 * MS, 10_000 * MS);
        t.onTickEnd(0);
        t.onMove(false, 0);
        t.onTickEnd(50 * MS);
        assertEquals(TickStream.Move.LANDING, t.onMove(true, 50 * MS));
        assertEquals(2, t.lastLandingLabel()); // two tick-ends came before it
        t.onTickEnd(100 * MS);
        assertEquals(TickStream.Move.TICK, t.onMove(true, 100 * MS));
    }

    @Test
    void gapResets() {
        TickStream t = new TickStream(400 * MS, 10_000 * MS);
        t.onTickEnd(0);
        assertTrue(t.onTickEnd(600 * MS));
        assertNotNull(t.problem(2_000 * MS, 1_000 * MS));
    }

    @Test
    void releaseWaitsForThePreviousEdge() {
        Settings s = Settings.defaults();
        long edge = 0;
        // Landing at tick 100, delay 4: target 104. Ready early, so release just after tick 103's edge.
        Planner.Decision d = Planner.plan(s, null, 100, edge, 0, 0, 100, 101, 4, 50 * 100 * MS);
        assertTrue(d.hold());
        assertEquals(104, d.target());
        assertEquals(edge + 103 * Ticks.TICK + s.margin(), d.releaseNanos());
        // Ready too close to tick 104's edge: late.
        Planner.Decision late = Planner.plan(s, null, 100, edge, 0, 0, 100, 101, 4, 104 * Ticks.TICK - 10 * MS);
        assertEquals("late", late.reason());
    }

    @Test
    void delayRisesAtOnceAndFallsSlowly() {
        DelayPolicy p = new DelayPolicy(30_000 * MS);
        assertEquals(3, p.update(3, 0));
        assertEquals(4, p.update(4, MS));
        assertEquals(4, p.update(3, 2 * MS));
        assertEquals(4, p.update(3, 20_000 * MS));
        assertEquals(3, p.update(3, 30_003 * MS));
    }
}
