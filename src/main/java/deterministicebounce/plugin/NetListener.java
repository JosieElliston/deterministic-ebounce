package deterministicebounce.plugin;

import com.github.retrooper.packetevents.event.PacketListenerAbstract;
import com.github.retrooper.packetevents.event.PacketListenerPriority;
import com.github.retrooper.packetevents.event.PacketReceiveEvent;
import com.github.retrooper.packetevents.event.PacketSendEvent;
import com.github.retrooper.packetevents.event.UserDisconnectEvent;
import com.github.retrooper.packetevents.protocol.packettype.PacketType;
import com.github.retrooper.packetevents.protocol.packettype.PacketTypeCommon;
import com.github.retrooper.packetevents.wrapper.play.client.WrapperPlayClientEntityAction;
import com.github.retrooper.packetevents.wrapper.play.client.WrapperPlayClientPlayerFlying;
import com.github.retrooper.packetevents.wrapper.play.client.WrapperPlayClientPong;
import com.github.retrooper.packetevents.wrapper.play.server.WrapperPlayServerJoinGame;
import io.netty.buffer.ByteBuf;
import com.github.retrooper.packetevents.util.Vector3d;

/**
 * Packet hooks. Runs first (lowest priority) so that later listeners, such as an anticheat, see
 * the glide flag as the client will see it.
 */
final class NetListener extends PacketListenerAbstract {
    private final DeterministicEbounce plugin;

    NetListener(DeterministicEbounce plugin) {
        super(PacketListenerPriority.LOWEST);
        this.plugin = plugin;
    }

    @Override
    public void onPacketReceive(PacketReceiveEvent e) {
        PacketTypeCommon type = e.getPacketType();
        if (type == PacketType.Play.Client.PONG) {
            int id = new WrapperPlayClientPong(e).getId();
            if (!Session.isOurs(id)) return;
            e.setCancelled(true);
            Session s = plugin.session(e.getUser());
            if (s != null) s.onPong(id);
            return;
        }
        Session s = plugin.session(e.getUser());
        if (s == null) return;
        long now = System.nanoTime();
        if (type == PacketType.Play.Client.CLIENT_TICK_END) {
            s.onTickEnd(now);
        } else if (WrapperPlayClientPlayerFlying.isFlying(type)) {
            WrapperPlayClientPlayerFlying w = new WrapperPlayClientPlayerFlying(e);
            double[] position = null;
            if (w.hasPositionChanged()) {
                Vector3d v = w.getLocation().getPosition();
                position = new double[] {v.getX(), v.getY(), v.getZ()};
            }
            s.onMove(w.isOnGround(), position, now);
        } else if (type == PacketType.Play.Client.TELEPORT_CONFIRM) {
            s.onTeleportConfirm();
        } else if (type == PacketType.Play.Client.ENTITY_ACTION) {
            if (new WrapperPlayClientEntityAction(e).getAction()
                    == WrapperPlayClientEntityAction.Action.START_FLYING_WITH_ELYTRA) {
                s.onStartGlideRequest();
            }
        }
    }

    @Override
    public void onPacketSend(PacketSendEvent e) {
        PacketTypeCommon type = e.getPacketType();
        if (type == PacketType.Play.Server.JOIN_GAME) {
            int entityId = new WrapperPlayServerJoinGame(e).getEntityId();
            plugin.openSession(e.getUser(), entityId);
            return;
        }
        Session s = plugin.session(e.getUser());
        if (s == null) return;
        if (type == PacketType.Play.Server.ENTITY_METADATA) {
            int id = peekVarInt(e.getByteBuf());
            if (id == s.entityId() || id == Integer.MIN_VALUE) s.onSelfMetadata(e);
        } else if (type == PacketType.Play.Server.PLAYER_POSITION_AND_LOOK) {
            s.onTeleportSent(e);
        } else if (type == PacketType.Play.Server.RESPAWN || type == PacketType.Play.Server.CONFIGURATION_START) {
            s.onJoinOrRespawn(-1);
        }
    }

    @Override
    public void onUserDisconnect(UserDisconnectEvent e) {
        plugin.closeSession(e.getUser());
    }

    /**
     * Reads the entity id at the front of an entity-data packet without decoding the rest, which
     * for most packets belongs to some other entity. MIN_VALUE if it can't.
     */
    private static int peekVarInt(Object buffer) {
        if (!(buffer instanceof ByteBuf buf)) return Integer.MIN_VALUE;
        int index = buf.readerIndex();
        int value = 0;
        for (int i = 0; i < 5; i++) {
            if (index + i >= buf.writerIndex()) return Integer.MIN_VALUE;
            byte b = buf.getByte(index + i);
            value |= (b & 0x7F) << (7 * i);
            if ((b & 0x80) == 0) return value;
        }
        return Integer.MIN_VALUE;
    }
}
