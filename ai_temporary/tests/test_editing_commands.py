"""コマンドからの編集、apply、検査、地図画像。"""

import json
import re
import time

import pytest
from conftest import ROOT, air
from PIL import Image

NAME = "地下1階"


@pytest.fixture
def floor(ok):
	ok("floor", "new", NAME, "--set", "test_set", "--size", "20,20")
	for args in (("wall", 1, "test_set/wall"), ("wall", 2, "test_set/frame", "--door", "test_set/door"), ("wall", 3, "test_set/arch"), ("wall", 4, "test_set/wall_b"), ("floor", 1, "test_set/floor"), ("floor", 3, "test_set/floor_b"), ("ceiling", 1, "test_set/ceiling"), ("pillar", 1, "test_set/pillar"), ("prop", 0, "test_set/barrel"), ("prop", 1, "test_set/torch")):
		ok("slot", "set", NAME, *args)
	return NAME


def test_every_command_undoes(ok, floor, snapshot, tmp_path, parts):
	"""すべての編集コマンドを使い、取り消すと元のファイルに戻る。"""
	air(parts, "z")
	(tmp_path / "m.txt").write_text("     +1+\n   9 1.1\n     +1+\n      9\n", encoding="utf-8")
	(tmp_path / "o.json").write_text(json.dumps({"type": "dungeonFloorOperations", "formatVersion": 1, "operations": [{"op": "cell", "rect": [12, 12, 2, 2], "use": True}, {"op": "environment swap", "a": 0, "b": 1}, {"op": "environment swap", "a": 0, "b": 1}, {"op": "floor set", "items": {"upperWall": 1}}]}), encoding="utf-8")
	steps = [
		("cell", floor, "--rect", "0,0,6,6", "--use", "on"), ("wall", floor, "2,2,north", "3,3,east", "--slot", "2"), ("wall", floor, "--around", "1,1,3,3", "--slot", "1"), ("wall", floor, "1,1,north", "--slot", "1", "--one-side"),
		("wall", "mix", floor, "--rect", "0,0,6,6", "--from", "1", "--to", "1:1,4:1"), ("ground", floor, "--rect", "5,5,1,1", "--slot", "0"), ("ground", "mix", floor, "--rect", "0,0,6,6", "--from", "1", "--to", "3", "--seed", "1"),
		("ceiling", floor, "--rect", "0,0,1,1", "--turn", "2"), ("ceiling", "mix", floor, "--rect", "1,0,5,5", "--from", "1", "--to", "0"), ("pillar", floor, "3,3", "--slot", "1"), ("pillar", floor, "--one-side", "5,5,NE", "--slot", "1"),
		("pillar", "auto", floor, "--slot", "1", "--ratio", "0.5"), ("prop", "add", floor, "2,2", "--slot", "0", "--offset", "-1,0,1.5", "--rotation", "-30"), ("prop", "add", floor, "0,0", "--slot", "1", "--anchor", "west", "--animation", ""),
		("prop", "set", floor, "2,2", "--scale", "0.5"), ("prop", "remove", floor, "2,2", "--index", "0"), ("face", "set", floor, "1,1,west", "2,2,floor", "message=文字", "damage=5"), ("face", "set", floor, "1,1,west", "--passable", "off", "--unset", "attributes.damage"),
		("copy", floor, "--rect", "0,0,3,3", "--to", "10,10", "--rotate", "90", "--flip", "x"), ("draw", floor, "--file", tmp_path / "m.txt"), ("apply", floor, "--file", tmp_path / "o.json"), ("zone", floor, "--rect", "0,0,2,2", "--set", "1"),
	]
	states = [snapshot()]
	for s in steps:
		assert "history" in ok(*s), s
		states.append(snapshot())
	data = ok("show", floor, "1,1")
	assert data["faces"]["west"] == {"attributes": {"message": "文字"}, "passable": False} and data["passable"]["west"] is False
	for state in reversed(states[:-1]):
		ok("undo")
		assert snapshot() == state


