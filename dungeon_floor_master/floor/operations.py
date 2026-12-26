"""フロアを変える操作の一覧。コマンド、apply、画面は、どれもここを通る。

操作ごとに、項目の型と説明を 1 か所で決め、コマンドの引数、JSON の検査、capabilities に使う。
"""

import json
import re

from ..errors import ToolError
from . import cells, edit, family, fields, model, region, textmap

PLACE_NAMES = {**{p: p for p in model.PLACES}, **{p.removeprefix("pillar"): p for p in model.PILLARS}}


class Type:
	"""項目の型。text はコマンドの文字列の読み方、valid は JSON の値の検査。"""

	def __init__(self, label, text, valid):
		self.label, self.text, self.valid = label, text, valid


def _bad(text, label):
	raise ToolError("arguments", f"{label} の形で指定してください: {text}")


def _integers(count, label):
	def text(value):
		if not re.fullmatch(r"-?\d+(,-?\d+){%d}" % (count - 1), value):
			_bad(value, label)
		return [int(v) for v in value.split(",")]
	return Type(label, text, lambda v: isinstance(v, list) and len(v) == count and all(map(fields.is_integer, v)))


def _place(value):
	m = re.fullmatch(r"(\d+),(\d+),(\w+)", value)
	if not m or m[3] not in PLACE_NAMES:
		_bad(value, "X,Y,場所")
	return [int(m[1]), int(m[2]), PLACE_NAMES[m[3]]]


def _is_place(value):
	return isinstance(value, list) and len(value) == 3 and all(map(fields.is_integer, value[:2])) and value[2] in model.PLACES


def _number(value):
	try:
		out = json.loads(value)
	except ValueError:
		out = None
	return out if fields.is_number(out) else _bad(value, "数値")


def _integer(value):
	return int(value, 16) if re.fullmatch(r"[A-Fa-f]", value) else int(value) if re.fullmatch(r"-?\d{1,10}", value) else _bad(value, "整数")


def _vector(value):
	parts = value.split(",")
	return [_number(v) for v in parts] if len(parts) == 3 else _bad(value, "X,Y,Z")


def _weights(value):
	out = {}
	for item in value.split(","):
		k, _, v = item.partition(":")
		out[str(_integer(k))] = _number(v or "1")
	return out


def _pair(value):
	parts = value.split(",")
	return [_number(v) for v in parts] if len(parts) == 2 else _bad(value, "小,大")


def _object(value):
	"""値は JSON として読み、読めなければ文字列とする。"""
	key, sign, text = value.partition("=")
	if not sign or not key:
		_bad(value, "名前=値")
	try:
		found = json.loads(text)
	except ValueError:
		found = text
	return {key: found if isinstance(found, (bool, int, float, str)) else text}


RECT = _integers(4, "X,Y,幅,高さ")
CELL = _integers(2, "X,Y")
INTEGER = Type("整数", _integer, fields.is_integer)
NUMBER = Type("数値", _number, fields.is_number)
VECTOR = Type("X,Y,Z", _vector, lambda v: isinstance(v, list) and len(v) == 3 and all(map(fields.is_number, v)))
TEXT = Type("文字列", str, lambda v: isinstance(v, str))
KIND = Type("|".join(model.SLOTS), lambda v: v if v in model.SLOTS else _bad(v, "、".join(model.SLOTS) + " のどれか"), lambda v: v in tuple(model.SLOTS))
SWITCH = Type("on|off", lambda v: {"on": True, "off": False}[v] if v in ("on", "off") else _bad(v, "on か off"), lambda v: isinstance(v, bool))
FLAG = Type("指定の有無", None, lambda v: isinstance(v, bool))
PLACE = Type("X,Y,場所", _place, _is_place)
PLACES = Type("X,Y,場所 …", _place, lambda v: isinstance(v, list) and all(map(_is_place, v)))
TEXTS = Type("文字列 …", str, lambda v: isinstance(v, list) and all(isinstance(i, str) for i in v))
WEIGHTS = Type("番号:割合,…", _weights, lambda v: isinstance(v, dict))
NAMES = Type("セット名/テクスチャ名,…", lambda v: v.split(","), lambda v: isinstance(v, list) and all(isinstance(i, str) for i in v))
PAIR = Type("小,大", _pair, lambda v: isinstance(v, list) and len(v) == 2 and all(map(fields.is_number, v)))
OBJECT = Type("名前=値 …", _object, lambda v: isinstance(v, dict))


