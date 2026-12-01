"""Draw the app icon and write assets/icon.png + assets/icon.icns (macOS)."""
import os, shutil, subprocess, sys
from PyQt5.QtCore import Qt, QRectF
from PyQt5.QtGui import QColor, QGuiApplication, QImage, QPainter, QPainterPath, QPen

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets")


def draw(size):
    """A document of log lines with a download arrow over it."""
    img = QImage(size, size, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    s = size / 1024

    bg = QPainterPath()
    bg.addRoundedRect(QRectF(100 * s, 100 * s, 824 * s, 824 * s), 185 * s, 185 * s)
    p.fillPath(bg, QColor("#33557A"))

    # the page
    page = QPainterPath()
    page.addRoundedRect(QRectF(300 * s, 250 * s, 424 * s, 440 * s), 36 * s, 36 * s)
    p.fillPath(page, QColor("#F7F5EF"))

    # lines of a log, the last one short like a truncated entry
    p.setPen(Qt.NoPen)
    for i, width in enumerate((268, 230, 268, 186)):
        p.setBrush(QColor("#2F6DA8" if i == 0 else "#A9B6C6"))
        p.drawRoundedRect(QRectF(366 * s, (330 + i * 72) * s, width * s, 34 * s), 17 * s, 17 * s)

    # the arrow coming down into the page
    pen = QPen(QColor("#55AE9C"), 60 * s)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    p.drawLine(int(512 * s), int(600 * s), int(512 * s), int(790 * s))
    arrow = QPainterPath()
    arrow.moveTo(412 * s, 700 * s)
    arrow.lineTo(512 * s, 800 * s)
    arrow.lineTo(612 * s, 700 * s)
    p.drawPath(arrow)
    p.end()
    return img


if __name__ == "__main__":
    app = QGuiApplication(sys.argv)
    os.makedirs(ROOT, exist_ok=True)
    draw(1024).save(os.path.join(ROOT, "icon.png"))
    if sys.platform == "darwin":
        iconset = os.path.join(ROOT, "icon.iconset")
        os.makedirs(iconset, exist_ok=True)
        for n in (16, 32, 128, 256, 512):
            draw(n).save(os.path.join(iconset, f"icon_{n}x{n}.png"))
            draw(n * 2).save(os.path.join(iconset, f"icon_{n}x{n}@2x.png"))
        subprocess.run(["iconutil", "-c", "icns", iconset,
                        "-o", os.path.join(ROOT, "icon.icns")], check=True)
        shutil.rmtree(iconset)
    print("wrote icon to", os.path.abspath(ROOT))
