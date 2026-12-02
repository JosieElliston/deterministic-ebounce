package deterministicebounce.driver;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import net.fabricmc.api.ClientModInitializer;
import net.fabricmc.fabric.api.client.event.lifecycle.v1.ClientTickEvents;
import net.minecraft.client.InactivityFpsLimit;
import net.minecraft.client.Minecraft;
import net.minecraft.client.gui.screens.ConnectScreen;
import net.minecraft.client.player.LocalPlayer;
import java.util.ArrayList;
import java.util.List;

/**
 * Test-only. Reads {@code driver.json} in the game directory (written by tools/matrix/run.py) and:
 *
 * <ul>
 *   <li>stays connected to {@code server}, reconnecting after a disconnect;
 *   <li>if {@code bounce}, runs forward and sprints along a circle and bounces: jumps on the tick
 *       after each landing, and redeploys as soon as the glide-off has arrived;
 *   <li>writes one JSON line per landing to {@code truth}: the landing tick, the first tick that
 *       saw the glide-off and their difference, or {@code kept} if the next landing came first;
 *   <li>applies {@code fps} (0 for unlimited) and {@code inactivity} ("afk" or "minimized");
 *   <li>sends each line of {@code chat}, one a second from 3 s after joining: commands for other
 *       client mods that read them from chat.
 * </ul>
 *
 * <p>Ticks are counted from joining. A landing is the tick at whose end the player is on the
 * ground while gliding, so the move it sends carries onGround. A glide-off is seen by the first
 * tick that starts with the player not gliding: between one tick's end and the next tick's start
 * the client only handles packets, so the change came from the server.
 */
public final class Driver implements ClientModInitializer {
    private static final Path CONTROL = Path.of("driver.json");

    private long controlModified = -1;
    private String server;
    private Path truth;
    private boolean bounce;
    private float pitch = 10;
    private List<String> chat = List.of();
    private long joinedAt = -1;
    private int chatSent;
    private long lastAttempt;

    private LocalPlayer player;
    private long tick;
    private boolean glidingAtEnd;
    private boolean groundAtEnd = true;
    private long waitingFor = -1;
    private long waitingSince;
    private boolean jumpedLast;

    @Override
    public void onInitializeClient() {
        ClientTickEvents.START_CLIENT_TICK.register(this::start);
        ClientTickEvents.END_CLIENT_TICK.register(this::end);
    }

    private void readControl(Minecraft mc) {
        try {
            if (!Files.exists(CONTROL)) return;
            long modified = Files.getLastModifiedTime(CONTROL).toMillis();
            if (modified == controlModified) return;
            controlModified = modified;
            JsonObject c = JsonParser.parseString(Files.readString(CONTROL)).getAsJsonObject();
            String newServer = c.has("server") ? c.get("server").getAsString() : null;
            truth = c.has("truth") ? Path.of(c.get("truth").getAsString()) : null;
            bounce = c.has("bounce") && c.get("bounce").getAsBoolean();
            if (c.has("pitch")) pitch = c.get("pitch").getAsFloat();
            List<String> newChat = new ArrayList<>();
            if (c.has("chat")) c.get("chat").getAsJsonArray().forEach(x -> newChat.add(x.getAsString()));
            chat = newChat;
            int fps = c.has("fps") ? c.get("fps").getAsInt() : 0;
            mc.options.framerateLimit().set(fps <= 0 ? 260 : fps);
            mc.options.enableVsync().set(false);
            mc.options.pauseOnLostFocus = false;
            String inactivity = c.has("inactivity") ? c.get("inactivity").getAsString() : "minimized";
            mc.options.inactivityFpsLimit().set("afk".equals(inactivity) ? InactivityFpsLimit.AFK : InactivityFpsLimit.MINIMIZED);
            server = newServer;
            System.out.println("[driver] control: server " + server + ", bounce " + bounce + ", fps " + fps + ", truth " + truth);
        } catch (IOException | RuntimeException e) {
            System.out.println("[driver] bad control file: " + e);
        }
    }

    private void start(Minecraft mc) {
        if (mc.level == null || mc.player == null) {
            if (tick % 20 == 0) readControl(mc);
            tick++;
            if (server != null && !(Compat.screen(mc) instanceof ConnectScreen)
                    && System.currentTimeMillis() - lastAttempt > 5000) {
                lastAttempt = System.currentTimeMillis();
                Compat.connect(mc, server);
            }
            return;
        }
        LocalPlayer p = mc.player;
        if (p != player) {
            // Joined, or respawned: a new player object.
            if (waitingFor >= 0) write("{\"t\":%d,\"bot\":\"%s\",\"landing\":%d,\"dropped\":true}", waitingSince, p.getName().getString(), waitingFor);
            if (player == null || mc.level != player.level()) tick = 0;
            player = p;
            joinedAt = System.currentTimeMillis();
            chatSent = 0;
            waitingFor = -1;
            glidingAtEnd = p.isFallFlying();
            groundAtEnd = p.onGround();
        }
        // Chat lines from the control file, one a second from 3 s after joining: commands for
        // other client mods (a cheat client's own commands, which it reads from chat).
        if (chatSent < chat.size() && joinedAt > 0 && System.currentTimeMillis() - joinedAt > 3000 + 1000L * chatSent) {
            String line = chat.get(chatSent++);
            System.out.println("[driver] chat: " + line);
            Compat.chat(mc, line);
        }
        boolean gliding = p.isFallFlying();
        if (glidingAtEnd && !gliding && waitingFor >= 0) {
            write("{\"t\":%d,\"bot\":\"%s\",\"landing\":%d,\"seen\":%d,\"delta\":%d}",
                    waitingSince, p.getName().getString(), waitingFor, tick, tick - waitingFor);
            waitingFor = -1;
        }
        if (bounce) {
            mc.options.keyUp.setDown(true);
            mc.options.keySprint.setDown(true);
            p.setYRot(p.getYRot() + 4);
            p.setXRot(pitch);
            boolean want = p.onGround() || !gliding;
            boolean jump = want && !jumpedLast;
            mc.options.keyJump.setDown(jump);
            jumpedLast = jump;
        }
    }

    private void end(Minecraft mc) {
        LocalPlayer p = mc.player;
        if (p == null || p != player) return;
        boolean ground = p.onGround();
        boolean gliding = p.isFallFlying();
        if (ground && !groundAtEnd && gliding) {
            if (waitingFor >= 0) {
                write("{\"t\":%d,\"bot\":\"%s\",\"landing\":%d,\"kept\":true}", waitingSince, p.getName().getString(), waitingFor);
            }
            waitingFor = tick;
            waitingSince = System.currentTimeMillis();
        }
        groundAtEnd = ground;
        glidingAtEnd = gliding;
        if (tick % 20 == 0) readControl(mc);
        tick++;
    }

    private void write(String format, Object... args) {
        if (truth == null) return;
        try {
            Files.writeString(truth, String.format(format, args) + "\n", StandardCharsets.UTF_8,
                    StandardOpenOption.CREATE, StandardOpenOption.APPEND);
        } catch (IOException e) {
            System.out.println("[driver] truth: " + e);
        }
    }
}
