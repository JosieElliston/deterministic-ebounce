package deterministicebounce.plugin;

import java.util.Locale;

public enum Mode {
    /** Do nothing beyond what the server already does. */
    OFF,
    /** Probe, plan and measure every glide-off, but send it when the server does. */
    OBSERVE,
    /** Hold landing glide-offs until their planned release. */
    HOLD;

    public static Mode parse(String s) {
        return valueOf(s.trim().toUpperCase(Locale.ROOT));
    }

    public String id() {
        return name().toLowerCase(Locale.ROOT);
    }
}
