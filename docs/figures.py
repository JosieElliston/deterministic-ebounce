"""Draws the timing figures in docs/: python3 docs/figures.py

Times are in ms. Every panel uses 30 ms each way and 15 ms of server work per tick unless its title
says otherwise. Edit the numbers here and rerun rather than editing the SVGs. The style follows the
figures in elytra-tas.
"""

from pathlib import Path

W_PX = 1000
X0 = 110          # x of t = 0
PX = 4            # px per ms
WORK = 15
CLIENT_WORK = 4
ONE_WAY = 30

# Dark, with the background drawn in, so the figure looks the same in a README, a PNG or a
# chat preview. Plain colors, not CSS variables: rsvg and some image previews don't support var().
BACKGROUND = "#1f1e1d"
STYLE = """<style>
text{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Helvetica,Arial,sans-serif;font-size:13px;fill:#e8e6df;dominant-baseline:central}
.h{font-size:15px;font-weight:600}
.m{fill:#b4b2a9}
.s{font-size:11px;fill:#b4b2a9}
.c{text-anchor:middle}
.box{fill:#3a3936}
.seen{fill:#5dcaa5}
.brk{fill:none;stroke:#b4b2a9;stroke-width:1}
.edge{stroke:#e8e6df;stroke-width:1;stroke-dasharray:2 3}
.pk{fill:none;stroke-width:1.75}
.wait{fill:none;stroke-width:1.75;stroke-dasharray:5 4}
.move{stroke:#afa9ec}.reply{stroke:#5dcaa5}.ping{stroke:#b4b2a9}
.dot-move{fill:#afa9ec}.dot-reply{fill:#5dcaa5}
</style>"""


def defs():
    out = ["<defs>"]
    for kind in ("move", "reply", "ping"):
        out.append(f'<marker id="a-{kind}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
                   f'orient="auto-start-reverse"><path d="M1 1L9 5L1 9" fill="none" class="{kind}" '
                   f'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></marker>')
    out.append("</defs>")
    return "\n".join(out)


def x(t):
    return X0 + PX * t


def client_ticks(first, labels, seen=None):
    """Client ticks 50 ms apart from `first`, labeled; the one at index `seen` is highlighted."""
    return [(first + 50 * i, label, i == seen) for i, label in enumerate(labels)]


TICKS_L4 = ("L", "L+1", "L+2", "L+3", "L+4")


class Panel:
    """One timeline: a title, two rows of brackets, the server row, the client row."""

    HEIGHT = 250

    def __init__(self, y0, title, server_ticks, client_ticks):
        """server_ticks: (start, work, label); client_ticks: (time, label, seen)."""
        self.y0 = y0
        self.s0, self.s1 = y0 + 62, y0 + 94      # server boxes
        self.c0, self.c1 = y0 + 160, y0 + 182    # client boxes
        self.parts = [f'<text class="h" x="20" y="{y0}">{title}</text>',
                      f'<text class="m" x="20" y="{(self.s0 + self.s1) / 2}">server</text>',
                      f'<text class="m" x="20" y="{(self.c0 + self.c1) / 2}">client</text>']
        for t, work, label in server_ticks:
            self.parts.append(f'<rect class="box" x="{x(t)}" y="{self.s0}" width="{PX * work}" height="{self.s1 - self.s0}"/>')
            self.parts.append(f'<text class="c" x="{x(t + work / 2)}" y="{(self.s0 + self.s1) / 2}">{label}</text>')
        for t, label, seen in client_ticks:
            cls = "seen" if seen else "box"
            self.parts.append(f'<rect class="{cls}" x="{x(t)}" y="{self.c0}" width="{PX * CLIENT_WORK}" height="{self.c1 - self.c0}"/>')
            self.parts.append(f'<text class="s c" x="{x(t + CLIENT_WORK / 2)}" y="{self.c1 + 11}">{label}</text>')

    def up(self, kind, t_send, t_arrive):
        self.parts.append(f'<line class="pk {kind}" x1="{x(t_send)}" y1="{self.c0}" x2="{x(t_arrive)}" y2="{self.s1}" '
                          f'marker-end="url(#a-{kind})"/>')

    def down(self, kind, t_send, t_arrive):
        self.parts.append(f'<line class="pk {kind}" x1="{x(t_send)}" y1="{self.s1}" x2="{x(t_arrive)}" y2="{self.c0}" '
                          f'marker-end="url(#a-{kind})"/>')

    # Waits run along the edge packets arrive at, so each arrow's tip meets the next one's tail.
    def server_wait(self, kind, t0, t1, dot=None):
        y = self.s1
        self.parts.append(f'<line class="wait {kind}" x1="{x(t0)}" y1="{y}" x2="{x(t1)}" y2="{y}" marker-end="url(#a-{kind})"/>')
        if dot is not None:
            self.parts.append(f'<circle cx="{x(dot)}" cy="{y}" r="3" class="dot-{kind}"/>')

    def client_wait(self, kind, t0, t1):
        y = self.c0
        self.parts.append(f'<line class="wait {kind}" x1="{x(t0)}" y1="{y}" x2="{x(t1)}" y2="{y}" marker-end="url(#a-{kind})"/>')

    def bracket(self, row, t0, t1, label):
        y = self.y0 + (30 if row == 2 else 54)
        self.parts.append(f'<path class="brk" d="M{x(t0)} {y + 5}V{y}H{x(t1)}V{y + 5}"/>')
        self.parts.append(f'<text class="c" x="{(x(t0) + x(t1)) / 2}" y="{y - 9}">{label}</text>')

    def bracket_below(self, t0, t1, label):
        y = self.c1 + 26
        self.parts.append(f'<path class="brk" d="M{x(t0)} {y - 5}V{y}H{x(t1)}V{y - 5}"/>')
        self.parts.append(f'<text class="c" x="{(x(t0) + x(t1)) / 2}" y="{y + 12}">{label}</text>')

    def edge(self, t, label):
        """A vertical dotted line through the server row, labeled above the brackets."""
        self.parts.append(f'<line class="edge" x1="{x(t)}" y1="{self.y0 + 30}" x2="{x(t)}" y2="{self.s1}"/>')
        if label:
            self.parts.append(f'<text class="c" x="{x(t)}" y="{self.y0 + 21}">{label}</text>')

    def label(self, t_bottom, t_top, label, nudge=0):
        """A label beside the midpoint of a packet line, on the side the line leans away from."""
        mid, y = (x(t_bottom) + x(t_top)) / 2, (self.c0 + self.s1) / 2 + nudge
        if t_top > t_bottom:
            self.parts.append(f'<text x="{mid + 10}" y="{y}">{label}</text>')
        else:
            self.parts.append(f'<text x="{mid - 10}" y="{y}" style="text-anchor:end">{label}</text>')

    def note(self, row, t, label):
        y = self.y0 + (30 if row == 2 else 54)
        self.parts.append(f'<text class="c" x="{x(t)}" y="{y - 9}">{label}</text>')

    def svg(self):
        return "\n".join(self.parts)


