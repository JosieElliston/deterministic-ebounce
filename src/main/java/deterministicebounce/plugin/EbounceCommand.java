package deterministicebounce.plugin;

import deterministicebounce.core.Planner;
import deterministicebounce.core.Settings;
import deterministicebounce.core.Ticks;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import org.bukkit.Bukkit;
import org.bukkit.command.Command;
import org.bukkit.command.CommandSender;
import org.bukkit.command.TabExecutor;
import org.bukkit.entity.Player;

/**
 * {@code /ebounce [status [player]] | delay [auto|ticks] | stats | mode [off|observe|hold] | reload}.
 */
final class EbounceCommand implements TabExecutor {
    private static final String ADMIN = "deterministicebounce.admin";
    private final DeterministicEbounce plugin;

    EbounceCommand(DeterministicEbounce plugin) {
        this.plugin = plugin;
    }

    @Override
    public boolean onCommand(CommandSender sender, Command command, String label, String[] args) {
        String sub = args.length == 0 ? "status" : args[0].toLowerCase(Locale.ROOT);
        switch (sub) {
            case "status" -> status(sender, args);
            case "delay" -> delay(sender, args);
            case "stats" -> {
                if (!admin(sender)) return true;
                sender.sendMessage("all players: " + plugin.stats().summary());
            }
            case "mode" -> {
                if (!admin(sender)) return true;
                if (args.length < 2) {
                    sender.sendMessage("mode: " + plugin.config().mode().id());
                    return true;
                }
                try {
                    plugin.setMode(Mode.parse(args[1]));
                    sender.sendMessage("mode set to " + plugin.config().mode().id());
                } catch (IllegalArgumentException ex) {
                    sender.sendMessage("modes: off, observe, hold");
                }
            }
            case "reload" -> {
                if (!admin(sender)) return true;
                plugin.reload();
                sender.sendMessage("reloaded; window sizes apply to sessions opened from now on");
            }
            default -> {
                return false;
            }
        }
        return true;
    }

    private boolean admin(CommandSender sender) {
        if (sender.hasPermission(ADMIN)) return true;
        sender.sendMessage("you need " + ADMIN);
        return false;
    }

    private void status(CommandSender sender, String[] args) {
        Player target;
        if (args.length >= 2) {
            if (!admin(sender)) return;
            target = Bukkit.getPlayerExact(args[1]);
        } else {
            target = sender instanceof Player p ? p : null;
        }
        if (target == null) {
            sender.sendMessage("no such player online");
            return;
        }
        Session s = plugin.session(target);
        if (s == null) {
            sender.sendMessage(target.getName() + ": not tracked (joined before the plugin loaded?)");
            return;
        }
        Settings st = plugin.config().settings();
        String problem = s.pubProblem;
        String noise = s.pubNoise == Long.MAX_VALUE ? "-" : String.format("%.1f ms", Ticks.ms(s.pubNoise));
        String ready;
        if (problem != null) ready = "no: " + problem;
        else if (s.pubProbes < st.minProbes()) ready = "no: warming up";
        else if (s.pubNoise > st.maxNoise()) ready = "no: too noisy";
        else if (s.effectiveDelay() < 0) ready = "no: measuring delay";
        else ready = "yes";
        int pref = s.preferredDelay;
        int eff = s.effectiveDelay();
        sender.sendMessage(target.getName() + " (" + s.user.getClientVersion().getReleaseName() + "), mode "
                + plugin.config().mode().id());
        sender.sendMessage("  deterministic bounces: " + ready);
        sender.sendMessage("  glide-off seen " + (eff < 0 ? "?" : eff) + " ticks after landing (minimum "
                + (s.pubMinDelay < 0 ? "?" : s.pubMinDelay) + ", preferred " + (pref <= 0 ? "auto" : pref) + ")");
        sender.sendMessage("  probes " + s.pubProbes + ", noise " + noise + ", margin "
                + String.format("%.1f ms", Ticks.ms(Planner.margin(st, s.pubNoise == Long.MAX_VALUE ? 0 : s.pubNoise)))
                + ", irregular moves " + s.pubIrregular);
        sender.sendMessage("  " + s.stats.summary());
    }

    private void delay(CommandSender sender, String[] args) {
        if (!(sender instanceof Player p)) {
            sender.sendMessage("players only");
            return;
        }
        if (args.length < 2) {
            Integer d = plugin.preferredDelay(p.getUniqueId());
            sender.sendMessage("your delay: " + (d == null ? "auto (as soon as your connection allows)" : d + " ticks")
                    + ". /ebounce delay <auto|ticks>");
            return;
        }
        int max = plugin.config().settings().maxDelay();
        int ticks;
        if (args[1].equalsIgnoreCase("auto")) {
            ticks = 0;
        } else {
            try {
                ticks = Integer.parseInt(args[1]);
            } catch (NumberFormatException ex) {
                sender.sendMessage("give a number of ticks, 1-" + max + ", or auto");
                return;
            }
            if (ticks < 1 || ticks > max) {
                sender.sendMessage("give a number of ticks, 1-" + max + ", or auto");
                return;
            }
        }
        plugin.setPreferredDelay(p, ticks);
        sender.sendMessage(ticks == 0
                ? "delay: auto"
                : "delay: " + ticks + " ticks, or more if your connection needs it. Takes effect from your next deploy.");
    }

    @Override
    public List<String> onTabComplete(CommandSender sender, Command command, String label, String[] args) {
        List<String> out = new ArrayList<>();
        if (args.length == 1) {
            out.add("status");
            out.add("delay");
            if (sender.hasPermission(ADMIN)) out.addAll(List.of("stats", "mode", "reload"));
        } else if (args.length == 2 && args[0].equalsIgnoreCase("delay")) {
            out.add("auto");
            for (int i = 2; i <= 6; i++) out.add(String.valueOf(i));
        } else if (args.length == 2 && args[0].equalsIgnoreCase("mode")) {
            out.addAll(List.of("off", "observe", "hold"));
        } else if (args.length == 2 && args[0].equalsIgnoreCase("status") && sender.hasPermission(ADMIN)) {
            for (Player p : Bukkit.getOnlinePlayers()) out.add(p.getName());
        }
        String prefix = args[args.length - 1].toLowerCase(Locale.ROOT);
        out.removeIf(s -> !s.toLowerCase(Locale.ROOT).startsWith(prefix));
        return out;
    }
}
