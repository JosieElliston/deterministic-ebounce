package deterministicebounce.plugin;

import com.destroystokyo.paper.event.server.ServerTickEndEvent;
import com.destroystokyo.paper.event.server.ServerTickStartEvent;
import com.github.retrooper.packetevents.PacketEvents;
import com.github.retrooper.packetevents.event.PacketListenerCommon;
import com.github.retrooper.packetevents.protocol.player.User;
import io.netty.channel.Channel;
import java.io.BufferedWriter;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.time.LocalDate;
import java.util.Map;
import java.util.Objects;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import org.bukkit.Location;
import org.bukkit.NamespacedKey;
import org.bukkit.entity.Player;
import org.bukkit.event.EventHandler;
import org.bukkit.event.EventPriority;
import org.bukkit.event.Listener;
import org.bukkit.event.player.PlayerJoinEvent;
import org.bukkit.event.player.PlayerMoveEvent;
import org.bukkit.event.player.PlayerQuitEvent;
import org.bukkit.persistence.PersistentDataType;
import org.bukkit.plugin.java.JavaPlugin;

public final class DeterministicEbounce extends JavaPlugin implements Listener {
    private volatile Config config;
    private final Map<User, Session> sessions = new ConcurrentHashMap<>();
    private final Map<UUID, Session> byUuid = new ConcurrentHashMap<>();
    private final Map<UUID, Integer> preferredDelays = new ConcurrentHashMap<>();
    private final Stats stats = new Stats();
    private PacketListenerCommon listener;
    private NamespacedKey delayKey;
    private ExecutorService logWriter;
    /** Set on the main thread when the server isn't ticking every 50 ms, else null. */
    volatile String serverProblem;
    private long tickStart;
    private long tickNumber;

    @Override
    public void onEnable() {
        saveDefaultConfig();
        reload();
        delayKey = new NamespacedKey(this, "delay");
        logWriter = Executors.newSingleThreadExecutor(r -> {
            Thread t = new Thread(r, "DeterministicEbounce log");
            t.setDaemon(true);
            return t;
        });
        listener = PacketEvents.getAPI().getEventManager().registerListener(new NetListener(this));
        getServer().getPluginManager().registerEvents(this, this);
        EbounceCommand cmd = new EbounceCommand(this);
        Objects.requireNonNull(getCommand("ebounce")).setExecutor(cmd);
        Objects.requireNonNull(getCommand("ebounce")).setTabCompleter(cmd);
        for (Player p : getServer().getOnlinePlayers()) loadPreference(p);
        getLogger().info("mode " + config.mode().id() + "; players already online are tracked from their next join");
    }

    @Override
    public void onDisable() {
        if (listener != null) PacketEvents.getAPI().getEventManager().unregisterListener(listener);
        sessions.values().forEach(Session::close);
        sessions.clear();
        byUuid.clear();
        if (logWriter != null) {
            logWriter.shutdown();
            try {
                logWriter.awaitTermination(2, TimeUnit.SECONDS);
            } catch (InterruptedException ignored) {
                Thread.currentThread().interrupt();
            }
        }
    }

    void reload() {
        reloadConfig();
        config = Config.read(getConfig());
    }

    Config config() {
        return config;
    }

    void setMode(Mode mode) {
        getConfig().set("mode", mode.id());
        saveConfig();
        config = new Config(mode, config.endGlideOnLanding(), config.logEvents(), config.settings());
    }

    Stats stats() {
        return stats;
    }

    // ---- sessions ----

    Session session(User user) {
        return user == null ? null : sessions.get(user);
    }

    Session session(Player player) {
        return byUuid.get(player.getUniqueId());
    }

    /** On the player's event loop, as the server sends the login packet. */
    void openSession(User user, int entityId) {
        Session existing = sessions.get(user);
        if (existing != null) {
            existing.onJoinOrRespawn(entityId);
            return;
        }
        if (!(user.getChannel() instanceof Channel channel)) return;
        Session s = new Session(this, user, channel, entityId);
        sessions.put(user, s);
        if (s.uuid != null) byUuid.put(s.uuid, s);
        s.startProbing();
    }