class Param:
	"""positional は、コマンドで名前を付けずに書く項目。many は繰り返せる項目。"""

	def __init__(self, name, type, help="", required=False, positional=False, default=None):
		self.name, self.type, self.help = name, type, help
		self.required, self.positional, self.default = required, positional, default
		self.many = type in (PLACES, TEXTS, OBJECT)


class Operation:
	"""walls が真なら、壁に付いた置物の位置が合わなくなるかを調べる。fills が真なら、置物の数が最大数を超えないかを調べる。"""

	def __init__(self, text, run, *params, walls=False, fills=False, command=True):
		self.text, self.run, self.walls, self.fills, self.command = text, run, walls, fills, command
		self.params = [*params, Param("fitProps", FLAG, "壁に付いた置物の位置も合わせる")] if walls else list(params)


def _mix(kind):
	return lambda floor, parts, **k: cells.mix(floor, parts, kind, k["rect"], k["from"], k["to"], k.get("seed"))


def _surface(kind):
	return lambda floor, parts, **k: cells.surface(floor, parts, kind, **k)


def _slot_set(floor, parts, kind, number, part, door=None, animation=None):
	return edit.set_slot(floor, kind, number, {"part": part, **({"door": door} if door else {}), **({} if animation is None else {"animation": animation})})


def _swap_environment(floor, parts, a, b):
	edit.swap_environment(floor, a, b, parts.presets)
	return {}


def _plain(action):
	"""edit の関数を、結果が辞書でない場合も同じ形で呼ぶ。"""
	def run(floor, parts, **k):
		out = action(floor, **k)
		return out if isinstance(out, dict) else {} if out is None else {"index": out}
	return run


rect = Param("rect", RECT, "範囲", required=True)
seed = Param("seed", INTEGER, "乱数の種。同じ値なら同じ結果になる")
MIX = (rect, Param("from", INTEGER, "置き換える番号", required=True), Param("to", WEIGHTS, "番号ごとの割合。例: 1:3,4:1", required=True), seed)
SURFACE = (rect, Param("slot", INTEGER, "番号。0 でなくす"), Param("turn", INTEGER, "右回りの回転。0～3"))
PROP = (Param("parent", INTEGER, "親にする置物の id"), Param("mount", TEXT, "親のパーツの、取り付け位置の名前。省略時は親の原点"), Param("offset", VECTOR, "アンカーからのずれ（m）。親を持つものは、親から見た 右,上,前"), Param("axis", TEXT, "壁に付けた置物を回す軸。x は壁に沿った水平、y は上下、z は壁の法線。変えると、始めの向きに戻る"), Param("rotation", NUMBER, "回転（度）。x と z では、グリッドの内側を向いた姿勢を 0 とする"), Param("scale", NUMBER, "縮尺"), Param("animation", TEXT, "再生するアニメーション。空の文字列なら再生しない"))
at = Param("at", CELL, "グリッド", required=True, positional=True)
# 置物の指し方。グリッドと何番目か、または id
WHICH = (Param("at", CELL, "グリッド", positional=True), Param("id", INTEGER, "置物の id。グリッドの代わりに指定する"))