def legend(y, items):
    out = []
    for i, (kind, dashed, label) in enumerate(items):
        yy = y + 22 * i
        if kind == "seen":
            out.append(f'<rect class="seen" x="36" y="{yy - 11}" width="{PX * CLIENT_WORK}" height="22"/>')
        else:
            cls = "wait" if dashed else "pk"
            out.append(f'<line class="{cls} {kind}" x1="20" y1="{yy}" x2="60" y2="{yy}"/>')
        out.append(f'<text x="72" y="{yy}">{label}</text>')
    return "\n".join(out)


def document(height, body, title, desc):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W_PX} {height}" width="{W_PX}" height="{height}" '
            f'role="img"><title>{title}</title><desc>{desc}</desc>\n{STYLE}\n{defs()}\n'
            f'<rect width="100%" height="100%" fill="{BACKGROUND}"/>\n{body}\n</svg>\n')


def server_grid(first, labels, work=WORK):
    return [(first + 50 * i, work, label) for i, label in enumerate(labels)]


def vanilla():
    """The same bounce, seen 3 or 4 ticks after landing, depending on two boundaries."""
    out = []
    y = 30

    # 1. The landing reaches the server 1 ms before a tick starts.
    p = Panel(y, "Landing arrives 1 ms before a server tick: tick L+3 sees the glide-off",
              server_grid(33, ("checks", "sends", "", "")), client_ticks(0, TICKS_L4, seen=3))
    land_at = 2 + ONE_WAY
    p.up("move", 2, land_at)
    p.server_wait("move", land_at, 33)
    flush = 83 + WORK
    p.down("reply", flush, flush + ONE_WAY)
    p.client_wait("reply", flush + ONE_WAY, 150)
    p.label(2, land_at, "landing")
    p.label(flush + ONE_WAY, flush, "glide-off")
    p.bracket(1, 33, 83 + WORK, "ends the glide; next tick sends the flag")
    out.append(p.svg())
    y += Panel.HEIGHT

    # 2. The same landing, 2 ms slower: it misses that tick.
    p = Panel(y, "The landing is 2 ms slower and misses that tick: L+4",
              server_grid(33, ("", "checks", "sends", "")), client_ticks(0, TICKS_L4, seen=4))
    land_at = 2 + ONE_WAY + 2
    p.up("move", 2, land_at)
    p.server_wait("move", land_at, 83)
    flush = 133 + WORK
    p.down("reply", flush, flush + ONE_WAY)
    p.client_wait("reply", flush + ONE_WAY, 200)
    p.label(2, land_at, "landing")
    p.label(flush + ONE_WAY, flush, "glide-off")
    p.bracket(1, land_at, 83, "waits a whole tick")
    out.append(p.svg())
    y += Panel.HEIGHT

    # 3. Another phase: the glide-off reaches the client 1 ms after a tick has drained its packets.
    p = Panel(y, "Another phase: the glide-off arrives 1 ms after tick L+3 drains its packets: L+4",
              server_grid(5, ("", "checks", "sends", ""), work=16), client_ticks(0, TICKS_L4, seen=4))
    land_at = 2 + ONE_WAY
    p.up("move", 2, land_at)
    p.server_wait("move", land_at, 55)
    flush = 105 + 16
    p.down("reply", flush, flush + ONE_WAY)
    p.client_wait("reply", flush + ONE_WAY, 200)
    p.label(2, land_at, "landing")
    p.label(flush + ONE_WAY, flush, "glide-off")
    p.note(1, 150, "a slower tick or packet: misses L+3")
    out.append(p.svg())
    y += Panel.HEIGHT

    out.append(legend(y - 10, [
        ("move", False, "move packet"),
        ("reply", False, "glide-off: the flags packet with the glide bit cleared"),
        ("move", True, "dashes: waiting for a server tick, or for the client's next tick"),
        ("seen", False, "the first client tick that sees the glide-off"),
    ]))
    return document(y + 90, "\n".join(out), "Vanilla glide-off timing",
                    "The same bounce is seen 3 or 4 ticks after landing: a landing that reaches the server "
                    "just before or just after a tick starts, or a glide-off that reaches the client just "
                    "before or just after a tick drains its packets.")


