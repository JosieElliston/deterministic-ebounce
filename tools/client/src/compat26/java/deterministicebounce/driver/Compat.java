package deterministicebounce.driver;

import net.minecraft.client.Minecraft;
import net.minecraft.client.gui.screens.ConnectScreen;
import net.minecraft.client.gui.screens.Screen;
import net.minecraft.client.gui.screens.TitleScreen;
import net.minecraft.client.multiplayer.ServerData;
import net.minecraft.client.multiplayer.resolver.ServerAddress;

/** The calls that differ between Minecraft versions: this copy is for 26.x. */
final class Compat {
    private Compat() {}

    /** {@code mc.screen} through 26.1.x, {@code mc.gui.screen()} from 26.2; this builds against both. */
    static Screen screen(Minecraft mc) {
        try {
            return (Screen) Minecraft.class.getField("screen").get(mc);
        } catch (ReflectiveOperationException e) {
            try {
                Object gui = Minecraft.class.getField("gui").get(mc);
                return (Screen) gui.getClass().getMethod("screen").invoke(gui);
            } catch (ReflectiveOperationException e2) {
                throw new IllegalStateException("no screen accessor", e2);
            }
        }
    }


    static void connect(Minecraft mc, String server) {
        ConnectScreen.startConnecting(new TitleScreen(), mc, ServerAddress.parseString(server),
                new ServerData("test", server, ServerData.Type.OTHER), false, null);
    }

    static void chat(Minecraft mc, String message) {
        if (message.startsWith("/")) mc.player.connection.sendCommand(message.substring(1));
        else mc.player.connection.sendChat(message);
    }
}