    void closeSession(User user) {
        Session s = sessions.remove(user);
        if (s != null) {
            s.close();
            if (s.uuid != null) byUuid.remove(s.uuid, s);
        }
    }

    @EventHandler(priority = EventPriority.MONITOR)
    public void onQuit(PlayerQuitEvent e) {
        Session s = byUuid.remove(e.getPlayer().getUniqueId());
        if (s != null) {
            s.close();
            sessions.remove(s.user, s);
        }
    }

    // ---- main thread ----

    @EventHandler
    public void onTickStart(ServerTickStartEvent e) {
        tickStart = System.nanoTime();
    }

    @EventHandler
    public void onTickEnd(ServerTickEndEvent e) {
        long end = System.nanoTime();
        tickNumber++;
        var ticks = getServer().getServerTickManager();
        serverProblem = ticks.isFrozen() || ticks.isSprinting() || ticks.getTickRate() != 20f ? "server-tick-rate" : null;
        if (config.mode() == Mode.OFF) return;
        for (Session s : sessions.values()) {
            if (s.landedThisTick) {
                s.landedThisTick = false;
                Player p = getServer().getPlayer(s.uuid);
                if (p != null && p.isGliding()) p.setGliding(false);
            }
            s.mainTick(tickStart, end, tickNumber);
        }
    }

    /**
     * Notes a landing as the server handles it. Vanilla checks the ground once per tick, so when the
     * landing move and the jump move are handled in the same gap between ticks it sees only the jump
     * and keeps the glide. Ending the glide at the end of this tick ({@link #onTickEnd}) is when
     * vanilla's own check would have ended it, so the timing matches a bounce vanilla does catch.
     */
    @EventHandler(priority = EventPriority.MONITOR, ignoreCancelled = true)
    public void onMove(PlayerMoveEvent e) {
        if (!config.endGlideOnLanding() || config.mode() == Mode.OFF) return;
        Session s = byUuid.get(e.getPlayer().getUniqueId());
        if (s == null) return;
        Location to = e.getTo();
        if (s.isLanding(to.getX(), to.getY(), to.getZ())) s.landedThisTick = true;
    }

    // ---- preferences ----

    Integer preferredDelay(UUID uuid) {
        return uuid == null ? null : preferredDelays.get(uuid);
    }

    @EventHandler(priority = EventPriority.LOWEST)
    public void onJoin(PlayerJoinEvent e) {
        loadPreference(e.getPlayer());
    }

    private void loadPreference(Player p) {
        Integer d = p.getPersistentDataContainer().get(delayKey, PersistentDataType.INTEGER);
        if (d == null) preferredDelays.remove(p.getUniqueId());
        else preferredDelays.put(p.getUniqueId(), d);
        Session s = session(p);
        if (s != null) s.preferredDelay = d == null ? 0 : d;
    }

    /** 0 is automatic: the smallest delay the connection allows. */
    void setPreferredDelay(Player p, int ticks) {
        if (ticks <= 0) p.getPersistentDataContainer().remove(delayKey);
        else p.getPersistentDataContainer().set(delayKey, PersistentDataType.INTEGER, ticks);
        loadPreference(p);
    }

    // ---- event log ----

    void log(Outcome o, String player, String clientVersion) {
        if (!config.logEvents()) return;
        String line = o.json(player, clientVersion);
        Path dir = getDataFolder().toPath().resolve("events");
        logWriter.execute(() -> {
            try {
                Files.createDirectories(dir);
                Path file = dir.resolve(LocalDate.now() + ".jsonl");
                try (BufferedWriter w = Files.newBufferedWriter(
                        file, StandardCharsets.UTF_8, StandardOpenOption.CREATE, StandardOpenOption.APPEND)) {
                    w.write(line);
                    w.newLine();
                }
            } catch (IOException ex) {
                getLogger().warning("event log: " + ex.getMessage());
            }
        });
    }
}
