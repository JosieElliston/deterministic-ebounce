package deterministicebounce.testkit;

import com.destroystokyo.paper.event.server.ServerTickEndEvent;
import com.destroystokyo.paper.event.server.ServerTickStartEvent;
import java.io.BufferedWriter;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Random;
import java.util.concurrent.locks.LockSupport;
import org.bukkit.Bukkit;
import org.bukkit.GameMode;
import org.bukkit.Material;
import org.bukkit.configuration.file.FileConfiguration;
import org.bukkit.entity.Player;
import org.bukkit.event.EventHandler;
import org.bukkit.event.EventPriority;
import org.bukkit.event.Listener;
import org.bukkit.event.entity.PlayerDeathEvent;
import org.bukkit.event.player.PlayerJoinEvent;
import org.spigotmc.event.player.PlayerSpawnLocationEvent;
import org.bukkit.event.player.PlayerRespawnEvent;
import org.bukkit.inventory.ItemStack;
import org.bukkit.inventory.meta.Damageable;
import org.bukkit.plugin.java.JavaPlugin;
import org.bukkit.potion.PotionEffect;
import org.bukkit.potion.PotionEffectType;
import org.bukkit.util.Vector;

/**
 * Test-only. Reads {@code config.yml} (written by tools/matrix/run.py) once at startup:
 *
 * <ul>
 *   <li>{@code setup}: equip every player who joins or respawns with an unbreakable elytra,
 *       resistance and saturation, in survival, and respawn the dead at once;
 *   <li>{@code work-min-ms}, {@code work-max-ms}: extra work in every tick, uniform;
 *   <li>{@code spike-every-s}, {@code spike-ms}: on average one tick that long every so often;
 *   <li>{@code chaos-every-s}, {@code chaos-kinds}: on average one disruption per player every so
 *       often, of a random kind (see {@link #chaos});
 *   <li>{@code schedule}: console commands, each "SECONDS COMMAND", relative to startup;
 *   <li>{@code out}: directory for {@code ticks.csv}, {@code metrics.jsonl} and {@code events.jsonl}.
 * </ul>
 */
public final class Testkit extends JavaPlugin implements Listener {
    private final Random rnd = new Random();
    private boolean setup;
    private double workMin, workMax, spikeEvery, spikeMs, chaosEvery;
    private List<String> chaosKinds = List.of();
    private BufferedWriter ticks, metrics, events;
    private long tickStartNanos, tickStartMillis;
    private final List<Double> window = new ArrayList<>();
    private long tickNumber;

    @Override
    public void onEnable() {
        saveDefaultConfig();
        FileConfiguration c = getConfig();
        setup = c.getBoolean("setup", true);
        workMin = c.getDouble("work-min-ms", 0);
        workMax = c.getDouble("work-max-ms", 0);
        spikeEvery = c.getDouble("spike-every-s", 0);
        spikeMs = c.getDouble("spike-ms", 0);
        chaosEvery = c.getDouble("chaos-every-s", 0);
        chaosKinds = c.getStringList("chaos-kinds");
        Path out = Path.of(c.getString("out", getDataFolder().toPath().resolve("out").toString()));
        try {
            Files.createDirectories(out);
            ticks = open(out.resolve("ticks.csv"));
            ticks.write("epoch_ms,start_ns,end_ns,ms\n");
            metrics = open(out.resolve("metrics.jsonl"));
            events = open(out.resolve("events.jsonl"));
        } catch (IOException e) {
            throw new RuntimeException(e);
        }
        for (String line : c.getStringList("schedule")) {
            String[] parts = line.split(" ", 2);
            long at = Math.round(Double.parseDouble(parts[0]) * 20);
            Bukkit.getScheduler().runTaskLater(this, () -> {
                event(null, "command", parts[1]);
                Bukkit.dispatchCommand(Bukkit.getConsoleSender(), parts[1]);
            }, Math.max(1, at));
        }
        // Work and spikes run inside the tick, as part of the scheduler's work.
        Bukkit.getScheduler().runTaskTimer(this, this::load, 1, 1);
        Bukkit.getPluginManager().registerEvents(this, this);
        getLogger().info("testkit: work " + workMin + "-" + workMax + " ms, spike " + spikeMs + " ms every "
                + spikeEvery + " s, chaos " + chaosKinds + " every " + chaosEvery + " s, out " + out);
    }

    private static BufferedWriter open(Path p) throws IOException {
        return Files.newBufferedWriter(p, StandardCharsets.UTF_8);
    }

    @Override
    public void onDisable() {
        for (BufferedWriter w : new BufferedWriter[] {ticks, metrics, events}) {
            try {
                if (w != null) w.close();
            } catch (IOException ignored) {
            }
        }
    }

    private void load() {
        double ms = workMax > 0 ? workMin + rnd.nextDouble() * (workMax - workMin) : 0;
        if (spikeEvery > 0 && rnd.nextDouble() < 1 / (spikeEvery * 20)) {
            ms += spikeMs;
            event(null, "spike", String.valueOf(spikeMs));
        }
        if (ms > 0) {
            // Busy, like real tick work: parking would be cheaper but sleeps in ~1 ms steps.
            long until = System.nanoTime() + (long) (ms * 1e6);
            while (System.nanoTime() < until) Thread.onSpinWait();
        }
        if (chaosEvery > 0 && !chaosKinds.isEmpty()) {
            for (Player p : Bukkit.getOnlinePlayers()) {
                if (rnd.nextDouble() < 1 / (chaosEvery * 20)) chaos(p, chaosKinds.get(rnd.nextInt(chaosKinds.size())));
            }
        }
    }