OPERATIONS = {
	"cell": Operation("使うグリッド、使わないグリッドの切り替え", cells.cell, rect, Param("use", SWITCH, "使うかどうか", required=True), Param("wall", INTEGER, "使わないグリッドとの境界に置く壁", default=1)),
	"wall": Operation("壁、扉、アーチの変更。既定では両側に置く", cells.wall, Param("faces", PLACES, "面。例: 3,4,north", positional=True), Param("around", RECT, "範囲の周りをまとめて指定する"), Param("slot", INTEGER, "番号。0 で消す", required=True), Param("oneSide", FLAG, "指定した面だけを変える"), walls=True),
	"wall mix": Operation("壁を、割合に従って混ぜる", _mix("wall"), *MIX, walls=True),
	"ground": Operation("床の変更。0 で穴になる", _surface("floor"), *SURFACE),
	"ground mix": Operation("床を、割合に従って混ぜる", _mix("floor"), *MIX),
	"ceiling": Operation("天井の変更。0 で吹き抜けになる", _surface("ceiling"), *SURFACE),
	"ceiling mix": Operation("天井を、割合に従って混ぜる", _mix("ceiling"), *MIX),
	"zone": Operation("環境ゾーンの番号の変更", cells.zone, rect, Param("set", INTEGER, "環境ゾーンの番号", required=True)),
	"pillar": Operation("柱の変更。既定では角を囲むグリッドのすべてに置く", cells.pillar, Param("corner", CELL, "角。0,0 がフロアの南西の角", positional=True), Param("slot", INTEGER, "番号。0 で消す", required=True), Param("oneSide", PLACE, "1 か所だけを変える。例: 3,4,NE")),
	"pillar auto": Operation("必要な角に柱を置く", cells.pillar_auto, Param("rect", RECT, "範囲。省略時は全体"), Param("slot", INTEGER, "番号", required=True), Param("ratio", NUMBER, "壁に接するほかの角にも混ぜる割合。0～1", default=0), seed),
	"prop add": Operation("置物を置く。壁では、表面に接する位置に、部屋の内側を向けて置く", cells.prop_add, Param("at", CELL, "グリッド。parent を指定するときは省く", positional=True), Param("slot", INTEGER, "番号", required=True), Param("anchor", TEXT, "基準の位置。省略時は floor"), *PROP, fills=True),
	"prop set": Operation("置物の変更", cells.prop_set, *WHICH, Param("index", INTEGER, "グリッドの中で何番目か", default=0), Param("to", CELL, "移動先のグリッド"), Param("slot", INTEGER, "番号"), Param("anchor", TEXT, "基準の位置"), *PROP, Param("keep", FLAG, "今の位置のまま、親を変える"), Param("unset", TEXTS, "animation か mount を取り除く"), fills=True),
	"prop copy": Operation("置物の複製。付いている子も一緒に複製し、親があれば、同じ親に付ける", cells.prop_copy, *WHICH, Param("index", INTEGER, "グリッドの中で何番目か", default=0), Param("to", CELL, "複製を置くグリッド。省略時は同じグリッド"), Param("offset", VECTOR, "複製の、アンカーからのずれ（m）。省略時は元と同じ"), Param("rotation", NUMBER, "複製の回転（度）。省略時は元と同じ")),
	"prop detach": Operation("今の位置のまま、置物を親から切り離す", cells.prop_detach, *WHICH, Param("index", INTEGER, "グリッドの中で何番目か", default=0)),
	"prop remove": Operation("置物を取り除く。付いている子も一緒に取り除く", cells.prop_remove, *WHICH, Param("index", INTEGER, "グリッドの中で何番目か"), Param("all", FLAG, "グリッドのすべての置物"), Param("detachChildren", FLAG, "子は、今の位置のまま切り離して残す")),
	"stairs add": Operation("階段を置き、床か天井を空け、左右と奥に壁を置く。すでに階段があれば置き換える", cells.stairs, at, Param("slot", INTEGER, "置物の番号", required=True), Param("direction", TEXT, "階段を進む向き", required=True), Param("wall", INTEGER, "置く壁", default=1), Param("noWalls", FLAG, "壁を置かない"), fills=True),
	"stairs remove": Operation("階段を取り除き、空いていた床か天井を、正面のグリッドと同じものでふさぐ", cells.stairs_remove, at),
	"stairs turn": Operation("階段を右へ回し、正面になる側の壁を、開いていた側へ移す", cells.stairs_turn, at, Param("steps", INTEGER, "90 度を 1 とする。負で左", default=1), Param("noWalls", FLAG, "壁を変えない"), walls=True),
	"face set": Operation("通行の可否、アニメーション、属性の指定", cells.face, Param("places", PLACES, "場所。例: 3,4,north", positional=True), Param("rect", RECT, "範囲の床をまとめて指定する"), Param("passable", SWITCH, "通れるかどうか"), Param("animation", TEXT, "再生するアニメーション。空の文字列なら再生しない"), Param("attributes", OBJECT, "属性"), Param("unset", TEXTS, "passable、animation、attributes、attributes.名前 を取り除く")),
	"draw": Operation("文字の地図から、グリッドと壁を置く", textmap.paint, Param("map", TEXT, "文字の地図", required=True), Param("at", CELL, "南西の角。省略時は地図の目盛り"), walls=True),
	"copy": Operation("範囲のコピー。回転してから反転する", lambda floor, parts, **k: region.copy_region(floor, floor, parts, **k), rect, Param("to", CELL, "置く場所の南西の角", required=True), Param("rotate", INTEGER, "右回りの角度。90、180、270", default=0), Param("flip", TEXT, "x は左右、y は上下の反転"), fills=True),
	"slot set": Operation("パーツの登録、差し替え", _slot_set, Param("kind", KIND, required=True, positional=True), Param("number", INTEGER, required=True, positional=True), Param("part", TEXT, "{セット名}/{パーツ名}。エフェクトは effect/{名前}", required=True, positional=True), Param("door", TEXT, "扉の枠と組にする扉のパーツ"), Param("animation", TEXT, "再生するアニメーション。省略するとパーツの既定の動き、空の文字列なら再生しない"), walls=True),
	"slot clear": Operation("使っていない番号を空にする", _plain(edit.clear_slot), Param("kind", KIND, required=True, positional=True), Param("number", INTEGER, required=True, positional=True)),
	"slot swap": Operation("番号の入れ替え。見た目は変わらない", _plain(edit.swap_slot), Param("kind", KIND, required=True, positional=True), Param("a", INTEGER, required=True, positional=True), Param("b", INTEGER, required=True, positional=True)),
	"floor set": Operation("loop.x、loop.y、upperWall、description の変更", _plain(edit.set_values), Param("items", OBJECT, required=True), command=False),
	"outside": Operation("使わないグリッドと、フロアの端の外に並べる床の指定。表示だけで、通行には影響しない", _plain(edit.set_outside), Param("weights", WEIGHTS, "floor の番号と割合。例: 2:3,3:1"), Param("seed", INTEGER, "並びを決める数。同じ数なら、いつも同じ並びになる"), Param("clear", FLAG, "指定を取り除き、何も表示しない")),
	"screen": Operation("画面の最も手前に降らせる、葉、雪、胞子などの設定。表示だけで、通行には影響しない", _plain(edit.set_screen), Param("texture", NAMES, "絵。複数を混ぜられる。例: forest/leaf_green,forest/leaf_yellow"), Param("motion", TEXT, "動かし方。leaf、snow、spore のどれか。変えると、指定しない density、size、glow も、その動きに合わせる"),
		Param("density", INTEGER, "画面の中に同時に見える数。1～300"), Param("size", PAIR, "奥の粒と手前の粒の大きさ。画面の高さに対する割合"), Param("speed", NUMBER, "速さの倍率"), Param("wind", NUMBER, "横へ流れる強さ。負で左"), Param("color", TEXT, "絵に掛ける色"), Param("glow", NUMBER, "周りの明るさによらず光らせる強さ"), Param("clear", FLAG, "取り除く")),
	"floor resize": Operation("東と北の端を広げる、縮める", lambda floor, parts, size, force=False: edit.resize(floor, *size, force), Param("size", CELL, required=True), Param("force", FLAG), command=False),
	"environment set": Operation("環境ゾーンの項目の変更", _plain(edit.set_environment), Param("index", INTEGER, required=True), Param("items", OBJECT, "id、name、memo、fog.end のような項目名と値。null で 0 番と同じに戻す", required=True), command=False),
	"environment add": Operation("環境ゾーンの追加", _plain(edit.add_environment), Param("id", TEXT, "識別子。ほかの環境と重ねられない", required=True), Param("items", OBJECT, "name（表示する名前）、memo（説明）、fog.end のような項目名と値", default={}), command=False),
	"environment swap": Operation("環境ゾーンの番号の入れ替え。見た目は変わらない", _swap_environment, Param("a", INTEGER, required=True), Param("b", INTEGER, required=True), command=False),
	"environment remove": Operation("環境ゾーンの削除", _plain(edit.remove_environment), Param("index", INTEGER, required=True), command=False),
}


