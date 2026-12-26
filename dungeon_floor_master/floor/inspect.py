"""検査。形式の誤りは読み込みで見つかるため、ここではパーツとの対応と、見た目の問題を調べる。"""

from . import environment, family, fields, model, rules

# パーツの種類 → 入れられるスロット
KINDS = {
	"wall": "wall", "doorWall": "wall", "openingArch": "wall",
	"floor": "floor", "ceiling": "ceiling", "pillar": "pillar",
	"object": "prop", "stairsUp": "prop", "stairsDown": "prop", "decal": "prop", "particle": "prop",
}
# 親にも子にもできない種類と、親にだけできない種類
ALONE, LEAVES = family.ALONE, family.LEAVES


def _issue(level, code, message, floor, **rest):
	return {"level": level, "code": code, "message": message, "target": floor.id, **rest}


class Parts:
	"""検査に使うパーツの情報。sets は セット名 → {パーツ名: 情報}、見つからないセットは None。

	textures は、背景と画面の演出に使えるテクスチャの、名前（セット名/テクスチャ名）→ 情報。None なら調べない。
	overlays は、そのうち、画面に降らせるために作られた絵の名前。crowd は、1 グリッドに置ける置物の最大数。
	presets は、時間帯ごとの決まった環境の値（{時間帯: {組: {項目: 値}}}）。labels は、パーツセットの識別子 → 表示用の名前。
	"""

	def __init__(self, sets, effects, textures=None, overlays=(), crowd=model.CROWD_DEFAULT, presets=None, labels=None):
		self.sets, self.effects, self.textures, self.overlays = sets, effects, textures, list(overlays)
		self.crowd, self.presets, self.labels = crowd, presets, labels or {}

	def find(self, name):
		head, _, tail = name.partition("/")
		return (self.sets.get(head) or {}).get(tail)

	def set_label(self, name):
		"""パーツセットの表示用の名前。名前がないか、セットを読めないときは、識別子のまま返す。"""
		return self.labels.get(name, name)

	def about(self, name):
		"""表示用の名前（name）と説明（memo）を持つ情報。エフェクトも含む。なければ空。"""
		head, _, tail = name.partition("/")
		return (self.effects.get(tail) if head == model.EFFECT else self.find(name)) or {}


def door_pieces(items):
	"""ほかの扉を組み立てるための部品（両開きの扉の板 1 枚など）の識別名。扉としては登録しない。items は 1 つのセットの {パーツ名: 情報}。"""
	return {a["part"] for p in (items or {}).values() if p["kind"] == "door" for a in p.get("assembly", ()) if a["part"] != p["id"]}


def slots(floor, parts):
	"""スロットの登録を調べる。"""
	out = []
	for kind, items in floor.slots.items():
		seen = {}
		for number, entry in enumerate(items):
			if entry is not None:
				out += slot(floor, parts, kind, number, entry)
				first = seen.setdefault(model.same_part(entry), number)
				if first != number:
					out.append(_issue("info", "slot_duplicate", f"{first} 番と同じパーツが登録されています", floor, slot=f"{kind} {number}"))
	for index in range(len(floor.environments)):
		sky = environment.resolve(floor.environments, index)["sky"]
		# 遠景は角度で決めるため、地面に届くかは近くの絵だけで調べる
		near = [v["bottom"] for v in map(environment.full_layer, sky["layers"]) if not v["far"]]
		if sky["kind"] == "backdrop" and near and min(near) > 0:
			out.append(_issue("info", "backdrop_gap", f"環境ゾーン {index} の背景の絵は、下端が地面より {min(near):g} m 高いため、地面との間に空の色が見えます。bottom を 0 より少し小さくしてください", floor, environment=index))
	if parts.textures is not None:
		for index in range(len(floor.environments)):
			for name in environment.textures(environment.resolve(floor.environments, index)):
				if name not in parts.textures:
					out.append(_issue("warning", "backdrop_missing", f"環境ゾーン {index} の背景の絵 {name} が見つかりません", floor, environment=index))
		for name in floor.screen["texture"] if floor.screen else ():
			if name not in parts.textures:
				out.append(_issue("warning", "screen_missing", f"画面に降らせる絵 {name} が見つかりません", floor))
	from . import partset
	for name in partset.foreign(floor):
		out.append(_issue("warning", "set_mixed", f"{name} は、フロアのパーツセット {floor.part_set} のものではありません", floor))
	return out


