"""1 グリッドに置ける置物の最大数。"""

import json

import pytest

from conftest import enter_set
from dungeon_floor_master.floor import model


def settings(root):
	return root / "DungeonFloors" / "DungeonFloors.json"


@pytest.fixture
def small(tmp_path, parts, raw):
	"""最大数が 4 のプロジェクト。1,1 に 4 個ある。"""
	folder = tmp_path / "small"
	assert raw("project", "new", folder, "--max-props", 4)[0] == 0
	enter_set(folder, parts)
	def run(*args):
		return raw("--project", folder, *args)
	for args in (("floor", "new", "B1F", "--set", "test_set", "--size", "6,6"), *[("slot", "set", "B1F", k, 1, f"test_set/{k}") for k in ("wall", "floor", "ceiling")], ("cell", "B1F", "--rect", "0,0,6,6", "--use", "on"), ("slot", "set", "B1F", "prop", 0, "test_set/barrel"), *[("prop", "add", "B1F", "1,1", "--slot", 0)] * 4):
		code, out = run(*args)
		assert code == 0, out
	run.root = folder
	return run


def test_new_project(tmp_path, root, raw, ok):
	assert json.loads(settings(root).read_text(encoding="utf-8"))["maxPropsPerCell"] == 16 and ok("list")["maxPropsPerCell"] == 16
	for value, code in ((3, 1), (65, 1), (4, 0), (64, 0)):
		found, out = raw("project", "new", tmp_path / f"p{value}", "--max-props", value)
		assert bool(found) == bool(code), out
		assert (tmp_path / f"p{value}").exists() != bool(code)


def test_old_project(root, ok):
	"""項目のない、以前のプロジェクトは 16 個とする。"""
	path = settings(root)
	value = json.loads(path.read_text(encoding="utf-8"))
	del value["maxPropsPerCell"]
	path.write_text(json.dumps(value), encoding="utf-8")
	assert ok("list")["maxPropsPerCell"] == model.CROWD_DEFAULT


@pytest.mark.parametrize("value", [3, 65, "16", 16.5, True, None])
def test_bad_value(root, dfm, value):
	path = settings(root)
	data = json.loads(path.read_text(encoding="utf-8"))
	path.write_text(json.dumps({**data, "maxPropsPerCell": value}), encoding="utf-8")
	assert dfm("list")[1]["errors"][0]["code"] == "format_invalid"


def test_full(small):
	"""足す、移す、子として付ける、写すのどれでも、最大数を超えさせない。"""
	def refused(*args):
		code, out = small(*args)
		assert code and out["errors"][0]["code"] == "props_full", out
	shown = small("show", "B1F", "1,1")[1]["data"]
	assert (len(shown["props"]), shown["maxProps"]) == (4, 4)
	refused("prop", "add", "B1F", "1,1", "--slot", 0)
	refused("prop", "add", "B1F", "--parent", 1, "--slot", 0)
	refused("prop", "copy", "B1F", "--id", 1)
	assert small("prop", "add", "B1F", "2,1", "--slot", 0)[0] == 0
	# 子と合わせて超えるなら、1 つも複製しない
	for args in (("add", "B1F", "3,1", "--slot", 0), ("add", "B1F", "--parent", 6, "--slot", 0), ("add", "B1F", "3,1", "--slot", 0)):
		assert small("prop", *args)[0] == 0
	refused("prop", "copy", "B1F", "3,1")
	assert len(small("show", "B1F", "3,1")[1]["data"]["props"]) == 3
	refused("prop", "copy", "B1F", "3,1", "--to", "1,1")
	# 元のグリッドに空きがなくても、置く先に空きがあれば複製する
	code, out = small("prop", "copy", "B1F", "--id", 6, "--to", "4,1")
	assert code == 0 and out["data"]["copied"] == 2, out
	refused("prop", "set", "B1F", "2,1", "--to", "1,1")
	refused("prop", "set", "B1F", "2,1", "--parent", 1)
	# 数が増えない変更と、いっぱいのグリッドの複製は行える
	assert small("prop", "set", "B1F", "1,1", "--rotation", 90)[0] == 0
	assert small("copy", "B1F", "--rect", "1,1,1,1", "--to", "3,3")[0] == 0
	assert len(small("show", "B1F", "3,3")[1]["data"]["props"]) == 4
	code, out = small("prop", "remove", "B1F", "1,1", "--index", 0)
	assert code == 0, out
	assert small("prop", "add", "B1F", "1,1", "--slot", 0)[0] == 0


def test_over(small):
	"""ファイルを直接書いて超えたものは、検査で見つかり、減らせる。"""
	path = settings(small.root).parent / "Floors" / "floor_001.floor.json"
	value = json.loads(path.read_text(encoding="utf-8"))
	value["props"] += [{**value["props"][0], "id": i} for i in (50, 51)]
	path.write_text(json.dumps(value), encoding="utf-8")
	issues = [i for i in small("check")[1]["data"]["issues"] if i["code"] == "props_over"]
	assert issues and "4 個" in issues[0]["message"]
	code, out = small("prop", "remove", "B1F", "1,1", "--index", 0)
	assert code == 0, out
