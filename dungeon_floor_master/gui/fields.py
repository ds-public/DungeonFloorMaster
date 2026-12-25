"""ホイールで誤って変わらない入力欄。"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QDoubleSpinBox, QSpinBox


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