def run(floor, parts, name, values):
	"""操作を 1 つ行い、(結果, 警告) を返す。"""
	if name not in OPERATIONS:
		raise ToolError("arguments", f"知らない操作です: {name}")
	operation, given = OPERATIONS[name], {}
	known = {p.name: p for p in operation.params}
	for key, value in values.items():
		if key not in known:
			raise ToolError("arguments", f"{name} に {key} という項目はありません")
		if not known[key].type.valid(value):
			raise ToolError("arguments", f"{name} の {key} は {known[key].type.label} で指定してください")
		given[key] = value
	for p in operation.params:
		if p.name not in given:
			if p.required:
				raise ToolError("arguments", f"{name} に {p.name} を指定してください")
			if p.default is not None:
				given[p.name] = p.default
	fit = given.pop("fitProps", False)
	before = floor.copy() if operation.walls else None
	crowds = family.crowds(floor) if operation.fills else None
	result, warnings = operation.run(floor, parts, **given), []
	if operation.fills:
		cells.check_crowd(floor, crowds, parts)
	moves = cells.shifted(floor, before, parts) if before else []
	if moves and fit:
		cells.fit(floor, moves)
		result["fitted"] = len(moves)
	elif moves:
		warnings = [{"level": "warning", "code": "prop_surface_changed", "message": "壁の表面の深さが変わり、置物の位置が合わなくなりました。fitProps（--fit-props）で直せます", "target": floor.id, "at": floor.props[i]["at"], "place": floor.props[i]["anchor"]} for i, _ in moves]
	return result, warnings


