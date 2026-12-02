package deterministicebounce.plugin;

import deterministicebounce.core.Settings;
import deterministicebounce.core.Ticks;
import org.bukkit.configuration.file.FileConfiguration;

/** The plugin's config.yml, read once per load or reload. */
public record Config(Mode mode, boolean endGlideOnLanding, boolean logEvents, Settings settings) {
    static Config read(FileConfiguration c) {
        Settings d = Settings.defaults();
        Settings s = new Settings(
                c.getDouble("probe.per-second", d.probesPerSecond()),
                c.getDouble("probe.aimed-fraction", d.targetedFraction()),
                ms(c, "probe.aimed-before-ms", d.targetedEarly()),
                ms(c, "probe.aimed-after-ms", d.targetedLate()),
                ms(c, "edge.window-ms", d.window()),
                c.getInt("edge.min-probes", d.minProbes()),
                c.getDouble("edge.miss-quantile", d.missQuantile()),
                ms(c, "edge.max-noise-ms", d.maxNoise()),
                ms(c, "edge.max-bracket-ms", d.maxBracket()),
                ms(c, "release.margin-ms", d.margin()),
                c.getDouble("release.noise-margin", d.noiseMargin()),
                ms(c, "release.late-slack-ms", d.lateSlack()),
                ms(c, "stream.gap-reset-ms", d.gap()),
                ms(c, "stream.stale-ms", d.staleTickEnd()),
                ms(c, "stream.irregular-cooldown-ms", d.irregularCooldown()),
                c.getInt("delay.readiness-samples", d.readinessSamples()),
                c.getDouble("delay.readiness-quantile", d.readinessQuantile()),
                ms(c, "delay.fall-after-ms", d.delayFallAfter()),
                c.getInt("delay.floor-ticks", d.floorDelay()),
                c.getInt("delay.max-ticks", d.maxDelay()),
                ms(c, "release.max-hold-ms", d.maxHold()),
                c.getInt("landing.max-age-ticks", d.landingMaxAge()));
        return new Config(
                Mode.parse(c.getString("mode", "hold")),
                c.getBoolean("end-glide-on-landing", true),
                c.getBoolean("log-events", true),
                s);
    }

    private static long ms(FileConfiguration c, String path, long def) {
        return (long) (c.getDouble(path, Ticks.ms(def)) * Ticks.MS);
    }
}
