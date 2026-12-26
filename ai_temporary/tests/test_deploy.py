"""バイナリ形式と、デプロイ。"""

import hashlib
import json
import shutil
import struct
import subprocess
import time
import zlib

import pytest
from conftest import ROOT, put_set
from dungeon_kit import daytime
from test_editing import SLOTS, randomize

from dungeon_floor_master.errors import ToolError
from dungeon_floor_master.files import deploy
from dungeon_floor_master.floor import binary, environment, model


def airs(floor):
	"""番号ごとに違う環境を持たせた、組み込み用の (環境, 演出)。奇数番だけに、2 種類の演出を付ける。"""
	made = [{"id": e, "name": f"{e} の名前", "memo": "説明", "time": ("clock", "custom", "night")[i % 3], "fog": {"end": 30 + i % 4}, "times": {"night": {"fog": {"color": f"#0000{i:02d}"}}},
		**({"screen": {"texture": ["葉", "b"][:i % 2 + 1], "motion": ("leaf", "snow")[i % 4 // 2], "size": [0.01, 0.055], "wind": -0.25}} if i % 2 else {})} for i, e in enumerate(floor.environments)]
	return environment.packed(environment.of_set("s", made), daytime.PRESETS)


def encoded(floor):
	return binary.encode(floor, *airs(floor))


def small():
	return model.Floor("a", 4, 4)


def rich(seed, width=9, height=7):
	"""でたらめに埋め、すべての場所にアニメーションと 3 種類の属性を付けたフロア。"""
	f = model.Floor(f"地下{seed}階 \U0001F3F0", width, height)
	f.slots = {k: [s and dict(s) for s in v] for k, v in SLOTS.items()}
	f.slots["prop"][2]["animation"], f.slots["floor"][1]["animation"] = "burn", ""
	f.slots["prop"].insert(5, None)
	f.slots["prop"].append(f.slots["prop"][0])
	randomize(f, seed)
	f.props = [p for p in f.props if p["slot"] != 5]
	f.loop, f.upper_wall, f.description = {"x": bool(seed & 1), "y": bool(seed & 2)}, 4, "説明"
	if seed % 3:
		f.outside = {"weights": {str(i): 1000 if i == 1 else i for i in range(1, seed % 3 + 1)}, "seed": [1, 2 ** 31 - 1][seed % 2]}
	for i, place in enumerate(model.PLACES):
		x, y = i % width, i // width
		f.grid["cells"][y][x] = 1
		f.faces[x, y, place] = {"animation": ["", "揺れ"][i % 2]}
	f.faces[0, 0, "floor"]["attributes"] = {"真": True, "偽": False, "整数": -7, "小数": 0.1, "大": 123456789012, "文字": "改行\n\"引用\"", "空": ""}
	f.faces[1, 1, "north"] = {"passable": True, "animation": "", "attributes": {"x": 1}}
	for i, p in enumerate(f.props):
		if i % 3:
			p["animation"] = ["", "", "burn"][i % 3]
	# 書き出す置物は、親子を解消し、番号を持たない
	f.props = [{**{k: v for k, v in p.items() if k != "id"}, "scale": [1.5, 0.64, 0.0125][i % 3]} for i, p in enumerate(f.props)]
	model.Floor.from_json(json.loads(json.dumps(f.to_json())))
	# 傾いた置物だけに付く姿勢
	for p in f.props[::4]:
		p.update(rotation=0, posture=[[-0.5, 0.5, 0.5, 0.5], [0, 0.7071, -0.7071, 0], [1, 0, 0, 0], [-0.0001, 0, 0, 1]][len(p) % 4])
	return f


def full():
	"""大きさ、スロット、置物、属性を、上限まで使ったフロア。"""
	f = model.Floor("full", 128, 128)
	f.loop, f.upper_wall = {"x": True, "y": True}, 15
	for kind, high in model.SLOTS.items():
		f.slots[kind] = [*([None] if kind != "prop" else []), *({"part": f"set/{kind}_{i}"} for i in range(0 if kind == "prop" else 1, high + 1))]
	f.environments += [str(i) for i in range(1, 16)]
	f.outside = {"weights": {str(i): 1000 for i in range(1, 16)}, "seed": 0}
	for y in range(128):
		for x in range(128):
			for g in model.GRIDS:
				f.grid[g][y][x] = 1 if g == "cells" else 3 if g.endswith("Turn") else 15
			f.faces[x, y, ("floor", *model.WALLS)[(x + y) % 5]] = {"attributes": {f"a{x % 9}": x * y, "text": f"t{y}"}}
	f.props = [{"slot": i % 255, "at": [i % 128, i // 128], "anchor": model.ANCHORS[i % 6], "offset": [-20, 0.01, 20], "rotation": 359.9, "scale": 3} for i in range(2000)]
	model.Floor.from_json(f.to_json())
	return f


FLOORS = {"small": small, "full": full, **{f"rich{i}": lambda i=i: rich(i) for i in range(6)}}


@pytest.mark.parametrize("name", FLOORS)
def test_binary_round_trip(name):
	floor = FLOORS[name]()
	start = time.perf_counter()
	data = encoded(floor)
	assert deploy.game_json(*binary.decode(data)) == {**deploy.game_json(floor, *airs(floor)), "description": ""}
	assert binary.encode(*binary.decode(data)) == data
	assert time.perf_counter() - start < 3


def test_sizes():
	"""仕様書の大きさのとおりになる。"""
	assert (binary.HEADER.size, binary.PROP.size, binary.ATTRIBUTE.size, binary.ANIMATION.size) == (28, 16, 14, 6) and binary.POSTURE.size == 12
	assert sorted(b for _, at, n in binary.BITS for b in range(at, at + n)) == [*range(45), *range(53, 57)]


def test_binary_rejects_damage():
	data = encoded(rich(1))
	for i in range(0, len(data), 7):
		with pytest.raises(ToolError):
			binary.decode(data[:i] + bytes([data[i] ^ 1]) + data[i + 1:])
	for bad in (b"", data[:-1], data + b"\0", data[:40]):
		with pytest.raises(ToolError):
			binary.decode(bad)
	# 版だけが違うもの
	body = data[:4] + struct.pack("<H", 1) + data[6:-4]
	with pytest.raises(ToolError, match="版"):
		binary.decode(body + struct.pack("<I", zlib.crc32(body)))


def test_binary_limits():
	floor = small()
	floor.faces[0, 0, "floor"] = {"attributes": {"a": "あ" * 30000}}
	with pytest.raises(ToolError) as e:
		encoded(floor)
	assert e.value.code == "limit"


def test_csharp_reads_the_same(tmp_path):
	"""仕様書だけをもとに書いた C# の読み取りが、JSON と同じ内容になる。"""
	if not shutil.which("dotnet"):
		pytest.skip("dotnet がありません")
	source, work = ROOT / "ai_temporary/tests/csharp", tmp_path / "csharp"
	shutil.copytree(source, work, ignore=shutil.ignore_patterns("bin", "obj"))
	built = subprocess.run(["dotnet", "build", str(work), "-c", "Release", "-o", str(tmp_path / "out"), "-nodeReuse:false", "-p:UseSharedCompilation=false"], capture_output=True, text=True, encoding="utf-8", errors="replace")
	assert built.returncode == 0, built.stdout + built.stderr
	args, floors = [], {}
	for name, make in FLOORS.items():
		floors[name] = make()
		(tmp_path / f"{name}.bytes").write_bytes(encoded(floors[name]))
		args += [str(tmp_path / f"{name}.bytes"), str(tmp_path / f"{name}.json")]
	run = subprocess.run(["dotnet", str(tmp_path / "out/FloorReader.dll"), *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
	assert run.returncode == 0, run.stderr
	for name, floor in floors.items():
		expected = {k: v for k, v in deploy.game_json(floor, *airs(floor)).items() if k not in ("type", "formatVersion", "description")}
		assert json.loads((tmp_path / f"{name}.json").read_text(encoding="utf-8")) == expected, name
	# 壊れたファイルは読まない
	good = encoded(small())
	(tmp_path / "bad.bytes").write_bytes(good[:-1] + bytes([good[-1] ^ 1]))
	assert subprocess.run(["dotnet", str(tmp_path / "out/FloorReader.dll"), str(tmp_path / "bad.bytes"), str(tmp_path / "bad.json")], capture_output=True).returncode != 0


#-----------------------------------------------------------
# コマンド

@pytest.fixture
def game(ok, tmp_path):
	"""2 つのフロアと、書き出し先。"""
	for name in ("地下1階", "b"):
		ok("floor", "new", name, "--set", "test_set", "--size", "6,6")
		for kind in ("wall", "floor", "ceiling"):
			ok("slot", "set", name, kind, 1, f"test_set/{kind}")
		ok("cell", name, "--rect", "1,1,3,3", "--use", "on")
	return tmp_path / "unity"


def files(folder):
	return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def test_deploy(ok, dfm, root, game, snapshot):
	before = snapshot()
	plan = ok("deploy", "--to", game, "--dry-run")
	assert plan["dryRun"] and len(plan["written"]) == 5 and not game.exists()
	ok("deploy", "--to", game)
	out = files(game)
	assert out.keys() == {"DungeonFloorList.json", "Floors/floor_001.json", "Floors/floor_001.bytes", "Floors/floor_002.json", "Floors/floor_002.bytes"}
	listing = json.loads(out["DungeonFloorList.json"])
	assert [f["id"] for f in listing["floors"]] == ["地下1階", "b"]
	assert listing["files"] == {k: hashlib.sha256(v).hexdigest() for k, v in out.items() if k != "DungeonFloorList.json"}
	# ゲーム用の形式には、パーツセットの項目を加えず、環境は、識別名の代わりに中身を書く
	made, source = json.loads(out["Floors/floor_001.json"]), json.loads((root / "DungeonFloors/Floors/floor_001.floor.json").read_text(encoding="utf-8"))
	assert source.pop("partSet") == "test_set" and source.pop("environments") == ["base"]
	zone, = made.pop("environments")
	assert zone == {k: v for k, v in environment.base().items() if k != "times"} and made == source
	assert deploy.game_json(*binary.decode(out["Floors/floor_001.bytes"])) == json.loads(out["Floors/floor_001.json"])
	assert snapshot() == before
	again = ok("deploy", "--to", game)
	assert again["written"] == again["removed"] == [] and files(game) == out


def test_deploy_removes_old_files(ok, game):
	ok("deploy", "--to", game)
	(game / "Floors/floor_001.json.meta").write_text("meta")
	(game / "Floors/mine.txt").write_text("x")
	assert ok("deploy", "--to", game, "--format", "binary")["removed"] == ["Floors/floor_001.json", "Floors/floor_002.json"]
	assert "json" not in json.loads((game / "DungeonFloorList.json").read_bytes())["floors"][0]
	ok("floor", "delete", "b")
	assert ok("deploy", "--to", game)["removed"] == ["Floors/floor_002.bytes"]
	assert files(game).keys() == {"DungeonFloorList.json", "Floors/floor_001.json", "Floors/floor_001.bytes", "Floors/floor_001.json.meta", "Floors/mine.txt"}


def test_deploy_some_floors(ok, dfm, game):
	ok("deploy", "--to", game, "--floors", "b")
	assert [f["id"] for f in json.loads((game / "DungeonFloorList.json").read_bytes())["floors"]] == ["b"]
	ok("deploy", "--to", game, "--floors", "地下1階", "--format", "json")
	listing = json.loads((game / "DungeonFloorList.json").read_bytes())
	assert [f["id"] for f in listing["floors"]] == ["地下1階", "b"] and len(listing["files"]) == 3
	before = files(game)
	ok("cell", "b", "--rect", "0,0,1,1", "--use", "on")
	ok("deploy", "--to", game, "--floors", "地下1階", "--format", "json")
	assert files(game) == before
	# 名前を入れ替えたフロアの片方だけを書き出すと、識別名が重なる
	ok("floor", "rename", "b", "c")
	ok("floor", "rename", "地下1階", "b")
	assert dfm("deploy", "--to", game, "--floors", "b")[1]["errors"][0]["code"] == "floor_id_duplicate"
	assert files(game) == before


def test_deploy_conflicts_write_nothing(ok, dfm, game):
	(game / "Floors").mkdir(parents=True)
	(game / "Floors/floor_002.json").write_text("mine")
	for change in (None, "edit"):
		if change:
			(game / "Floors/floor_002.json").unlink()
			ok("deploy", "--to", game)
			(game / "Floors/floor_002.json").write_text("edited")
			ok("cell", "地下1階", "--rect", "0,0,1,1", "--use", "on")
		before = files(game)
		code, out = dfm("deploy", "--to", game)
		assert code == 1 and out["errors"][0]["code"] == "deploy_conflict" and out["errors"][0]["issues"][0]["path"] == "Floors/floor_002.json"
		assert files(game) == before


@pytest.mark.parametrize("text", ["{}", "x", '{"type": "dungeonFloorList", "formatVersion": 1, "name": "a", "floors": [], "files": {"../a.json": "x"}}'])
def test_deploy_foreign_list(dfm, game, text):
	game.mkdir()
	(game / "DungeonFloorList.json").write_text(text)
	(game.parent / "a.json").write_text("keep")
	assert dfm("deploy", "--to", game)[0] == 1
	assert files(game) == {"DungeonFloorList.json": text.encode()} and (game.parent / "a.json").read_text() == "keep"


def test_deploy_stops(ok, dfm, game, parts, root):
	assert dfm("deploy", "--to", game / "x" / "y")[1]["errors"][0]["code"] == "path_invalid"
	assert dfm("deploy", "--to", root)[1]["errors"][0]["code"] == "path_invalid"
	assert dfm("deploy", "--to", root / "DungeonFloors/Floors")[1]["errors"][0]["code"] == "path_invalid"
	assert dfm("deploy")[0] == 2
	# 柱がないなどの警告では止めない
	ok("wall", "b", "2,2,north", "--slot", "1")
	assert dfm("deploy", "--to", game, "--dry-run")[1]["warnings"][0]["code"] == "pillar_missing"
	(parts / "parts.json").rename(parts / "x.json")
	code, out = dfm("deploy", "--to", game)
	assert code == 3 and out["errors"][0]["code"] == "check_failed" and out["errors"][0]["issues"] and not game.exists()
