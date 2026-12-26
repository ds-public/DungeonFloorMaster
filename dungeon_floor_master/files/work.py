"""AI の作業状態。人間に見せるためのもので、ファイルを守るロックとは別に扱う。

状態は idle（作業なし）、requested（画面の答えを待っている）、active（作業中）、refused（画面で断られた）、
released（人間が強制解除した）のどれか。画面を開いている間は、画面が答えてから作業中になる。
"""

import datetime
import time
import uuid

from ..errors import ToolError
from . import STATE, jsonio, lock, working

STATES = ("idle", "requested", "active", "refused", "released")
WAIT = 90		# 画面の答えを待つ時間（秒）
IDLE = {"type": "dungeonFloorWork", "formatVersion": 1, "state": "idle"}


def path(root):
	return root / STATE / "work.json"


def now():
	return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def read(root):
	"""壊れている場合は、作業していないものとして扱う。"""
	try:
		value = jsonio.load(path(root))
	except ToolError:
		return dict(IDLE)
	return value if isinstance(value, dict) and value.get("state") in STATES else dict(IDLE)


def _write(root, value):
	jsonio.commit({path(root): jsonio.dumps(value).encode("utf-8")})
	if value["state"] == "active":
		working.mark(root)
	elif value["state"] == "idle":
		working.unmark(root)
	return value


def _new(text, automatic, state="active"):
	at = now()
	return {**IDLE, "state": state, "id": uuid.uuid4().hex[:12], "text": text, "started": at, "updated": at, "automatic": automatic}


def begin(root, text, automatic=False, wait=WAIT):
	"""作業を始める。画面を開いていれば、未保存の変更の扱いを人間が決めるまで待つ。"""
	if read(root)["state"] != "active" and lock.screen(root):
		return _request(root, text, automatic, wait)
	return _write(root, _new(text, automatic))


def enter(root, text):
	"""変更するコマンドの前に呼ぶ。作業を始めておらず、画面を開いていれば、画面の答えを待って始める。始めたら True。"""
	ensure(root)
	if read(root)["state"] == "active" or not lock.screen(root):
		return False
	value = _request(root, text, True, WAIT)
	# ほかのコマンドが始めた作業は、自分のものとして終えない
	return value["automatic"] and value["text"] == text


def expired(value):
	"""答えを待つコマンドが、途中で終わったまま残した要求か。"""
	return value.get("until", 0) < time.time()


def _request(root, text, automatic, wait):
	limit = time.time() + wait
	with lock.exclusive(root):
		value = read(root)
		# ほかのコマンドが先に尋ねていれば、その答えを待つ
		if value["state"] != "requested" or expired(value):
			value = _write(root, {**_new(text, automatic, "requested"), "until": limit + 2})
	number = value["id"]
	try:
		while True:
			value = read(root)
			if value["state"] == "active":
				return value
			if value["state"] != "requested" or value["id"] != number:
				raise ToolError("work_refused", value.get("reason") or "画面で、作業の開始が取り消されました。利用者に確かめてから、やり直してください")
			if not lock.screen(root):
				# 答える前に画面を閉じた
				answer(root, number, "active")
				continue
			if time.time() > limit:
				raise ToolError("work_waiting", f"画面に未保存の変更の確認を出しましたが、{wait:.0f} 秒待っても答えがありません。画面で答えるか保存するよう利用者に伝えてから、やり直してください")
			time.sleep(.1)
	except BaseException:
		answer(root, number, "idle")
		raise


def answer(root, number, state, **marks):
	"""まだ答えを待っている要求に答える。取り下げられていれば何もせず False を返す。"""
	with lock.exclusive(root):
		value = read(root)
		if value["state"] != "requested" or value.get("id") != number:
			return False
		value.pop("until", None)
		_write(root, {**IDLE, "updated": now()} if state == "idle" else {**value, "state": state, "started": now(), "updated": now(), **marks})
	return True


def note(root, text):
	value = read(root)
	if value["state"] != "active":
		raise ToolError("not_working", "作業中ではありません。先に dfm work begin を実行してください")
	return _write(root, {**value, "text": text, "updated": now()})


def end(root):
	"""終えた作業の内容を返す。作業中でなければ None。"""
	value = read(root)
	if value["state"] in ("idle", "requested"):
		return None
	_write(root, {**IDLE, "updated": now()})
	return value if value["state"] == "active" else None


def release(root):
	"""人間による強制解除。AI は begin からやり直すまで変更できない。"""
	value = read(root)
	if value["state"] == "active":
		_write(root, {**value, "state": "released", "updated": now()})


def ensure(root):
	"""AI が変更してよいかを確かめる。"""
	if read(root)["state"] == "released":
		raise ToolError("work_released", "人間が作業中の表示を強制解除したため、変更できません。利用者に伝えてから、dfm work begin でやり直してください")


def touch(root, text):
	"""変更を保存する直前に呼ぶ。作業を始めていなければ始め、更新時刻を記録する。"""
	ensure(root)
	value = read(root)
	return _write(root, _new(text, True)) if value["state"] != "active" else _write(root, {**value, "updated": now()})


def idle(root):
	"""人間が変更してよいかを確かめる。"""
	if read(root)["state"] == "active":
		raise ToolError("working", "AI が作業中のため、変更できません")
