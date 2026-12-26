import json
import os

import pytest
from conftest import catalog, put_set, set_file

from dungeon_floor_master.errors import ToolError
from dungeon_floor_master.files import history, jsonio, lock, project as projects, work
from dungeon_floor_master.floor import model


def error(result):
	code, out = result
	assert code != 0 and not out["ok"]
	return out["errors"][0]["code"]


def issues(out):
	return [i["code"] for i in out["data"]["issues"]]


def codes(out):
	return [w["code"] for w in out["warnings"]]


@pytest.fixture
def floor(ok):
	ok("floor", "new", "地下1階", "--set", "test_set", "--size", "8,6")
	ok("slot", "set", "地下1階", "wall", 1, "test_set/wall")
	return "地下1階"


def edit(root, action, name="floor_001"):
	"""ファイルを直接書き換える。"""
	p = projects.Project(root)
	f = p.load(name)
	action(f)
	p.path(name).write_bytes(jsonio.dumps(f.to_json()).encode("utf-8"))


#-----------------------------------------------------------
# プロジェクト

def test_project(root, dfm, ok, raw, parts, tmp_path):
	value = json.loads((root / "DungeonFloors/DungeonFloors.json").read_text(encoding="utf-8"))
	assert value["partSets"] == [{"name": "test_set", "path": "../../sets/output/test_set"}]
	assert error(raw("project", "new", root)) == "exists"
	assert error(raw("--project", tmp_path, "list")) == "project_not_found"
	new = ("floor", "new", "x", "--size", "4,4", "--set")
	assert error(dfm(*new, set_file(put_set(tmp_path / "wide", name="wide", size=4.0)))) == "cell_size"
	assert error(dfm(*new, parts / "parts.json")) == error(dfm(*new, tmp_path / "x.set.json")) == "set_invalid"
	assert error(dfm(*new, "none")) == error(dfm(*new, tmp_path / "assets/x/x.set.json")) == "not_found"
	away = put_set(tmp_path / "b", name="b")
	(away / "parts.json").rename(away / "x.json")
	assert error(dfm(*new, set_file(away))) == "set_not_exported"
	(away / "x.json").rename(away / "parts.json")
	# 作れなければ、登録もしない
	assert error(dfm("floor", "new", "x", "--size", "1,4", "--set", set_file(away))) == "value_invalid" and len(ok("list")["partSets"]) == 1
	assert ok(*new, set_file(away))["partSet"] == "b" and ok("list")["partSets"][1]["path"] == "../../b/output/b"
	assert error(dfm("floor", "new", "y", "--size", "4,4", "--set", set_file(put_set(tmp_path / "c", name="b")))) == "set_conflict"
	assert error(dfm("project", "remove-set", "b")) == "set_used"
	ok("floor", "delete", "x")
	assert error(dfm("project", "set-path", "b", set_file(parts))) == "value_invalid"
	assert ok("project", "set-path", "b", set_file(tmp_path / "c/output/b"))["path"] == "../../c/output/b"
	ok("project", "remove-set", "b")


def test_floor_set(dfm, ok, parts, tmp_path, root):
	"""フロアごとに 1 つのパーツセットを使い、作ったときに、空間作成に使う番号を埋める。"""
	made = ok("floor", "new", "a", "--set", "test_set", "--size", "8,6")
	assert made["missing"] == [] and ok("show", "a")["slots"] == {"wall": ["", "test_set/wall"], "floor": ["", "test_set/floor"], "ceiling": ["", "test_set/ceiling"], "pillar": ["", "test_set/pillar"], "prop": []}
	ok("cell", "a", "--rect", "1,1,2,2", "--use", "on")
	assert error(dfm("floor", "new", "x", "--size", "4,4")) == "arguments"
	assert error(dfm("floor", "new", "x", "--from", "a", "--set", "test_set")) == "arguments"
	# 初期の割り当てがあれば、優先する。ないパーツと、種類の違うパーツは使わない
	source = set_file(put_set(tmp_path / "b", "b", {"walls": [{"part": "none"}, {"part": "wall_b", "weight": 2}], "floor": "wall", "ceiling": "ceiling"}))
	ok("floor", "new", "b", "--set", source, "--size", "4,4")
	assert [ok("show", "b")["slots"][k][1] for k in ("wall", "floor", "ceiling")] == ["b/wall_b", "b/floor", "b/ceiling"]
	# ほかのセットのものは、どの操作でも加えられない
	for args in (("slot", "set", "b", "wall", 2, "test_set/wall"), ("slot", "set", "b", "wall", 2, "b/frame", "--door", "test_set/door"), ("screen", "b", "--texture", "test_set/x", "--motion", "leaf"), ("environment", "set", "b", 0, 'sky.layers=[{"texture":"test_set/x"}]'), ("copy", "a", "--rect", "1,1,1,1", "--to", "0,0", "--to-floor", "b")):
		assert error(dfm(*args)) == "set_mixed", args
	assert ok("floor", "new", "c", "--from", "b")["partSet"] == ok("floor", "new", "d", "--slots-from", "b", "--size", "4,4")["partSet"] == "b"
	assert [f["partSet"] for f in ok("list")["floors"]] == ["test_set", "b", "b", "b"]


