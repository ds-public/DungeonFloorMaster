"""プロジェクトを選ぶ画面のメニューの絵。24×24 の座標で描き、画面の拡大率に合わせた寸法を用意する。"""

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QPolygonF

SIDE = 20    # 100% 表示での寸法
ACCENT = "#2FB5A0"


def points(*pairs):
	return QPolygonF([QPointF(x, y) for x, y in pairs])


def folder(p, line):
	p.drawPolygon(points((3, 19), (3, 5), (9, 5), (11, 8), (21, 8), (21, 19)))
	p.setBrush(QColor(ACCENT))
	p.drawRect(QRectF(3, 11, 18, 8))


def pen(p, line):
	p.translate(12, 12)
	p.rotate(45)
	p.setBrush(QColor(ACCENT))
	p.drawRect(QRectF(-3, -7, 6, 12))
	p.setBrush(line)
	p.drawRect(QRectF(-3, -11, 6, 4))
	p.drawPolygon(points((-3, 5), (3, 5), (0, 11)))


def trash(p, line):
	p.drawPolygon(points((5.5, 7), (18.5, 7), (17, 21), (7, 21)))
	p.drawLine(QPointF(3.5, 7), QPointF(20.5, 7))
	p.drawPolyline(points((9, 7), (9, 3.5), (15, 3.5), (15, 7)))
	for x in (10, 14):
		p.drawLine(QPointF(x, 11), QPointF(x, 17))


def menu_icon(draw, line, chosen=None):
	"""line は線の色。chosen は、項目を指している間の線の色で、省くと line と同じにする。"""
	icon = QIcon()
	for mode, tint in ((QIcon.Mode.Normal, line), (QIcon.Mode.Active, chosen or line)):
		for scale in (1, 1.25, 1.5, 2, 3):
			side = round(SIDE * scale)
			image = QPixmap(side, side)
			image.fill(Qt.GlobalColor.transparent)
			painter = QPainter(image)
			painter.setRenderHint(QPainter.RenderHint.Antialiasing)
			painter.scale(side / 24, side / 24)
			painter.setPen(QPen(QColor(tint), 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
			draw(painter, QColor(tint))
			painter.end()
			icon.addPixmap(image, mode)
	return icon