def test_apply_is_all_or_nothing(ok, dfm, floor, snapshot, tmp_path):
	path, before = tmp_path / "o.json", snapshot()
	good = {"op": "cell", "rect": [0, 0, 2, 2], "use": True}
	for bad, code in (({"op": "wall", "faces": [[9, 9, "north"]], "slot": 1}, "cell_unused"), ({"op": "x"}, "arguments"), ({}, "arguments"), ({"op": "cell", "rect": "0,0,1,1", "use": True}, "arguments")):
		path.write_text(json.dumps({"type": "dungeonFloorOperations", "formatVersion": 1, "operations": [good, bad]}), encoding="utf-8")
		status, out = dfm("apply", floor, "--file", path)
		assert status == 1 + (code == "arguments") and out["errors"][0]["code"] == code and out["errors"][0]["target"] == "operations[1]"
	assert snapshot() == before


def test_specification_example(ok, dfm, floor, tmp_path):
	"""仕様書の apply の例と、文字の地図を、そのまま使える。"""
	text = (ROOT / "documents/05-Commands.md").read_text(encoding="utf-8")
	value = next(v for v in map(json.loads, re.findall(r"```json\n(.*?)```", text, re.S)) if v.get("type") == "dungeonFloorOperations")
	ok("slot", "swap", floor, "prop", 1, 2)
	(tmp_path / "o.json").write_text(json.dumps(value), encoding="utf-8")
	assert len(ok("apply", floor, "--file", tmp_path / "o.json")["results"]) == 3
	picture = re.search(r"```text\n(     \+.*?)```", text, re.S)[1].replace("N", ".").replace("=1#", ".1#")
	(tmp_path / "m.txt").write_text(picture, encoding="utf-8")
	ok("draw", floor, "--file", tmp_path / "m.txt")
	assert ok("map", floor, "--rect", "0,0,5,4")["map"].rstrip() == picture.split("\n\n")[0].rstrip()


def test_copy_between_floors(ok, dfm, floor):
	ok("cell", floor, "--rect", "0,0,2,2", "--use", "on")
	ok("floor", "new", "b", "--set", "test_set", "--size", "5,5")
	ok("copy", floor, "--rect", "0,0,2,2", "--to", "1,1", "--to-floor", "b")
	assert ok("show", "b", "1,1")["west"] == {"slot": 1, "part": "test_set/wall"}


def test_check_groups(ok, dfm, floor):
	code, out = dfm("cell", floor, "--rect", "0,0,20,1", "--use", "on", "--wall", "0")
	w = out["warnings"][0]
	assert code == 0 and (w["code"], w["count"], len(w["places"])) == ("outer_wall_missing", 42, 10)
	code, out = dfm("check", floor, "--all")
	assert code == 3 and len(out["data"]["issues"][0]["places"]) == 42
	# すでにある問題は、次の変更では知らせない
	assert not dfm("floor", "set", floor, "loop.y=false", "description=a")[1]["warnings"]


def test_plan(ok, dfm, floor, tmp_path):
	ok("cell", floor, "--rect", "0,0,5,5", "--use", "on")
	ok("ground", floor, "--rect", "1,1,1,1", "--slot", "0")
	data = ok("render", "plan", floor, "--rect", "0,0,5,5", "--size", "40", "--out", tmp_path / "a.png")
	image = Image.open(data["file"])
	assert image.size == (256, 256)
	# 1,1 は穴。画像は北が上
	assert image.getpixel((28 + 60, 28 + 3 * 40 + 20)) == (0x3A, 0x3F, 0x4A) and image.getpixel((28 + 60, 28 + 60)) == (0xFF, 0xFD, 0xF6)
	assert ok("render", "plan", floor)["file"].endswith("floor_001_plan.png")
	assert dfm("render", "plan", floor, "--size", "500")[1]["errors"][0]["code"] == "value_invalid"


def test_largest_floor_is_fast(ok, floor):
	ok("floor", "resize", floor, "--size", "128,128")
	start = time.perf_counter()
	ok("cell", floor, "--rect", "0,0,128,128", "--use", "on")
	ok("wall", floor, "--around", "10,10,50,50", "--slot", "1")
	ok("pillar", "auto", floor, "--slot", "1")
	edits = (time.perf_counter() - start) / 3
	start = time.perf_counter()
	ok("check", floor)
	print(f"\n128×128: 編集 {edits:.2f} 秒、検査 {time.perf_counter() - start:.2f} 秒")
	assert edits < 2
