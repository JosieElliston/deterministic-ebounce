package deterministicebounce.core;

import static org.junit.jupiter.api.Assertions.assertTrue;

import org.junit.jupiter.api.Test;

class SimulationTest {
    private static final long MS = Ticks.MS;
    private static final long TEN_MINUTES = 600_000 * MS;

    public static Simulation.Scenario base(String name) {
        return new Simulation.Scenario(name, 144, 0.2, 0, 30 * MS, 30 * MS, 0.1, 3 * MS, 5, 5 * MS, 20 * MS, 0);
    }

    public static Simulation.Scenario with(Simulation.Scenario s, String name, double fps, double hitches, double jitterChance,
            long jitterMean, double ppm, int preferred) {
        return new Simulation.Scenario(name, fps, s.frameJitter(), hitches, s.downMin(), s.upMin(), jitterChance,
                jitterMean, ppm, s.workMin(), s.workMax(), preferred);
    }

    static Simulation.Result run(Simulation.Scenario sc, long seed) {
        Simulation.Result r = new Simulation(sc, Settings.defaults(), seed, TEN_MINUTES).run();
        System.out.println(r.summary());
        return r;
    }

    @Test
    void cleanConnectionIsDeterministic() {
        Simulation.Result r = run(base("144 fps, clean"), 1);
        assertTrue(r.holdRate() > 0.95, "held " + r.holdRate());
        assertTrue(r.hitRate() > 0.995, "hit " + r.hitRate());
    }

    @Test
    void sixtyFps() {
        Simulation.Result r = run(with(base(""), "60 fps, clean", 60, 0, 0.1, 3 * MS, 5, 0), 2);
        assertTrue(r.hitRate() > 0.99, "hit " + r.hitRate());
    }

    @Test
    void preferredDelayIsHonored() {
        Simulation.Result r = run(with(base(""), "144 fps, prefers D=5", 144, 0, 0.1, 3 * MS, 5, 5), 3);
        assertTrue(r.chosenDelays().keySet().stream().allMatch(d -> d >= 5));
        assertTrue(r.hitRate() > 0.995, "hit " + r.hitRate());
    }

    @Test
    void clockDrift() {
        Simulation.Result r = run(with(base(""), "144 fps, 50 ppm drift", 144, 0, 0.1, 3 * MS, 50, 0), 4);
        assertTrue(r.hitRate() > 0.99, "hit " + r.hitRate());
    }

    /** Not pass/fail: prints how things degrade, for the README. */
    @Test
    void degradation() {
        Simulation.Scenario b = base("");
        run(with(b, "30 fps", 30, 0, 0.1, 3 * MS, 5, 0), 5);
        run(with(b, "144 fps, frame hitches 1/s", 144, 1, 0.1, 3 * MS, 5, 0), 6);
        run(with(b, "144 fps, frame hitches 0.1/s", 144, 0.1, 0.1, 3 * MS, 5, 0), 10);
        run(with(b, "144 fps, 30% delayed ~10 ms", 144, 0, 0.3, 10 * MS, 5, 0), 7);
        run(with(b, "144 fps, 30% delayed ~30 ms", 144, 0, 0.3, 30 * MS, 5, 0), 8);
        Simulation.Result bad = run(with(b, "144 fps, 30% delayed ~30, D=5", 144, 0, 0.3, 30 * MS, 5, 5), 9);
        assertTrue(bad.landings() > 0);
    }
}
