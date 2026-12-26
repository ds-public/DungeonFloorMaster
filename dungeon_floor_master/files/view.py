"""人間が見ている場所。画面が保存し、コマンドが読む。個人用の状態で、マップデータには含めない。"""

from dungeon_kit import daytime

from ..errors import ToolError
from ..floor import fields, model
from . import STATE, jsonio

TYPE, VERSION = "dungeonFloorView", 1


def path(root):
	return root / STATE / "view.json"


def write(root, floor, cell, facing="north", pitch=0, distance=None, opened=(), selected=None, clock=daytime.DEFAULT):
	"""floor はファイル名、selected は選択中の範囲 [X, Y, 幅, 高さ]、clock はプレビューの時間帯。opened は、扉を開けたグリッドと向き。"""
	value = {"type": TYPE, "formatVersion": VERSION, "floor": floor, "cell": list(cell), "facing": facing, "pitch": pitch, "distance": distance, "openDoors": [list(d) for d in sorted(opened)], "selected": selected, "clock": clock}
	jsonio.commit({path(root): jsonio.dumps(value).encode("utf-8")})


def _valid(project, value):
	if value["type"] != TYPE or value["formatVersion"] != VERSION or value["facing"] not in model.WALLS or value["floor"] not in project.settings["floors"]:
		return False
	if not fields.is_number(value["pitch"]) or abs(value["pitch"]) > 89 or not (value["distance"] is None or fields.is_number(value["distance"])):
		return False
	floor = project.load(value["floor"])
	return len(value["cell"]) == 2 and all(fields.is_integer(v) for v in value["cell"]) and floor.inside(*value["cell"]) and all(len(d) == 3 and floor.inside(*d[:2]) and d[2] in model.WALLS for d in value["openDoors"]) and "selected" in value and value.get("clock", daytime.DEFAULT) in daytime.TIMES


def read(project):
	"""フロアの中を指す、正しい記録だけを返す。"""
	missing = ToolError("view_missing", "人間が見ている場所の記録がないか、読めません。画面を開くと記録されます")
	try:
		value = jsonio.load(path(project.root))
		if not _valid(project, value):
			raise missing
	except (ToolError, KeyError, TypeError) as e:
		raise missing from e
	return {"clock": daytime.DEFAULT, **value, "openDoors": [tuple(d) for d in value["openDoors"]]}
