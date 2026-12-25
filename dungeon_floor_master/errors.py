"""利用者と AI に返すエラー。"""


class ToolError(Exception):
	"""code は処理の分岐に使う固定の名前、message は人に見せる説明。"""

	def __init__(self, code, message, target=None, issues=None):
		super().__init__(message)
		self.code, self.message, self.target = code, message, target
		self.issues = issues or []

	def to_json(self):
		out = {"code": self.code, "message": self.message}
		if self.target:
			out["target"] = self.target
		if self.issues:
			out["issues"] = self.issues
		return out