def test_floor_part_set(dfm, ok, tmp_path):
	"""使っているものがすべて新しいセットにあるときだけ、置き換える。"""
	ok("floor", "new", "a", "--set", "test_set", "--size", "8,6")
	ok("cell", "a", "--rect", "1,1,2,2", "--use", "on")
	ok("slot", "set", "a", "wall", 2, "test_set/frame", "--door", "test_set/door")
	ok("slot", "set", "a", "prop", 0, "test_set/barrel")
	folder = put_set(tmp_path / "b", "b")
	value = catalog("b")
	def give(*names):
		(folder / "parts.json").write_text(json.dumps({**value, "parts": [p for p in value["parts"] if p["id"] in names]}), encoding="utf-8")
	give("floor", "wall_b", "pillar")
	code, out = dfm("floor", "part-set", "a", set_file(folder))
	assert code != 0 and out["errors"][0]["code"] == "set_lacks" and "wall" in out["errors"][0]["message"] and "barrel" not in out["errors"][0]["message"]
	assert ok("show", "a")["partSet"] == "test_set" and len(ok("list")["partSets"]) == 1
	# 置いていないスロットは、なければ空にする
	give("floor", "wall", "ceiling")
	made = ok("floor", "part-set", "a", set_file(folder))
	assert made["emptied"] == ["wall 2", "pillar 1", "prop 0"] and made["missing"] == ["pillar"]
	assert ok("show", "a")["slots"] == {"wall": ["", "b/wall"], "floor": ["", "b/floor"], "ceiling": ["", "b/ceiling"], "pillar": [""], "prop": []}
	ok("undo")
	assert ok("show", "a")["partSet"] == "test_set"


def test_set_without_walls(dfm, ok, tmp_path):
	"""壁や床のないセットでも作れ、足りないものを知らせる。空間は作れない。"""
	folder = put_set(tmp_path / "b", "b")
	value = catalog("b")
	(folder / "parts.json").write_text(json.dumps({**value, "parts": [p for p in value["parts"] if p["kind"] == "object"]}), encoding="utf-8")
	code, out = dfm("floor", "new", "a", "--set", set_file(folder), "--size", "4,4")
	assert code == 0 and codes(out) == ["set_incomplete"] * 2 and out["data"]["missing"] == ["wall", "floor", "ceiling", "pillar"]
	assert error(dfm("cell", "a", "--rect", "0,0,2,2", "--use", "on")) == "slot_undefined"


def test_floor_without_record(dfm, ok, root, tmp_path):
	"""セットの記録がない以前のフロアは、最も多く使っているセットとし、混ざっているものは警告する。"""
	ok("floor", "new", "a", "--set", "test_set", "--size", "4,4")
	ok("floor", "new", "b", "--set", set_file(put_set(tmp_path / "b", "b")), "--size", "4,4")
	path = root / "DungeonFloors/Floors/floor_001.floor.json"
	value = json.loads(path.read_text(encoding="utf-8"))
	del value["partSet"]
	value["slots"]["wall"].append("b/wall_b")
	path.write_text(json.dumps(value), encoding="utf-8")
	assert ok("show", "a")["partSet"] == "test_set"
	assert issues(dfm("check", "a")[1]) == ["set_mixed"]
	# 混ざったままでも編集でき、セットを選び直すと揃う
	ok("floor", "set", "a", "loop.x=true")
	ok("floor", "part-set", "a", "test_set")
	assert issues(dfm("check", "a")[1]) == [] and ok("show", "a")["slots"]["wall"] == ["", "test_set/wall", "test_set/wall_b"]