def run_all(floor, parts, value):
	"""apply の JSON を順番に行う。失敗したら、何番目かを付けて返す。"""
	issues = []
	if fields.keys(value, "", ("type", "formatVersion", "operations"), (), issues) and (value["type"] != "dungeonFloorOperations" or value["formatVersion"] != 1 or not isinstance(value["operations"], list)):
		fields.problem(issues, "type", "type は dungeonFloorOperations、formatVersion は 1、operations は配列にしてください")
	if issues:
		raise ToolError("format_invalid", "操作の一覧に誤りがあります", None, issues)
	results, warnings = [], []
	for i, item in enumerate(value["operations"]):
		if not isinstance(item, dict) or not isinstance(item.get("op"), str):
			raise ToolError("arguments", f"{i} 番目の操作に op がありません", f"operations[{i}]")
		try:
			result, found = run(floor, parts, item["op"], {k: v for k, v in item.items() if k != "op"})
		except ToolError as e:
			raise ToolError(e.code, f"{i} 番目の操作（{item['op']}）に失敗しました: {e.message}", f"operations[{i}]", e.issues) from e
		results.append({"op": item["op"], **result})
		warnings += found
	return results, warnings


def describe():
	"""capabilities で返す一覧。"""
	return {name: {"description": o.text, "params": {p.name: {"type": p.type.label, "description": p.help, **({"required": True} if p.required else {}), **({"default": p.default} if p.default not in (None, {}) else {})} for p in o.params}} for name, o in OPERATIONS.items()}
