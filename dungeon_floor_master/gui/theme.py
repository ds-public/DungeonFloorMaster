"""明るい配色と暗い配色の切り替え。チェックボックスは、枠が見分けやすいように描き直す。"""

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPalette, QPen, QTextCharFormat, QTextLayout, QTextOption
from PySide6.QtWidgets import QApplication, QProxyStyle, QStyle, QStyledItemDelegate, QStyleOptionViewItem

DEFAULT = "dark"
SCHEMES = {"light": Qt.ColorScheme.Light, "dark": Qt.ColorScheme.Dark}
PALETTES = {
	"dark": {"Window": "#26282C", "WindowText": "#DCDCDC", "Base": "#1B1D20", "AlternateBase": "#24262A", "Text": "#DCDCDC", "Button": "#34373C", "ButtonText": "#DCDCDC", "ToolTipBase": "#34373C", "ToolTipText": "#DCDCDC", "Highlight": "#3C6EA5", "HighlightedText": "#FFFFFF", "PlaceholderText": "#808080"},
	"light": {"Window": "#F0F1F3", "WindowText": "#202226", "Base": "#FFFFFF", "AlternateBase": "#F6F7F9", "Text": "#202226", "Button": "#E4E6EA", "ButtonText": "#202226", "ToolTipBase": "#FFFFFF", "ToolTipText": "#202226", "Highlight": "#2F6FB5", "HighlightedText": "#FFFFFF", "PlaceholderText": "#8A8F98"},
}
# off は使えない部品の文字、dim は対象でない項目、full は最大数に達した数、frame はチェックボックスの枠、ruler は地図の目盛りの地
COLORS = {
	"dark": {"off": "#777777", "dim": "#808080", "weak": "#A0A0A0", "notice": "#FFCD6E", "bad": "#FF8A70", "full": "#FF5050", "good": "#9CD08F", "frame": "#F2F2F2", "ruler": "#1B1D20", "scale": "#DCDCDC"},
	"light": {"off": "#A0A4AB", "dim": "#8A8F98", "weak": "#5F656E", "notice": "#8A5A00", "bad": "#B3261E", "full": "#D01010", "good": "#2E6B2A", "frame": "#4A4F57", "ruler": "#ECEDEF", "scale": "#30343A"},
}
_now = DEFAULT


def current():
	return _now


def color(name):
	return COLORS[_now][name]


def apply(name):
	"""配色を変える。知らない名前は、既定の配色とする。"""
	global _now
	_now = name if name in PALETTES else DEFAULT
	app = QApplication.instance()
	# 窓の枠と標準の画面も、同じ明暗に揃える
	app.styleHints().setColorScheme(SCHEMES[_now])
	palette = QPalette()
	for role, value in PALETTES[_now].items():
		palette.setColor(getattr(QPalette.ColorRole, role), QColor(value))
	for role in ("WindowText", "Text", "ButtonText"):
		palette.setColor(QPalette.ColorGroup.Disabled, getattr(QPalette.ColorRole, role), QColor(color("off")))
	app.setPalette(palette)
	for widget in app.allWidgets():
		if widget.property("themeStyle"):
			_restyle(widget)


def paint(widget, style):
	"""配色に合わせて変わるスタイルを付ける。style の {weak} などを、今の配色の色に置き換える。"""
	widget.setProperty("themeStyle", style)
	_restyle(widget)


def _restyle(widget):
	widget.setStyleSheet(widget.property("themeStyle").format(**COLORS[_now]))


# 地図とプレビューに重ねるボタン。{} は、選んであるときの背景と文字の色
OVERLAY = "QPushButton {{ background: rgba(38, 40, 44, 215); color: #DCDCDC; border: 1px solid #5A5E66; padding: 4px 9px; }} QPushButton:checked {{ background: {}; color: {}; font-weight: bold; }} QPushButton:disabled {{ color: #6E7278; }}"


PLAIN = Qt.ItemDataRole.UserRole + 1		# 文の先頭から、普通の色で描く文字数。ないときは、すべてを普通の色で描く