def test_finds_project_upward(root, raw, monkeypatch):
	monkeypatch.chdir(root / "DungeonFloors")
	assert raw("list")[1]["data"]["folder"] == str(root)


def test_effects(dfm, ok, floor):
	ok("project", "effect", "add", "sparks", "--name", "火の粉", "--memo", "松明から舞う", "--size", "0.5,1,0.5")
	ok("slot", "set", floor, "prop", 0, "effect/sparks")
	assert error(dfm("project", "effect", "remove", "sparks")) == "effect_used"
	assert codes(dfm("slot", "set", floor, "prop", 1, "effect/none")[1]) == ["effect_undefined"]
	assert error(dfm("slot", "set", floor, "wall", 2, "effect/sparks")) == "value_invalid"
	ok("project", "effect", "set", "sparks", "--size", "1,1,1")
	assert ok("list")["effects"] == [{"id": "sparks", "name": "火の粉", "memo": "松明から舞う", "size": [1, 1, 1]}]
	ok("project", "effect", "set", "sparks", "--memo", "")
	ok("project", "effect", "add", "wind")
	assert ok("list")["effects"] == [{"id": "sparks", "name": "火の粉", "size": [1, 1, 1]}, {"id": "wind", "name": "wind", "size": [1, 1, 1]}]
	assert error(dfm("project", "effect", "add", "wind")) == "exists"


def test_set_in_use(dfm, floor):
	assert error(dfm("project", "remove-set", "test_set")) == "set_used"


#-----------------------------------------------------------
# フロア

def test_floors(dfm, ok, floor):
	assert error(dfm("floor", "new", floor, "--set", "test_set", "--size", "8,6")) == "floor_id_duplicate"
	assert error(dfm("floor", "new", "x", "--set", "test_set", "--size", "3,6")) == "value_invalid"
	assert error(dfm("floor", "new", "x")) == "arguments"
	assert error(dfm("floor", "new", "a/b", "--set", "test_set", "--size", "8,6")) == "value_invalid"
	ok("floor", "new", "Hall", "--from", floor)
	assert error(dfm("floor", "new", "hall", "--set", "test_set", "--size", "8,6")) == "floor_id_duplicate"
	ok("floor", "new", "c", "--slots-from", floor, "--size", "4,4")
	assert ok("show", "c")["slots"]["wall"] == ["", "test_set/wall"]
	ok("floor", "move", "c", 0)
	assert [f["id"] for f in ok("list")["floors"]] == ["c", floor, "Hall"]
	code, out = dfm("floor", "rename", "Hall", "広間")
	assert code == 0 and codes(out) == ["floor_id_changed"]
	assert ok("show", "floor_002")["id"] == "広間"
	ok("floor", "delete", "広間")
	assert error(dfm("show", "広間")) == "not_found"
	ok("undo")
	assert ok("show", "広間")["size"] == [8, 6]


def test_file_name_is_not_reused(ok, floor):
	ok("floor", "new", "b", "--set", "test_set", "--size", "4,4")
	ok("floor", "delete", floor)
	assert ok("floor", "new", "c", "--set", "test_set", "--size", "4,4")["file"] == "floor_003"


def test_set_and_resize(root, dfm, ok, floor):
	ok("floor", "set", floor, "loop.x=true", "upperWall=1", "description=入口")
	data = ok("show", floor)
	assert (data["loop"], data["upperWall"], data["description"]) == ({"x": True, "y": False}, 1, "入口")
	assert error(dfm("floor", "set", floor, "upperWall=2")) == "value_invalid"
	assert error(dfm("floor", "set", floor, "id=x")) == "arguments"
	edit(root, lambda f: f.grid["cells"][5].__setitem__(7, 1))
	assert error(dfm("floor", "resize", floor, "--size", "7,6")) == "content_lost"
	assert ok("floor", "resize", floor, "--size", "10,8")["lost"] == {"cells": 0, "props": 0, "faces": 0}
	assert ok("show", floor, "7,5")["used"] and not ok("show", floor, "9,7")["used"]
	assert ok("floor", "resize", floor, "--size", "4,4", "--force")["lost"]["cells"] == 1
	assert error(dfm("show", floor, "4,0")) == "value_invalid"


#-----------------------------------------------------------
# スロットと環境ゾーン