def slot(floor, parts, kind, number, entry):
	where, out = {"slot": f"{kind} {number}"}, []
	head, _, tail = entry["part"].partition("/")
	if head == model.EFFECT:
		if tail not in parts.effects:
			out.append(_issue("warning", "effect_undefined", f"エフェクト {tail} はプロジェクトに登録されていません", floor, **where))
		return out
	found = _part(floor, parts, entry["part"], where, out)
	if found:
		if KINDS.get(found["kind"]) != kind:
			out.append(_issue("error", "slot_kind", f"{entry['part']}（{found['kind']}）は {kind} に入れられません", floor, **where))
		if found["kind"] == "doorWall" and "door" not in entry:
			out.append(_issue("error", "slot_kind", f"{entry['part']} は扉の枠です。扉（door）も指定してください", floor, **where))
		if found["kind"] != "doorWall" and "door" in entry:
			out.append(_issue("error", "slot_kind", f"{entry['part']} は扉の枠ではないため、扉を付けられません", floor, **where))
	if "door" in entry:
		door = _part(floor, parts, entry["door"], where, out)
		if door and door["kind"] != "door":
			out.append(_issue("error", "slot_kind", f"{entry['door']}（{door['kind']}）は扉ではありません", floor, **where))
		head, _, tail = entry["door"].partition("/")
		if door and tail in door_pieces(parts.sets[head]):
			out.append(_issue("warning", "door_piece", f"{entry['door']} は、扉の部品です。開閉する扉を選んでください", floor, **where))
	if entry.get("animation") and found:
		out += animation(floor, found, entry["part"], entry["animation"], where)
	return out


def _part(floor, parts, name, where, out):
	head = name.partition("/")[0]
	found = parts.find(name)
	if found is None:
		if head not in parts.sets:
			out.append(_issue("warning", "set_missing", f"パーツセット {head} は登録されていません", floor, **where))
		elif parts.sets[head] is None:
			out.append(_issue("warning", "set_missing", f"パーツセット {head} を読めません", floor, **where))
		else:
			out.append(_issue("warning", "part_missing", f"パーツ {name} が見つかりません", floor, **where))
	return found


def animation(floor, part, part_name, name, where):
	"""再生するアニメーションの名前を調べる。"""
	for item in part.get("animations", []):
		if item["name"] == name:
			if item.get("loop") is False:
				return [_issue("warning", "animation_not_loop", f"{part_name} の {name} はループしません", floor, **where)]
			return []
	return [_issue("warning", "animation_missing", f"{part_name} にアニメーション {name} はありません", floor, **where)]


def places(floor, parts):
	"""場所と置物ごとの、アニメーションの指定を調べる。"""
	out = []
	for (x, y, place), value in floor.faces.items():
		if value.get("animation"):
			grid = place
			number = floor.grid[grid][y][x]
			entry = floor.slot(model.slot_of(grid), number) if number else None
			where = {"at": [x, y], "place": place}
			if entry is None:
				out.append(_issue("warning", "animation_missing", "何もない場所に、アニメーションが指定されています", floor, **where))
			elif parts.find(entry["part"]):
				out += animation(floor, parts.find(entry["part"]), entry["part"], value["animation"], where)
	for prop, root in zip(floor.props, family.roots(floor)):
		entry = floor.slot("prop", prop["slot"])
		if prop.get("animation") and parts.find(entry["part"]):
			out += animation(floor, parts.find(entry["part"]), entry["part"], prop["animation"], {"at": root["at"], "prop": prop["id"]})
	return out


