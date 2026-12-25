"""値の検査に使う小さな部品。問題は issues に {path, message} で加える。"""

import math
import re

COLOR = re.compile(r"#[0-9A-Fa-f]{6}")
NAME_LIMIT = 64


def problem(issues, path, message):
	issues.append({"path": path, "message": message})


def is_number(value):
	return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def is_integer(value):
	return isinstance(value, int) and not isinstance(value, bool)


def tidy(value, digits=6):
	"""必要な桁だけの数値にする。180.0 は 180 になる。"""
	value = round(value, digits)
	return int(value) if value == int(value) else value


def on_step(value, digits):
	"""小数点以下が digits 桁に収まるか。"""
	return abs(value - round(value, digits)) < 1e-9


def keys(value, path, required, optional, issues):
	"""オブジェクトの項目に過不足がないかを調べる。中を調べてよければ True。"""
	if not isinstance(value, dict):
		problem(issues, path, "オブジェクトで書いてください")
		return False
	head = f"{path}." if path else ""
	for k in value:
		if k not in required and k not in optional:
			problem(issues, head + str(k), "知らない項目です")
	missing = [k for k in required if k not in value]
	for k in missing:
		problem(issues, head + k, "必要な項目がありません")
	return not missing


def number(value, path, low, high, issues, digits=None):
	if not is_number(value) or not low <= value <= high:
		problem(issues, path, f"{low}～{high} の数値にしてください")
	elif digits is not None and not on_step(value, digits):
		problem(issues, path, f"{10 ** -digits:g} 刻みにしてください")
	else:
		return True
	return False


def name(value, path, issues):
	"""識別名など、人が付ける名前。"""
	if not isinstance(value, str) or not 1 <= len(value) <= NAME_LIMIT or value != value.strip() or re.search(r"[\x00-\x1f/\\]", value):
		problem(issues, path, f"1～{NAME_LIMIT} 文字の名前にしてください。前後の空白、改行、/、\\ は使えません")
		return False
	return True