def test_slots(root, dfm, ok, floor):
	for args in (("wall", 2, "test_set/floor"), ("wall", 2, "test_set/frame"), ("wall", 2, "test_set/wall", "--door", "test_set/door"), ("wall", 2, "test_set/frame", "--door", "test_set/wall"), ("prop", 0, "test_set/door")):
		assert error(dfm("slot", "set", floor, *args)) == "slot_kind"
	for args in (("wall", 0, "test_set/wall"), ("wall", 16, "test_set/wall"), ("prop", 255, "test_set/barrel"), ("floor", 1, "floor"), ("wall", 2, "test_set/frame", "--door", "test_set/door", "--animation", "open")):
		assert error(dfm("slot", "set", floor, *args)) == "value_invalid"
	ok("slot", "set", floor, "wall", "F", "test_set/frame", "--door", "test_set/door")
	assert ok("show", floor)["slots"]["wall"][15] == {"part": "test_set/frame", "door": "test_set/door"}
	ok("slot", "set", floor, "prop", 254, "test_set/torch", "--animation", "burn")
	assert codes(dfm("slot", "set", floor, "prop", 254, "test_set/torch", "--animation", "fall")[1]) == ["animation_not_loop"]
	assert codes(dfm("slot", "set", floor, "prop", 254, "test_set/torch", "--animation", "none")[1]) == ["animation_missing"]
	assert codes(dfm("slot", "set", floor, "floor", 1, "test_set/none")[1]) == ["part_missing"]
	assert error(dfm("slot", "set", floor, "floor", 1, "none/floor")) == "set_mixed"


def test_swap_and_clear(root, dfm, ok, floor):
	def fill(f):
		f.grid["cells"][0][:3] = b"\1\1\1"
		f.grid["north"][0][:3] = b"\1\0\1"
		f.upper_wall = 1
	edit(root, fill)
	ok("slot", "set", floor, "wall", 3, "test_set/wall_b")
	assert ok("show", floor)["uses"]["wall"] == {"1": 3, "3": 0}
	assert error(dfm("slot", "clear", floor, "wall", 1)) == "slot_used"
	ok("slot", "swap", floor, "wall", 1, 3)
	data = ok("show", floor)
	assert data["uses"]["wall"] == {"1": 0, "3": 3} and data["upperWall"] == 3
	assert ok("show", floor, "0,0")["north"] == {"slot": 3, "part": "test_set/wall"}
	ok("slot", "clear", floor, "wall", 1)
	assert ok("show", floor)["slots"]["wall"] == ["", "", "", "test_set/wall"]


def test_environments(root, dfm, ok, floor):
	assert ok("environment", "add", floor, "mist", "fog.end=16", "ambient.color=#6FA8D8")["index"] == 1
	ok("environment", "add", floor, "red", "ambient.color=#FF0000")
	edit(root, lambda f: f.grid["zone"][0].__setitem__(0, 2))
	assert error(dfm("environment", "remove", floor, 2)) == "environment_used"
	assert error(dfm("environment", "remove", floor, 0)) == "value_invalid"
	ok("environment", "remove", floor, 1)
	assert ok("show", floor, "0,0")["zone"] == 1
	assert error(dfm("environment", "set", floor, 0, "fog.end=1")) == "value_invalid"
	assert error(dfm("environment", "set", floor, 0, "fog.x=1")) == "arguments"
	ok("environment", "set", floor, 0, "fog.end=40")
	ok("environment", "set", floor, 1, "fog.end=20", "--unset", "ambient.color")
	assert ok("show", floor)["environments"][1] == {"id": "red", "name": "red", "fog": {"end": 20}}
	# 識別子、名前、説明は分けて持つ。識別子は重ねられない
	ok("environment", "set", floor, 1, "name=赤い部屋", "memo=赤く照らす")
	assert ok("show", floor)["environments"][1] == {"id": "red", "name": "赤い部屋", "memo": "赤く照らす", "fog": {"end": 20}}
	ok("environment", "add", floor, "cold", "name=1", "memo=2")
	assert ok("show", floor)["environments"][2] == {"id": "cold", "name": "1", "memo": "2"}
	assert error(dfm("environment", "add", floor, "red")) == error(dfm("environment", "set", floor, 2, "id=base")) == error(dfm("environment", "set", floor, 2, "memo=" + "あ" * 1001)) == "value_invalid"
	assert error(dfm("environment", "set", floor, 1, "--unset", "id")) == error(dfm("environment", "set", floor, 1, "--unset", "name")) == "arguments"
	ok("environment", "set", floor, 1, "--unset", "memo")
	assert "memo" not in ok("show", floor)["environments"][1]
	ok("environment", "remove", floor, 2)
	ok("environment", "set", floor, 0, "--unset", "fog.end")
	assert ok("show", floor)["environments"][0]["fog"]["end"] == 27


