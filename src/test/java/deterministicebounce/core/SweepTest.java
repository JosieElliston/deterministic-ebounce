package deterministicebounce.core;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfSystemProperty;

/** Parameter sweep; run with {@code ./gradlew test --tests '*SweepTest' -Dsweep=1}. */
@EnabledIfSystemProperty(named = "sweep", matches = "1")
class SweepTest {
    @Test
    void sweep() {
        long MS = Ticks.MS;
        Simulation.Scenario[] scs = {
            SimulationTest.base("144 fps, clean"),
            SimulationTest.with(SimulationTest.base(""), "60 fps", 60, 0, 0.1, 3 * MS, 5, 0),
            SimulationTest.with(SimulationTest.base(""), "30 fps", 30, 0, 0.1, 3 * MS, 5, 0),
            SimulationTest.with(SimulationTest.base(""), "144, 30% ~10 ms", 144, 0, 0.3, 10 * MS, 5, 0),
        };
        for (double nm : new double[] {0.5, 1.0, 1.5}) {
            for (long slack : new long[] {10 * MS, 20 * MS}) {
                Settings d = Settings.defaults();
                Settings s = new Settings(d.probesPerSecond(), d.targetedFraction(), d.targetedEarly(), d.targetedLate(),
                        d.window(), d.minProbes(), d.missQuantile(), d.maxNoise(), d.maxBracket(), d.margin(), nm, slack, d.gap(),
                        d.staleTickEnd(), d.irregularCooldown(), d.readinessSamples(), d.readinessQuantile(),
                        d.delayFallAfter(), d.floorDelay(), d.maxDelay(), d.maxHold(), d.landingMaxAge());
                for (Simulation.Scenario sc : scs) {
                    int hits = 0, held = 0, early = 0, late = 0, land = 0;
                    StringBuilder ds = new StringBuilder();
                    for (int seed = 0; seed < 6; seed++) {
                        Simulation.Result r = new Simulation(sc, s, 100 + seed, 600_000 * MS).run();
                        hits += r.hits(); held += r.held(); early += r.early(); late += r.late(); land += r.landings();
                        ds.append(r.chosenDelays());
                    }
                    System.out.printf("noiseMargin %.1f slack %2d  %-18s held %5.1f%% hit %6.2f%% early %3d late %3d  D %s%n",
                            nm, slack / MS, sc.name(), 100.0 * held / land, 100.0 * hits / held, early, late,
                            ds.length() > 60 ? ds.substring(0, 60) : ds);
                }
            }
        }
    }
}