class Dimmer(QStyledItemDelegate):
	"""一覧の項目で、文の途中から後を灰色にする。"""

	def paint(self, painter, option, index):
		plain = index.data(PLAIN)
		if plain is None:
			super().paint(painter, option, index)
			return
		option = QStyleOptionViewItem(option)
		self.initStyleOption(option, index)
		widget = option.widget
		style = widget.style()
		rect = style.subElementRect(QStyle.SubElement.SE_ItemViewItemText, option, widget)
		gap = style.pixelMetric(QStyle.PixelMetric.PM_FocusFrameHMargin, option, widget) + 1
		# 行の組み方を標準と揃えるため、1 つの文として組み、色だけを途中で変える
		layout, wrap = QTextLayout(option.text, option.font), QTextOption()
		wrap.setWrapMode(QTextOption.WrapMode.WordWrap if option.features & QStyleOptionViewItem.ViewItemFeature.WrapText else QTextOption.WrapMode.ManualWrap)
		layout.setTextOption(wrap)
		layout.beginLayout()
		height = 0
		while (line := layout.createLine()).isValid():
			line.setLineWidth(rect.width() - gap * 2)
			line.setPosition(QPointF(0, height))
			height += line.height()
		layout.endLayout()
		# 地と縮小画像は、標準の描き方に任せる
		option.text = ""
		style.drawControl(QStyle.ControlElement.CE_ItemViewItem, option, painter, widget)
		chosen = bool(option.state & QStyle.StateFlag.State_Selected)
		main = option.palette.color(QPalette.ColorRole.HighlightedText if chosen else QPalette.ColorRole.Text)
		pale = QColor(main) if chosen else QColor(color("dim"))
		if chosen:
			pale.setAlpha(170)
		form, rest = QTextCharFormat(), QTextLayout.FormatRange()
		form.setForeground(pale)
		rest.start, rest.length = plain, len(layout.text()) - plain
		rest.format = form
		painter.save()
		painter.setPen(main)
		layout.draw(painter, QPointF(rect.x() + gap, rect.y() + max(0, (rect.height() - int(height)) // 2)), [rest])
		painter.restore()


class Style(QProxyStyle):
	"""Fusion を元に、チェックボックスだけを描き直す。"""

	def __init__(self):
		super().__init__("Fusion")

	def drawPrimitive(self, element, option, painter, widget=None):
		if element in (QStyle.PrimitiveElement.PE_IndicatorCheckBox, QStyle.PrimitiveElement.PE_IndicatorItemViewItemCheck):
			check_box(painter, QRectF(option.rect), option.state, option.palette)
		else:
			super().drawPrimitive(element, option, painter, widget)


def check_box(painter, rect, state, palette):
	flag = QStyle.StateFlag
	enabled, on = bool(state & flag.State_Enabled), bool(state & (flag.State_On | flag.State_NoChange))
	side = min(rect.width(), rect.height()) - 1
	# 枠の線が 2 画素にまたがって薄くならないよう、画素に揃える
	box = QRectF(int(rect.center().x() - side / 2), int(rect.center().y() - side / 2), int(side), int(side))
	frame = QColor(color("frame" if enabled else "off"))
	accent = palette.color(QPalette.ColorGroup.Active, QPalette.ColorRole.Highlight)
	fill = palette.color(QPalette.ColorRole.Base)
	if on and enabled:
		fill = accent
	elif enabled and state & flag.State_MouseOver:
		fill = palette.color(QPalette.ColorRole.Button)
	painter.save()
	painter.setRenderHint(QPainter.RenderHint.Antialiasing)
	painter.setPen(QPen(frame, 1.3))
	painter.setBrush(fill)
	painter.drawRoundedRect(box.adjusted(.5, .5, -.5, -.5), 2.5, 2.5)
	if on:
		painter.setPen(QPen(QColor("white") if enabled else frame, max(1.6, side / 7), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
		spots = ((.25, .5), (.75, .5)) if state & flag.State_NoChange else ((.25, .52), (.43, .7), (.76, .32))
		painter.drawPolyline([QPointF(box.x() + a * side, box.y() + b * side) for a, b in spots])
	painter.restore()
