import copy
import json
import re
import time

import pytest
from conftest import ROOT

from dungeon_floor_master.errors import ToolError
from dungeon_floor_master.files import jsonio, project
from dungeon_floor_master.floor import environment, model, screen


def paths(value):
	with pytest.raises(ToolError) as e:
		model.Floor.from_json(value, "test")
	assert e.value.code == "format_invalid"
	return [i["path"] for i in e.value.issues]


def test_example_round_trip(example):
	assert model.Floor.from_json(example).to_json() == example
	text = jsonio.dumps(example)
	assert jsonio.dumps(model.Floor.from_json(json.loads(text)).to_json()) == text


@pytest.mark.parametrize("size", [(4, 4), (128, 128), (4, 128)])
def test_new_floor(size):
	value = model.Floor("a", *size).to_json()
	assert list(value) == list(model.KEYS)
	assert model.Floor.from_json(value).to_json() == value


def test_full_floor():
	"""上限まで使ったフロア。"""
	f = model.Floor("a", 128, 128)
	f.part_set = "s"
	for kind, top in model.SLOTS.items():
		f.slots[kind] = [None] * (kind != "prop") + [{"part": f"s/{kind}{i}"} for i in range(1 if kind != "prop" else 0, top + 1)]
	f.environments += [{"name": str(i)} for i in range(1, 16)]
	f.upper_wall = 15
	for y in range(128):
		for x in range(128):
			for g in model.GRIDS:
				f.grid[g][y][x] = 1 if g == "cells" else (x + y) % 4 if g.endswith("Turn") else (x + y) % 16 if g == "zone" else (x * 3 + y) % 15 + 1
	f.props = [{"id": i + 1, "slot": i % 255, "at": [i % 128, i // 128], "anchor": "floor", "offset": [-20, 0.01, 20], "rotation": 359.9, "scale": 3} for i in range(2000)]
	start = time.perf_counter()
	data = jsonio.dumps(f.to_json()).encode()
	back = model.Floor.from_json(jsonio.parse(data, "a"))
	assert time.perf_counter() - start < 1
	assert back.to_json() == f.to_json()


@pytest.mark.parametrize("change, path", [
	(lambda v: v.update(extra=1), "extra"),
	(lambda v: v.pop("props"), "props"),
	(lambda v: v.update(type="x"), "type"),
	(lambda v: v.update(formatVersion=0), "type"),
	(lambda v: v.update(id=" a"), "id"),
	(lambda v: v.update(id="a/b"), "id"),
	(lambda v: v.update(id="あ" * 65), "id"),
	(lambda v: v.update(size=[3, 4]), "size"),
	(lambda v: v.update(size=[5, 129]), "size"),
	(lambda v: v.update(size=[True, 4]), "size"),
	(lambda v: v["loop"].update(x=1), "loop.x"),
	(lambda v: v.update(upperWall=9), "upperWall"),
	(lambda v: v["slots"]["wall"].__setitem__(0, "a/b"), "slots.wall[0]"),
	(lambda v: v["slots"]["wall"].__setitem__(1, "nameless"), "slots.wall[1].part"),
	(lambda v: v["slots"]["wall"][2].update(animation="x"), "slots.wall[2].animation"),
	(lambda v: v["slots"]["floor"][2].update(door="a/b"), "slots.floor[2].door"),
	(lambda v: v["slots"]["floor"].__setitem__(1, "effect/a"), "slots.floor[1].part"),
	(lambda v: v["slots"].update(wall=[""] * 17), "slots.wall"),
	(lambda v: v["slots"].update(prop=["a/b"] * 256), "slots.prop"),
	(lambda v: v["cells"].pop(), "cells"),
	(lambda v: v["cells"].__setitem__(0, "##x##"), "cells[0]"),
	(lambda v: v["north"].__setitem__(3, "0141"), "north[3]"),
	(lambda v: v["floor"].__setitem__(1, "11a11"), "floor[1]"),
	(lambda v: v["floor"].__setitem__(1, "11911"), "floor[1]"),
	(lambda v: v["floorTurn"].__setitem__(1, "00400"), "floorTurn[1]"),
	(lambda v: v["ceilingTurn"].__setitem__(3, "00010"), "ceilingTurn[3]"),
	(lambda v: v["zone"].__setitem__(0, "00200"), "zone[0]"),
	(lambda v: v["north"].__setitem__(0, "10000"), "north[0]"),
	(lambda v: v["pillarNE"].__setitem__(0, "10000"), "pillarNE[0]"),
	(lambda v: v["props"][0].update(slot=9), "props[0].slot"),
	(lambda v: v["props"][0].update(at=[5, 0]), "props[0].at"),
	(lambda v: v["props"][0].update(anchor="up"), "props[0].anchor"),
	(lambda v: v["props"][0].update(offset=[0, 0, 20.01]), "props[0].offset[2]"),
	(lambda v: v["props"][0].update(offset=[0, 0, 0.001]), "props[0].offset[2]"),
	(lambda v: v["props"][0].update(rotation=360.1), "props[0].rotation"),
	(lambda v: v["props"][0].update(scale=0), "props[0].scale"),
	(lambda v: v["props"][0].update(scale=1.00005), "props[0].scale"),
	(lambda v: v["props"][6].update(animation="x"), "props[6].animation"),
	(lambda v: v["faces"][0].update(face="up"), "faces[0].face"),
	(lambda v: v["faces"][2].update(passable=True), "faces[2].passable"),
	(lambda v: v["faces"][0]["attributes"].update(a=None), "faces[0].attributes.a"),
	(lambda v: v["faces"].append(v["faces"][0]), "faces[3]"),
	(lambda v: v["faces"].append({"at": [2, 2], "face": "ceiling", "attributes": {"a": 1}}), "faces[3].attributes"),
	(lambda v: v["environments"][0]["fog"].pop("end"), "environments[0].fog.end"),
	(lambda v: v["environments"][1]["fog"].update(end=1), "environments[1].fog.end"),
	(lambda v: v["environments"][1]["fog"].update(color="red"), "environments[1].fog.color"),
	(lambda v: v["environments"][1].update(id=v["environments"][0]["id"]), "environments[1].id"),
	(lambda v: v["environments"][1].update(id=1), "environments[1].id"),
	(lambda v: v["environments"][1].update(memo=1), "environments[1].memo"),
	(lambda v: v["environments"].extend([{"name": "a"}] * 15), "environments"),
])
def test_invalid(example, change, path):
	change(example)
	assert path in paths(example)


def test_zone_ids():
	"""識別子のない環境は、名前を識別子とする。重なるときは番号を付け、もとからある識別子は変えない。"""
	zones = [{"name": "a"}, {"name": "a"}, {"id": "a_2", "name": "b"}, {"name": "a"}]
	assert [z["id"] for z in environment.fill(zones)] == ["a", "a_3", "a_2", "a_4"] and "id" not in zones[0]
	assert environment.fill([1]) == [1] and environment.fill(None) is None


def test_normalizes(example):
	example["props"][0]["rotation"] = -90
	example["props"][1]["rotation"] = 360.0
	example["faces"] = [{"at": [1, 1], "face": "floor"}, *reversed(example["faces"])]
	example["environments"][1]["fog"]["color"] = example["environments"][0]["fog"]["color"]
	out = model.Floor.from_json(example).to_json()
	assert (out["props"][0]["rotation"], out["props"][1]["rotation"]) == (270, 0)
	assert [(f["at"], f["face"]) for f in out["faces"]] == [([1, 2], "west"), ([2, 2], "north"), ([2, 3], "floor")]
	assert out["environments"][1]["fog"] == {"start": 2, "end": 16}


def test_newer_version(example):
	example["formatVersion"] = 2
	with pytest.raises(ToolError) as e:
		model.Floor.from_json(example)
	assert e.value.code == "version_newer"


@pytest.mark.parametrize("text", ['{"a": 1, "a": 2}', '{"a": NaN}', "\ufeff{}", "{"])
def test_strict_json(text):
	with pytest.raises(ToolError):
		jsonio.parse(text.encode("utf-8"), "a")


@pytest.mark.parametrize("path", ["C:/a", "/a", "a\\b", ""])
def test_set_path_is_relative(path):
	value = {"type": project.TYPE, "formatVersion": 1, "name": "a", "partSets": [{"name": "s", "path": path}], "effects": [], "floors": []}
	with pytest.raises(ToolError):
		project.check(value, "a")


def test_schema_matches(example):
	"""JSON Schema と、プログラムの検査の範囲が揃っている。"""
	schema = json.loads((ROOT / "dungeon_floor_master/schema/floor.schema.json").read_text(encoding="utf-8"))
	p = schema["properties"]
	assert tuple(k for k in p if k not in model.OPTIONAL) == model.KEYS and tuple(schema["required"]) == model.KEYS
	assert (p["size"]["items"]["minimum"], p["size"]["items"]["maximum"]) == (model.LOW, model.HIGH)
	assert {k: v["maxItems"] - 1 for k, v in p["slots"]["properties"].items()} == model.SLOTS
	assert tuple(p["faces"]["items"]["properties"]["face"]["enum"]) == model.PLACES
	around = p["outside"]["properties"]
	assert (around["seed"]["maximum"], around["weights"]["additionalProperties"]["maximum"]) == (model.ID_LIMIT, model.WEIGHT_LIMIT)
	fall = p["screen"]["properties"]
	assert tuple(fall) == screen.KEYS and tuple(p["screen"]["required"]) == screen.NEED and tuple(fall["motion"]["enum"]) == screen.MOTIONS and fall["texture"]["maxItems"] == screen.TEXTURES
	for k, (kind, limit) in screen.SPEC.items():
		n = fall[k]["items"] if kind == "pair" else fall[k]
		assert limit is None or (n["minimum"], n["maximum"]) == limit, k
	for group, items in environment.SPEC.items():
		found = p["environments"]["items"]["properties"][group]["properties"]
		assert list(found) == list(items)
		for k, (kind, _, limit) in items.items():
			if kind == "choice":
				assert tuple(found[k]["enum"]) == limit
			if kind in ("number", "vector"):
				n = found[k] if kind == "number" else found[k]["items"]
				assert (n["minimum"], n["maximum"]) == limit
	zone = p["environments"]["items"]["properties"]
	assert tuple(zone["time"]["enum"]) == environment.TIME and tuple(zone["times"]["properties"]) == environment.TIMES
	assert list(zone["sky"]["properties"]["layers"]["items"]["properties"]) == list(environment.LAYER)
	for g in model.GRIDS:
		assert all(re.fullmatch(p[g]["items"]["pattern"], row) for row in example[g])


def test_model_does_not_depend_on_others():
	"""floor は標準ライブラリだけで動く。"""
	for path in (ROOT / "dungeon_floor_master/floor").glob("*.py"):
		for line in path.read_text(encoding="utf-8").splitlines():
			if re.match(r"(from|import) ", line):
				assert re.match(r"(from collections |)import (Counter|copy|functools|json|math|random|re|struct|zlib)$|from \.(\.errors)? import |from \. import ", line), (path.name, line)


def test_copy_is_deep(example):
	a = model.Floor.from_json(example)
	b = a.copy()
	b.grid["cells"][0][0] = 1
	b.props[0]["offset"][0] = 5
	assert a.to_json() == example and b.to_json() != example
	assert copy.deepcopy(example) == example


def test_old_effects():
	"""以前の name と description は、id、name、memo として読む。"""
	old = {"type": project.TYPE, "formatVersion": 1, "name": "a", "partSets": [], "floors": []}
	found = project.check({**old, "effects": [{"name": "mist", "description": "霧", "size": [3, 1, 3]}, {"name": "wind", "description": "", "size": [1, 1, 1]}]}, "a")
	assert found["effects"] == [{"id": "mist", "name": "mist", "memo": "霧", "size": [3, 1, 3]}, {"id": "wind", "name": "wind", "size": [1, 1, 1]}]
	for bad in ({"id": "a b"}, {"name": ""}, {"memo": 1}, {"size": [1, 1]}, {"id": "wind"}):
		with pytest.raises(ToolError):
			project.check({**old, "effects": [{"id": "wind", "name": "風", "size": [1, 1, 1]}, {"id": "mist", "name": "霧", "size": [1, 1, 1], **bad}]}, "a")
