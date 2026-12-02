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

    static Screen screen(Minecraft mc) {
        return mc.gui.screen();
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