def families(floor, parts):
	"""置物の親子を調べる。"""
	children = [i for i, p in enumerate(floor.props) if "parent" in p]
	if not children:
		return []
	out, view, known = [], rules.View(floor, parts), {p["id"]: p for p in floor.props}
	placed, roots = family.exact(view), family.roots(floor)
	def add(level, code, message, i):
		out.append(_issue(level, code, message, floor, at=roots[i]["at"], prop=floor.props[i]["id"]))
	for i in children:
		p, issues = floor.props[i], []
		up = known[p["parent"]]
		if view.props[p["slot"]] in ALONE:
			add("error", "prop_parent", "階段とデカールは、ほかの置物に付けられません", i)
		if view.props[up["slot"]] in ALONE + LEAVES:
			add("error", "prop_parent", "階段、デカール、エフェクト、パーティクルには、ほかの置物を付けられません", i)
		elif "mount" in p and family.mount(view, up, p["mount"]) is None:
			name = floor.slot("prop", up["slot"])["part"]
			if parts.find(name):
				add("warning", "mount_missing", f"{name} に取り付け位置 {p['mount']} はありません。親の原点に置きます", i)
		for v in placed[i]["offset"]:
			fields.number(round(v, 6), "", *model.OFFSET, issues)
		if issues:
			add("error", "prop_limit", f"親子を合わせた位置が、基準の面から {model.OFFSET[1]} m を超えています", i)
		if not model.SCALE[0] <= round(placed[i]["scale"], 6) <= model.SCALE[1]:
			add("error", "prop_limit", f"親子を合わせた縮尺が、{model.SCALE[0]}～{model.SCALE[1]} に収まりません", i)
	return out


def crowds(floor, parts):
	"""置物が最大数を超えているグリッド。ファイルを直接書いたときにだけ起こる。

	数を減らす途中の変更が、新しいエラーとみなされないよう、今の数は文に含めない。
	"""
	return [_issue("error", "props_over", f"置物が、1 グリッドの最大数（{parts.crowd} 個）を超えています", floor, at=list(at)) for at, n in family.crowds(floor).items() if n > parts.crowd]


def shapes(floor, parts, info=True):
	"""見た目の問題。info は、意図どおりかを確かめるための項目も含めるかどうか。"""
	out, view = [], rules.View(floor, parts)
	def add(code, message, x, y, level="warning", **rest):
		out.append(_issue(level, code, message, floor, at=[x, y], **rest))
	for y in range(floor.height):
		for x in range(floor.width):
			if not floor.used(x, y):
				continue
			for face in model.WALLS:
				number, to = floor.grid[face][y][x], floor.neighbour(x, y, face)
				if to is None or not floor.used(*to):
					if not number:
						add("outer_wall_missing", "使わないグリッドかフロアの外との境界に、壁がありません", x, y, place=face)
				elif info and face in ("north", "east") and number != floor.grid[model.OPPOSITE[face]][to[1]][to[0]]:
					add("faces_differ", "境界の両側で、番号が違います", x, y, "info", place=face)
	for cx, cy in rules.corners(floor):
		if rules.needs_pillar(floor, cx, cy, view.arches) and any(not floor.grid[p][y][x] for x, y, p in rules.around(floor, cx, cy)):
			add("pillar_missing", "柱が必要な角に、柱がありません", cx, cy)
	for x, y, place in floor.faces:
		if not floor.used(x, y):
			add("face_unused", "使わないグリッドに、場所ごとの指定があります", x, y, place=place)
	for p in floor.props:
		if "at" in p and not floor.used(*p["at"]):
			add("prop_outside", "使わないグリッドに、置物があります", *p["at"])
	for (x, y), kind in view.stairs().items():
		grid = "floor" if kind == "stairsDown" else "ceiling"
		if floor.used(x, y) and floor.grid[grid][y][x]:
			add("stairs_opening", "下り階段の床が空いていません" if grid == "floor" else "上り階段の天井が空いていません", x, y)
	if info:
		for x, y in rules.unreachable(view):
			add("unreachable", "最も広い区画から、歩いて行けません", x, y, "info")
	return out


def everything(floor, parts, info=True):
	return slots(floor, parts) + families(floor, parts) + crowds(floor, parts) + places(floor, parts) + shapes(floor, parts, info)


def grouped(issues, limit=10):
	"""場所だけが違う同じ問題を、1 件にまとめる。"""
	out, index = [], {}
	for issue in issues:
		if "at" not in issue:
			out.append(issue)
			continue
		key = (issue["code"], issue["message"], issue.get("target"))
		where = [*issue["at"], *([issue["place"]] if "place" in issue else [])]
		if key not in index:
			index[key] = {**{k: v for k, v in issue.items() if k not in ("at", "place", "prop")}, "count": 0, "places": []}
			out.append(index[key])
		index[key]["count"] += 1
		if len(index[key]["places"]) < limit:
			index[key]["places"].append(where)
	return out
