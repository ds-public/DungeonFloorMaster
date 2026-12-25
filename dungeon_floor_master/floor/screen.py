"""画面全体の演出。画面の最も手前に、葉、雪、胞子などを重ねる。

動かし方ごとに合う大きさや数が違うため、省いた項目は、動かし方に合わせた値で補う。
"""

from . import environment, fields

MOTIONS = ("leaf", "snow", "spore")
TEXTURES = 8
NEED = ("texture", "motion")
# (種類, 範囲)
SPEC = {
	"density": ("integer", (1, 300)),
	"size": ("pair", (0.001, 0.5)),
	"speed": ("number", (0, 5)),
	"wind": ("number", (-3, 3)),
	"color": ("color", None),
	"glow": ("number", (0, 5)),
}
KEYS = (*NEED, *SPEC)
# 動かし方を変えたときに、合う値へ変える項目
SUITED = ("density", "size", "glow")
DEFAULTS = {
	"leaf": {"density": 30, "size": [0.025, 0.1], "speed": 1, "wind": 0.15, "color": "#FFFFFF", "glow": 0},
	"snow": {"density": 180, "size": [0.01, 0.055], "speed": 1, "wind": 0.1, "color": "#FFFFFF", "glow": 0},
	"spore": {"density": 50, "size": [0.03, 0.12], "speed": 1, "wind": 0.05, "color": "#FFFFFF", "glow": 1.2},
}


def check(value, issues, path="screen"):
	if not fields.keys(value, path, NEED, SPEC, issues):
		return
	names = value["texture"]
	if not isinstance(names, list) or not 1 <= len(names) <= TEXTURES or len({str(v) for v in names}) != len(names):
		fields.problem(issues, f"{path}.texture", f"絵の名前を、重複なしで 1～{TEXTURES} 個並べてください")
	else:
		for i, name in enumerate(names):
			environment.check_value("texture", None, name, f"{path}.texture[{i}]", issues)
	environment.check_value("choice", MOTIONS, value["motion"], f"{path}.motion", issues)
	for k, (kind, limit) in SPEC.items():
		if k not in value:
			continue
		if kind != "pair":
			environment.check_value(kind, limit, value[k], f"{path}.{k}", issues)
		elif not isinstance(value[k], list) or len(value[k]) != 2:
			fields.problem(issues, f"{path}.{k}", "[ 小, 大 ] の 2 つの数値にしてください")
		elif all([fields.number(v, f"{path}.{k}[{i}]", *limit, issues) for i, v in enumerate(value[k])]) and value[k][0] > value[k][1]:
			fields.problem(issues, f"{path}.{k}", "小、大の順に並べてください")


def full(value):
	"""省いた項目を補い、順番を揃える。"""
	base = DEFAULTS[value["motion"]]
	return {"texture": list(value["texture"]), "motion": value["motion"], **{k: list(v) if isinstance(v := value.get(k, base[k]), list) else v for k in SPEC}}


def changed(old, given):
	"""今の設定に、指定した項目を重ねる。動かし方を変えるときは、指定のない数、大きさ、光を、その動きに合わせる。"""
	out = {**(old or {}), **given}
	if old and out["motion"] != old["motion"]:
		out = {k: v for k, v in out.items() if k in given or k not in SUITED}
	return out