#-----------------------------------------------------------
# 検査

def test_check(root, dfm, ok, floor, parts):
	assert dfm("check")[0] == 0
	(parts / "parts.json").rename(parts / "x.json")
	code, out = dfm("check")
	assert code == 3 and out["data"]["issues"][0]["code"] == "set_missing"
	assert codes(dfm("list")[1]) == ["set_missing"]
	(parts / "x.json").rename(parts / "parts.json")
	value = catalog()
	value["parts"][0]["kind"] = "floor"
	(parts / "parts.json").write_text(json.dumps(value), encoding="utf-8")
	code, out = dfm("check", floor)
	assert code == 3 and out["data"]["issues"][0]["code"] == "slot_kind"


def test_slot_duplicate(root, dfm, ok, floor):
	"""同じパーツは、1 つの番号にだけ登録できる。アニメーションが違っても同じとし、同じ番号の変更はできる。"""
	ok("slot", "set", floor, "prop", 3, "test_set/torch", "--animation", "burn")
	for extra in ((), ("--animation", "burn"), ("--animation", "")):
		assert error(dfm("slot", "set", floor, "prop", 4, "test_set/torch", *extra)) == "slot_duplicate"
	ok("slot", "set", floor, "prop", 3, "test_set/torch")
	ok("slot", "swap", floor, "prop", 3, 6)
	# 以前から重なっているものは開け、検査で知らせる。その番号のままなら変えられる
	edit(root, lambda f: f.slots["prop"].append({"part": "test_set/torch", "animation": ""}))
	assert [i["code"] for i in dfm("check")[1]["data"]["issues"]].count("slot_duplicate") == 1
	ok("slot", "set", floor, "prop", 7, "test_set/torch", "--animation", "burn")


def test_copy_keeps_playing(ok, floor):
	"""別のフロアへの複製で、同じパーツの番号があれば使い、既定の動きが違えば、場所ごとの指定で保つ。"""
	ok("floor", "new", "b", "--set", "test_set", "--size", "4,4")
	ok("slot", "set", floor, "prop", 3, "test_set/torch", "--animation", "")
	ok("slot", "set", "b", "prop", 1, "test_set/torch", "--animation", "burn")
	ok("cell", floor, "--rect", "0,0,2,2", "--use", "on")
	ok("prop", "add", floor, "0,0", "--slot", 3)
	ok("copy", floor, "--rect", "0,0,2,2", "--to", "0,0", "--to-floor", "b")
	prop, = ok("show", "b", "0,0")["props"]
	assert (prop["slot"], prop["animation"]) == (1, "") and len(ok("show", "b")["slots"]["prop"]) == 2


def test_broken_file(root, dfm, ok, floor):
	ok("floor", "new", "b", "--set", "test_set", "--size", "4,4")
	path = root / "DungeonFloors/Floors/floor_001.floor.json"
	path.write_text(path.read_text(encoding="utf-8").replace('"upperWall": 0', '"upperWall": 7'), encoding="utf-8", newline="\n")
	code, out = dfm("check")
	assert code == 3 and out["data"]["issues"][0]["issues"][0]["path"] == "upperWall"
	assert error(dfm("slot", "set", floor, "wall", 2, "test_set/wall")) == "format_invalid"
	path.write_text("{", encoding="utf-8")
	assert dfm("list")[1]["data"]["floors"][0]["error"] == "json_invalid"
	ok("slot", "set", "b", "wall", 1, "test_set/wall")


def test_duplicate_and_unlisted(root, dfm, ok, floor):
	ok("floor", "new", "b", "--set", "test_set", "--size", "4,4")
	edit(root, lambda f: setattr(f, "id", floor), "floor_002")
	assert error(dfm("show", floor)) == "floor_id_duplicate"
	assert "floor_id_duplicate" in [i["code"] for i in dfm("check")[1]["data"]["issues"]]
	folder = root / "DungeonFloors/Floors"
	(folder / "floor_009.floor.json").write_bytes((folder / "floor_001.floor.json").read_bytes())
	assert "floor_unlisted" in [i["code"] for i in dfm("check")[1]["data"]["issues"]]