    /** One disruption. Each is something a server or another plugin does to a gliding player. */
    private void chaos(Player p, String kind) {
        event(p, "chaos", kind);
        switch (kind) {
            case "teleport" -> p.teleport(p.getLocation().add(0, 2, 0));
            case "kill" -> p.setHealth(0);
            case "glow" -> {
                p.setGlowing(true);
                later(() -> p.setGlowing(false), 10);
            }
            case "levitate" -> p.addPotionEffect(new PotionEffect(PotionEffectType.LEVITATION, 10, 0));
            case "boost" -> p.setVelocity(p.getLocation().getDirection().multiply(1.5).add(new Vector(0, 0.3, 0)));
            case "elytra-break" -> {
                ItemStack e = new ItemStack(Material.ELYTRA);
                if (e.getItemMeta() instanceof Damageable d) {
                    d.setDamage(Material.ELYTRA.getMaxDurability() - 1);
                    e.setItemMeta(d);
                }
                p.getInventory().setChestplate(e);
                later(() -> equip(p), 60);
            }
            case "gamemode" -> {
                p.setGameMode(GameMode.CREATIVE);
                later(() -> p.setGameMode(GameMode.SURVIVAL), 20);
            }
            case "reload" -> Bukkit.dispatchCommand(Bukkit.getConsoleSender(), "ebounce reload");
            case "freeze" -> {
                Bukkit.dispatchCommand(Bukkit.getConsoleSender(), "tick freeze");
                later(() -> Bukkit.dispatchCommand(Bukkit.getConsoleSender(), "tick unfreeze"), 40);
            }
            case "stop-gliding" -> p.setGliding(false);
            default -> getLogger().warning("unknown chaos kind " + kind);
        }
    }

    private void later(Runnable r, long ticks) {
        Bukkit.getScheduler().runTaskLater(this, r, ticks);
    }

    private void equip(Player p) {
        if (!p.isOnline()) return;
        ItemStack elytra = new ItemStack(Material.ELYTRA);
        var meta = elytra.getItemMeta();
        meta.setUnbreakable(true);
        elytra.setItemMeta(meta);
        p.getInventory().setChestplate(elytra);
    }

    /**
     * Every join starts on the ground at the world spawn. why? the world persists between cases,
     * and a player saved mid-air (a chaos teleport, a climb) would rejoin there; the bots take
     * their first position as the floor.
     */
    @SuppressWarnings("deprecation")
    @EventHandler
    public void onSpawnLocation(PlayerSpawnLocationEvent e) {
        if (!setup) return;
        var w = e.getSpawnLocation().getWorld();
        var spawn = w.getSpawnLocation();
        e.setSpawnLocation(w.getHighestBlockAt(spawn).getLocation().add(0.5, 1, 0.5));
    }

    @EventHandler(priority = EventPriority.MONITOR)
    public void onJoin(PlayerJoinEvent e) {
        event(e.getPlayer(), "join", "");
        if (setup) later(() -> prepare(e.getPlayer()), 1);
    }

    @EventHandler(priority = EventPriority.MONITOR)
    public void onRespawn(PlayerRespawnEvent e) {
        event(e.getPlayer(), "respawn", "");
        if (setup) later(() -> prepare(e.getPlayer()), 1);
    }

    @EventHandler
    public void onDeath(PlayerDeathEvent e) {
        event(e.getPlayer(), "death", "");
        if (setup) later(() -> e.getPlayer().spigot().respawn(), 2);
    }

    private void prepare(Player p) {
        if (!p.isOnline()) return;
        p.setGameMode(GameMode.SURVIVAL);
        p.setAllowFlight(true); // the bot's moves are scripted, not physics
        equip(p);
        p.addPotionEffect(new PotionEffect(PotionEffectType.RESISTANCE, PotionEffect.INFINITE_DURATION, 255, true, false));
        p.addPotionEffect(new PotionEffect(PotionEffectType.SATURATION, PotionEffect.INFINITE_DURATION, 255, true, false));
    }

    @EventHandler
    public void onTickStart(ServerTickStartEvent e) {
        tickStartNanos = System.nanoTime();
        tickStartMillis = System.currentTimeMillis();
    }

    @EventHandler
    public void onTickEnd(ServerTickEndEvent e) {
        long end = System.nanoTime();
        double ms = (end - tickStartNanos) / 1e6;
        tickNumber++;
        window.add(ms);
        try {
            ticks.write(tickStartMillis + "," + tickStartNanos + "," + end + "," + String.format("%.3f", ms) + "\n");
            if (tickNumber % 200 == 0) {
                Runtime rt = Runtime.getRuntime();
                double mean = window.stream().mapToDouble(Double::doubleValue).average().orElse(0);
                double max = window.stream().mapToDouble(Double::doubleValue).max().orElse(0);
                metrics.write(String.format(
                        "{\"t\":%d,\"heap_mb\":%.1f,\"players\":%d,\"mspt_mean\":%.2f,\"mspt_max\":%.2f,\"threads\":%d}%n",
                        System.currentTimeMillis(), (rt.totalMemory() - rt.freeMemory()) / 1e6,
                        Bukkit.getOnlinePlayers().size(), mean, max, Thread.activeCount()));
                window.clear();
                ticks.flush();
                metrics.flush();
                events.flush();
            }
        } catch (IOException ignored) {
        }
    }

    private void event(Player p, String kind, String detail) {
        try {
            events.write(String.format("{\"t\":%d,\"player\":\"%s\",\"kind\":\"%s\",\"detail\":\"%s\"}%n",
                    System.currentTimeMillis(), p == null ? "" : p.getName(), kind, detail));
        } catch (IOException ignored) {
        }
    }
}
