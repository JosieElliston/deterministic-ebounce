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
        String id = s.trim().toLowerCase(Locale.ROOT);
        // YAML 1.1 reads an unquoted `mode: off` as the boolean false.
        if (id.equals("false")) return OFF;
        return valueOf(id.toUpperCase(Locale.ROOT));
    }

    public String id() {
        return name().toLowerCase(Locale.ROOT);
    }
}
