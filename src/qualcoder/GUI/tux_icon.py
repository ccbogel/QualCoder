import importlib.resources

from PyQt6 import QtCore, QtGui, QtSvg


def tux_icon(size: int = 18) -> QtGui.QIcon:
    """
    Process the Tux svg (embeded as base64 bytes) 
    to become an Icon used QualCoder
    """
    _tux_svg: bytes = (
        importlib.resources.files("qualcoder.assets.tux_icon")
        .joinpath("icon_tux_monochrome.svg")
        .read_bytes()
    )
    renderer = QtSvg.QSvgRenderer(_tux_svg)
    if not renderer.isValid():
        return QtGui.QIcon()

    src: QtCore.QSize = renderer.defaultSize()
    if src.isEmpty() or src.width() <= 0 or src.height() <= 0:
        src = QtCore.QSize(size, size)

    # Fit preserving aspect ratio, centered in size×size
    scale: float = min(size / src.width(), size / src.height())
    w: int = max(1, round(src.width() * scale))
    h: int = max(1, round(src.height() * scale))
    x: float = (size - w) / 2.0
    y: float = (size - h) / 2.0
    target = QtCore.QRectF(x, y, w, h)

    icon = QtGui.QIcon()
    for dpr in (1, 2, 3):
        px = size * dpr
        pm = QtGui.QPixmap(px, px)
        pm.fill(QtCore.Qt.GlobalColor.transparent)
        p = QtGui.QPainter(pm)
        p.scale(dpr, dpr)         # draw in logical (size×size) coords
        renderer.render(p, target)
        p.end()
        pm.setDevicePixelRatio(dpr)
        icon.addPixmap(pm)
    return icon