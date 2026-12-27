"""ホイールで誤って変わらない入力欄と、複数行の入力欄。"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QComboBox, QDoubleSpinBox, QPlainTextEdit, QSpinBox


class Calm:
	"""フォーカスがある間だけ、ホイールで値を変える。ないときは、外側の領域のスクロールに回す。"""

	def __init__(self, *args, **options):
		super().__init__(*args, **options)
		# 既定のままだと、ホイールを回しただけでフォーカスが移る
		self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

	def wheelEvent(self, event):
		if self.hasFocus():
			super().wheelEvent(event)
		else:
			event.ignore()


class Whole(Calm, QSpinBox):
	pass


class Decimal(Calm, QDoubleSpinBox):
	pass


class Choice(Calm, QComboBox):
	pass


class Lines(QPlainTextEdit):
	"""複数行の文。Enter は改行とし、ほかへ移ったときに決める。limit を超える分は入らない。"""

	editingFinished = Signal()

	def __init__(self, limit, **options):
		super().__init__(tabChangesFocus=True, **options)
		self.limit = limit
		self.textChanged.connect(self._cut)

	def _cut(self):
		over = len(self.toPlainText()) - self.limit
		if over > 0:
			# 入力した位置の手前を削り、元からあった文を残す
			cursor = self.textCursor()
			for _ in range(min(over, cursor.position())):
				cursor.deletePreviousChar()

	def focusOutEvent(self, event):
		super().focusOutEvent(event)
		# 右クリックのメニューを開いただけなら、まだ入力の途中とみなす
		if event.reason() != Qt.FocusReason.PopupFocusReason:
			self.editingFinished.emit()
