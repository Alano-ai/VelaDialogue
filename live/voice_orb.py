"""Procedural glass and flowing light, drawn at the display's native DPI."""
from math import sin, cos
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QLinearGradient, QPainter, QPainterPath,
                           QPen, QRadialGradient)

# Depth, body, ribbon, light, reflected colour.
PALETTES = {
    "loading": ("172440", "516288", "869cca", "e2f4ff", "abb9e2"),
    "idle":    ("12194b", "3446bb", "7591ff", "94efff", "e6b6ff"),
    "listen":  ("032a50", "005c9c", "00c8d5", "9fffe5", "68aaff"),
    "think":   ("331346", "a94171", "ff966f", "ffeac4", "ca76ff"),
    "speak":   ("290e63", "603ade", "ad7bff", "ffe7fe", "57eaff"),
    "error":   ("481833", "a52f55", "ff7455", "ffe2aa", "ff96a8"),
}


def color(hexcode, opacity=1.):
    c = QColor("#" + hexcode)
    c.setAlphaF(min(1., max(0., opacity)))
    return c


def wash(gradient, *stops):
    for step, shade, alpha in stops:
        gradient.setColorAt(step, color(shade, alpha))
    return gradient


def draw(p, size, t, state, energy, hover):
    dark, deep, mid, light, accent = PALETTES[state]
    p.setRenderHint(QPainter.Antialiasing)
    p.translate(size.width()/2, size.height()/2)
    unit = min(size.width(), size.height()) / 300
    p.scale(unit, unit)
    p.setPen(Qt.NoPen)
    breath = 1 + .014*sin(1.65*t) + .078*energy + .025*hover
    p.scale(breath, breath)
    center = QPointF(0, 0)
    p.setBrush(wash(QRadialGradient(center, 128),
                    (.62, dark, .35), (.76, mid, .28), (.84, mid, .09), (1, mid, 0)))
    p.drawEllipse(center, 128, 128)
    p.setBrush(wash(QRadialGradient(-36, -49, 162),
                    (0, light, 1), (.26, mid, 1), (.58, deep, 1),
                    (.82, dark, 1), (1, deep, 1)))
    p.drawEllipse(center, 100, 100)
    clip = QPainterPath()
    clip.addEllipse(center, 100, 100)
    p.setClipPath(clip)

    def glow(x, y, w, h, tint, opacity):
        p.save()
        p.translate(x, y)
        p.scale(w, h)
        p.setPen(Qt.NoPen)
        p.setBrush(wash(QRadialGradient(center, 1), (0, tint, opacity),
                        (.46, tint, .58*opacity), (1, tint, 0)))
        p.drawEllipse(center, 1, 1)
        p.restore()

    glow(58, -35+15*sin(t), 74, 97, dark, .94)
    glow(18+24*cos(t), 76, 104, 62, accent, .88)
    glow(-62, 28, 62, 78, light, .71)
    # Three silk surfaces. Each interpolated cubic is a contour on the same sheet.
    p.rotate(-16 + 9*sin(t*.57))
    for band, (shade, edge, angle) in enumerate(((accent, light, 56),
                                                  (mid, accent, -22),
                                                  (light, "ffffff", 4))):
        p.save()
        p.rotate(angle + 14*sin(t*.65+band*2))
        phase = t + 2.1*band
        height = 36 + 20*sin(phase*.86) + 30*energy
        offset = 11*cos(phase) - 8*band
        def curve(u):
            path = QPainterPath(QPointF(-108, offset+46*u))
            y = 4+offset+u*(18+10*sin(phase))
            slope = height*.68 + 16*u + 12*cos(phase)
            path.cubicTo(-64, offset+height+68*u, -27, y-slope, 14, y)
            path.cubicTo(55, y+slope, 78, 24-height+48*u, 112, -32+58*u)
            return path
        fill = curve(-1)
        fill.connectPath(curve(1).toReversed())
        fill.closeSubpath()
        p.fillPath(fill, wash(QLinearGradient(0, -70, 0, 70),
                              (0, dark, 0), (.32, shade, .12), (.63, shade, .46), (1, mid, 0)))
        grad = wash(QLinearGradient(-102, 0, 102, 0), (0, shade, .04), (.21, shade, .74),
                    (.49, edge, 1), (.75, shade, .88), (1, edge, .18))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(grad, .52))
        for k in range(30):
            u = k / 29
            p.setOpacity(.09 + .54*u**3)
            p.drawPath(curve(1-2*u))
        p.setOpacity(.8)
        p.setPen(QPen(grad, 1.1))
        p.drawPath(curve(-1))
        p.restore()

    glow(9, 5 + 10*sin(t), 58, 29+24*energy, light, .48+energy*.38)
    glow(-33, -79, 42, 18, "ffffff", .43)
    glow(12, 87, 44, 9, light, .48)
    p.setPen(Qt.NoPen)
    p.setBrush(wash(QRadialGradient(center, 100), (.71, dark, 0), (.91, dark, .29),
                    (.965, mid, .3), (.991, light, .53), (1, "ffffff", .94)))
    p.drawEllipse(center, 100, 100)
    p.setBrush(Qt.NoBrush)
    for angle, span, width, opacity in ((66, 73, 1.4, .86), (218, 37, .8, .66),
                                         (297, 54, 1.2, .85)):
        p.setPen(QPen(color("ffffff", opacity), width, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(QRectF(-98, -98, 196, 196), angle*16, span*16)
    if state in ("loading", "think"):
        p.setPen(QPen(color(light, .92), 2.5, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(QRectF(-92, -92, 184, 184), int(-t*140*16), 62*16)