#-----------------------------------------------------------
# 保存、履歴、作業状態

def test_dry_run_writes_nothing(root, ok, floor, snapshot):
	before, count = snapshot(), len(ok("history")["entries"])
	data = ok("slot", "set", floor, "wall", 2, "test_set/wall_b", "--dry-run")
	assert data["dryRun"] and data["files"] == ["DungeonFloors/Floors/floor_001.floor.json"]
	assert snapshot() == before and len(ok("history")["entries"]) == count


def test_undo_every_step(ok, dfm, snapshot, root, raw):
	"""どの操作も、取り消すと 1 バイトも違わない状態に戻る。"""
	steps = [
		("floor", "new", "a", "--set", "test_set", "--size", "8,6"), ("slot", "set", "a", "wall", 3, "test_set/arch"), ("slot", "set", "a", "wall", 2, "test_set/wall_b"), ("slot", "swap", "a", "wall", 1, 2),
		("slot", "clear", "a", "wall", 2), ("environment", "add", "a", "m", "fog.end=9"), ("environment", "set", "a", 1, "fog.end=8"), ("environment", "remove", "a", 1), ("floor", "set", "a", "loop.y=true"),
		("floor", "resize", "a", "--size", "9,9"), ("floor", "new", "b", "--from", "a"), ("floor", "move", "b", 0), ("floor", "rename", "b", "c"), ("project", "effect", "add", "e"), ("project", "effect", "remove", "e"), ("floor", "delete", "a"),
	]
	states = [snapshot()]
	for s in steps:
		ok(*s)
		states.append(snapshot())
	for state in reversed(states[:-1]):
		ok("undo")
		assert snapshot() == state
	assert error(dfm("undo")) == "history_empty"
	for state in states[1:]:
		ok("redo")
		assert snapshot() == state
	assert error(dfm("redo")) == "history_empty"
	ok("undo")
	ok("floor", "set", "c", "loop.x=true")
	assert error(dfm("redo")) == "history_empty"
	number = next(e["number"] for e in ok("history", "--limit", 100)["entries"] if (e["command"] or "").startswith("slot swap"))
	ok("restore", number)
	assert snapshot() == states[3]
	ok("undo")
	assert ok("show", "c")["loop"]["x"]
	# プロジェクトの作成より前には戻せない
	other = root.with_name("other")
	assert raw("project", "new", other)[0] == 0 and error(raw("--project", other, "restore", 1)) == "history_empty"


def test_outside_change(root, ok, dfm, floor):
	edit(root, lambda f: setattr(f, "description", "手で直した"))
	assert error(dfm("undo")) == "file_changed"
	ok("floor", "set", floor, "loop.x=true")
	assert [e["source"] for e in ok("history")["entries"][:2]] == ["ai", "outside"]
	ok("undo")
	assert ok("show", floor)["description"] == "手で直した"
	ok("undo")
	assert ok("show", floor)["description"] == ""


def test_diff(ok, floor):
	ok("floor", "resize", floor, "--size", "9,6")
	changes = ok("diff")["files"][0]["changes"]
	assert changes[0] == {"path": "size", "before": [8, 6], "after": [9, 6]}
	assert next(c for c in changes if c["path"] == "cells")["count"] == 6


def test_history_limit(root, ok, floor, monkeypatch):
	monkeypatch.setattr(history, "LIMIT", 5)
	for i in range(8):
		ok("floor", "set", floor, f"description={i}")
	entries = ok("history")["entries"]
	assert len(entries) == 5
	ok("restore", entries[-1]["number"])
	assert ok("show", floor)["description"] == "2"
	objects = list((root / ".DungeonFloorMaster/history/objects").iterdir())
	assert len(objects) <= 8


def test_failed_save_keeps_files(root, dfm, floor, snapshot, monkeypatch):
	"""複数のファイルを書く途中で失敗したら、すべて元のまま残る。"""
	before, real, calls = snapshot(), os.replace, []

	def broken(old, new):
		if str(new).endswith(".json") and "DungeonFloors" in str(new):
			calls.append(new)
			if len(calls) == 2:
				raise OSError(28, "空き容量がありません")
		return real(old, new)
	monkeypatch.setattr(os, "replace", broken)
	assert error(dfm("floor", "new", "b", "--set", "test_set", "--size", "4,4")) == "write_failed"
	monkeypatch.undo()
	# 3 回目は、済んだ分を元に戻す置き換え
	assert len(calls) == 3 and snapshot() == before