def plugin():
    out = []
    y = 30

    # 1. Probes.
    p = Panel(y, "Probing: each ping is labeled with the first client tick that saw it",
              [], client_ticks(0, ("L−1", "L", "L+1", "L+2")))
    for send, extra in ((6, 0), (15, 0), (27, 0), (41, 0), (63, 0), (77, 0), (10, 13)):
        arrive = send + ONE_WAY + extra
        tick = ("L", "L+1", "L+2")[int(-(-arrive // 50)) - 1]
        p.down("ping", send, arrive)
        p.parts.append(f'<text class="s c" x="{x(send)}" y="{p.s1 - 10 - (14 if extra else 0)}">{tick}{", slow" if extra else ""}</text>')
    p.edge(20, "edge for L")
    p.edge(70, "edge for L+1")

    out.append(p.svg())
    y += Panel.HEIGHT

    # 2. Holding the glide-off to a target tick.
    p = Panel(y, "Holding: the glide-off is released just after the edge of the tick before the target",
              server_grid(45, ("checks", "ready", "", "")), client_ticks(0, TICKS_L4, seen=4))
    land_at = 2 + ONE_WAY
    p.up("move", 2, land_at)
    p.server_wait("move", land_at, 45)
    ready = 95 + WORK
    release = 150 - ONE_WAY + 2
    p.server_wait("reply", ready, release)
    p.down("reply", release, release + ONE_WAY)
    p.client_wait("reply", release + ONE_WAY, 200)
    p.label(2, land_at, "landing")
    p.label(release + ONE_WAY, release, "glide-off")
    p.edge(150 - ONE_WAY, "")
    p.bracket(2, 150 - ONE_WAY, 200 - ONE_WAY, "a release here is seen by L+4, the target")
    p.bracket(1, ready, release, "held")
    p.bracket_below(release + ONE_WAY, 200, "room for a slow delivery")
    out.append(p.svg())
    y += Panel.HEIGHT

    # 3. Catching a perfect bounce.
    p = Panel(y, "A perfect bounce: vanilla sees only the jump; the plugin ends the glide in the same tick",
              server_grid(33, ("", "ends glide", "sends", "")), client_ticks(0, TICKS_L4, seen=4))
    land_sent, jump_sent = 6, 50     # the landing's frame ran 6 ms late, the jump's on time
    p.up("move", land_sent, land_sent + ONE_WAY)
    p.server_wait("move", land_sent + ONE_WAY, 83)
    p.up("move", jump_sent, jump_sent + ONE_WAY)
    p.server_wait("move", jump_sent + ONE_WAY, 83)
    p.label(land_sent, land_sent + ONE_WAY, "landing")
    p.label(jump_sent, jump_sent + ONE_WAY, "jump")
    p.bracket(1, land_sent + ONE_WAY, 83, "both handled before the same tick")
    flush = 133 + WORK
    p.down("reply", flush, flush + ONE_WAY)
    p.client_wait("reply", flush + ONE_WAY, 200)
    p.label(flush + ONE_WAY, flush, "glide-off")
    out.append(p.svg())
    y += Panel.HEIGHT

    out.append(legend(y - 10, [
        ("move", False, "move packet"),
        ("ping", False, "probe ping; the client answers it from the first tick that sees it"),
        ("reply", False, "glide-off"),
        ("move", True, "dashes: waiting, held, or queued"),
        ("seen", False, "the target tick, which sees the glide-off"),
    ]))
    return document(y + 110, "\n".join(out), "How the plugin times the glide-off",
                    "Probing finds the edge: the latest send time a client tick sees. A held glide-off is "
                    "released just after the edge of the tick before the target. A perfect bounce's glide "
                    "is ended where vanilla's check would have ended it.")


if __name__ == "__main__":
    here = Path(__file__).parent
    (here / "vanilla.svg").write_text(vanilla())
    (here / "plugin.svg").write_text(plugin())
