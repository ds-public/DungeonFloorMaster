"""プロジェクトの管理ファイル。名前、説明、最後に保存した日時を、プロジェクトのフォルダの直下に置く。

なくてもプロジェクトは使える。以前の版で作ったプロジェクトでは、次に保存したときに作る。
手順の参考: SpriteMaster sprite_master/adapters/workspace.py
"""

import datetime

from ..errors import ToolError
from ..floor import fields
from . import jsonio

SUFFIX = ".dfm.json"
HEAD = {"type": "dungeonFloorAbout", "formatVersion": 1}
MEMO_LIMIT, TIME = 1000, "%Y-%m-%dT%H:%M:%SZ"


def path(root):
	"""使う管理ファイル。フォルダの名前を変えても使えるよう、1 つだけなら、フォルダと名前が違っていてもよい。"""
	found = [p for p in root.glob("*" + SUFFIX) if p.is_file()]
	own = root / (root.name + SUFFIX)
	same = [p for p in found if p.name.casefold() == own.name.casefold()]
	if same or len(found) == 1:
		return (same or found)[0]
	if found:
		raise ToolError("about_duplicate", f"プロジェクトの管理ファイルが複数あります。{own.name} だけを残してください", str(root))
	return own


def check(value, label):
	issues = []
	if fields.keys(value, "", tuple(HEAD), ("name", "memo", "savedAt"), issues):
		if {k: value[k] for k in HEAD} != HEAD:
			fields.problem(issues, "type", f"type は {HEAD['type']}、formatVersion は {HEAD['formatVersion']} にしてください")
		if "name" in value:
			fields.name(value["name"], "name", issues)
		if not isinstance(value.get("memo", ""), str) or len(value.get("memo", "")) > MEMO_LIMIT:
			fields.problem(issues, "memo", f"{MEMO_LIMIT} 文字までの文字列にしてください")
		if "savedAt" in value:
			try:
				datetime.datetime.strptime(value["savedAt"], TIME)
			except (TypeError, ValueError):
				fields.problem(issues, "savedAt", "2026-12-26T03:00:00Z の形の日時にしてください")
	if issues:
		raise ToolError("format_invalid", f"プロジェクトの管理ファイルに誤りがあります: {issues[0]['message']}", label, issues)
	return {k: v for k, v in value.items() if k not in HEAD}


def read(root):
	"""name、memo、savedAt のうち、あるもの。管理ファイルがなければ空。"""
	place = path(root)
	return check(jsonio.load(place, place.name), place.name) if place.is_file() else {}


def saved(root, other):
	"""最後に保存した日時。記録がなければ、other の更新日時。"""
	text = read(root).get("savedAt")
	at = datetime.datetime.strptime(text, TIME).replace(tzinfo=datetime.UTC) if text else datetime.datetime.fromtimestamp(other.stat().st_mtime, datetime.UTC)
	return at.astimezone()


def stamped(root, changes):
	"""今の内容に changes と保存した日時を加えた、{パス: 内容}。空の値は、項目ごと除く。"""
	values = {**read(root), **changes, "savedAt": f"{datetime.datetime.now(datetime.UTC):{TIME}}"}
	value = {**HEAD, **{k: values[k] for k in ("name", "memo", "savedAt") if values.get(k)}}
	place = path(root)
	check(value, place.name)
	return {place: jsonio.dumps(value).encode("utf-8")}
