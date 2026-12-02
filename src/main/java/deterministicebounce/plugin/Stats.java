package deterministicebounce.plugin;

import java.util.Map;
import java.util.TreeMap;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.LongAdder;

/** Counts of glide-off results, safe to update from any thread. */
final class Stats {
    private final Map<String, LongAdder> results = new ConcurrentHashMap<>();
    private final Map<String, LongAdder> passReasons = new ConcurrentHashMap<>();
    /** For landings that weren't held: ticks from landing to the first tick that saw the glide-off. */
    private final Map<Long, LongAdder> passedDelays = new ConcurrentHashMap<>();

    void record(Outcome o) {
        results.computeIfAbsent(o.result(), k -> new LongAdder()).increment();
        if (!o.held() && o.dropped == null) {
            passReasons.computeIfAbsent(o.decision.reason(), k -> new LongAdder()).increment();
            if (o.landing >= 0 && o.seen >= 0) {
                passedDelays.computeIfAbsent(o.seen - o.landing, k -> new LongAdder()).increment();
            }
        }
    }

    long count(String result) {
        LongAdder a = results.get(result);
        return a == null ? 0 : a.sum();
    }

    String summary() {
        long hit = count("hit"), early = count("early"), late = count("late");
        long held = hit + early + late;
        String rate = held == 0 ? "-" : String.format("%.1f%%", 100.0 * hit / held);
        return "held " + held + " (hit " + hit + ", early " + early + ", late " + late + ", " + rate + " on time)"
                + ", dropped " + count("dropped")
                + "; passed " + count("passed") + " " + snapshot(passReasons)
                + "; passed landings' delays " + snapshot(passedDelays);
    }

    private static <K extends Comparable<K>> String snapshot(Map<K, LongAdder> m) {
        TreeMap<K, Long> t = new TreeMap<>();
        m.forEach((k, v) -> t.put(k, v.sum()));
        return t.toString();
    }
}