def test_detects_change_after_read(root, floor):
	p = projects.Project(root)
	f = p.load("floor_001")
	edit(root, lambda g: setattr(g, "description", "先に変えた"))
	f.description = "後から変えた"
	p.save("floor_001", f)
	with pytest.raises(ToolError) as e:
		p.commit()
	assert e.value.code == "file_changed" and projects.Project(root).load("floor_001").description == "先に変えた"


def test_work(root, ok, dfm, floor, snapshot):
	assert ok("work", "show")["state"] == "active" and ok("work", "show")["automatic"]
	ok("work", "end")
	ok("work", "begin", "雛形を作成中")
	ok("work", "note", "壁を配置中")
	ok("floor", "set", floor, "loop.x=true")
	assert ok("history")["entries"][0]["work"]["text"] == "壁を配置中"
	work.release(root)
	before = snapshot()
	code, out = dfm("floor", "set", floor, "loop.x=false")
	assert code == 4 and out["errors"][0]["code"] == "work_released" and snapshot() == before
	assert ok("show", floor)["loop"]["x"]
	ok("work", "begin", "続き")
	ok("floor", "set", floor, "loop.x=false")
	ok("work", "end")
	assert error(dfm("work", "note", "x")) == "not_working"


def test_failed_command_does_not_start_work(ok, dfm, floor):
	ok("work", "end")
	dfm("floor", "set", floor, "x=1")
	ok("list")
	assert ok("work", "show")["state"] == "idle"


def test_lock(root, floor):
	with lock.exclusive(root):
		with pytest.raises(ToolError) as e:
			with lock.exclusive(root, 0.1):
				pass
	assert e.value.code == "busy"


def test_arguments(dfm, raw):
	for args in ((), ("nothing",), ("floor",), ("floor", "new"), ("slot", "set", "a", "roof", 1, "x"), ("floor", "new", "a", "--set", "test_set", "--size", "8")):
		code, out = dfm(*args)
		assert code == 2 and out["errors"][0]["code"] == "arguments"
	assert raw("capabilities")[1]["data"]["floor"]["slots"]["prop"] == [0, model.SLOTS["prop"]]


def test_large_project_is_fast(ok, dfm):
	import time
	ok("floor", "new", "big", "--set", "test_set", "--size", "128,128")
	start = time.perf_counter()
	ok("floor", "set", "big", "loop.x=true")
	assert time.perf_counter() - start < 1


def test_project_preview(dfm, ok, floor):
	"""解像度は画像の縦横比に、画角は見える範囲に効く。"""
	assert ok("list")["preview"] == {"size": [1920, 1080], "fov": 60}
	assert error(dfm("project", "preview")) == "arguments"
	assert error(dfm("project", "preview", "--fov", 10)) == "value_invalid"
	assert ok("project", "preview", "--size", "800x600")["fov"] == 60
	assert ok("project", "preview", "--fov", 75)["size"] == [800, 600]
	assert ok("list")["preview"] == {"size": [800, 600], "fov": 75}
	ok("undo")
	assert ok("list")["preview"] == {"size": [800, 600], "fov": 60}
	ok("slot", "set", floor, "floor", 1, "test_set/floor")
	ok("slot", "set", floor, "ceiling", 1, "test_set/ceiling")
	ok("cell", floor, "--rect", "0,0,8,6", "--use", "on")
	assert ok("render", "view", floor, "--cell", "3,2")["size"] == [720, 540]


def test_parts_shows_labels(ok, parts):
	"""表示用の名前とメモは、あるパーツにだけ付ける。"""
	path = parts / "parts.json"
	value = json.loads(path.read_text(encoding="utf-8"))
	value["parts"][0].update(name="レンガの壁", memo="通路に使う")
	path.write_text(json.dumps(value), encoding="utf-8")
	first, second = ok("parts")["parts"][:2]
	assert (first["part"], first["name"], first["memo"]) == ("test_set/wall", "レンガの壁", "通路に使う") and not {"name", "memo"} & {*second}
