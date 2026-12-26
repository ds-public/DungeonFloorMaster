"""画面の状態と編集。

編集した内容はメモリにだけ持ち、保存を選んだときにファイルへ書く。files が画面の内容、disk が最後に読み書きした
ファイルの内容で、どちらも {パス: バイト列} とする。操作のたびに files の前後を steps に残し、元に戻すときに使う。
"""

import json
from dataclasses import dataclass

from dungeon_kit import daytime
from PySide6.QtCore import QObject, QTimer, Signal

from ..cli import main as cli
from ..errors import ToolError
from ..files import backup, changes, jsonio, lock, project as projects, view as views, work
from ..files.project import FLOORS, INDEX, SUFFIX
from ..floor import cells, compare, family, inspect, model, operations, partset, region, rules
from ..layout.walk import Walker, places

POLL, CHECK, REMEMBER = 500, 300, 400
STAIRS, NONE = ("stairsUp", "stairsDown"), -1
CARRY = "application/x-dungeon-floor-master-prop"		# 一覧からドラッグしているパーツの、データの種類
SPACES = ("cell", "unused", "select")		# 「空間」の中の「作成」「削除」「選択」。パーツを置かない道具
SWAPS = ("wall", "floor", "ceiling", "pillar", "stairs", "zone")		# 一覧からプレビューへドラッグして、同じ種類のパーツを交換する道具
STEPS = 200			# 元に戻せる操作の数
BACKUPS, BACKUP = (0, 5, 10, 30, 60), 10		# 未保存の変更のバックアップを残す間隔（分）の選択肢と、既定。0 は残さない


@dataclass
class Step:
	"""1 回の操作。before と after は、操作の前後の files。outside は、AI など画面の外での変更のまとまり。"""

	before: dict
	after: dict
	text: str
	outside: str | None = None


def summary(steps, floor):
	"""履歴に残す文。"""
	name, values = steps[0]
	text = f"{name} {floor.id} {json.dumps(values, ensure_ascii=False)}"
	return (text if len(steps) == 1 else f"{text} ほか {len(steps) - 1} 件")[:200]


class Session(QObject):
	projectChanged = Signal()			# フロアの一覧、設定、パーツ
	floorOpened = Signal()				# 別のフロアを開いた
	floorChanged = Signal(object)		# 変わったグリッド。None は全体
	outsideChanged = Signal(object)		# 画面の外で変わったグリッド
	selectionChanged = Signal()
	toolChanged = Signal()
	moved = Signal()					# 現在地か向き
	walked = Signal()			# 歩いて、別のグリッドへ移った
	doorsChanged = Signal()
	saved = Signal()					# 操作の履歴か、未保存の変更の有無が変わった
	workChanged = Signal()
	asked = Signal()					# AI が作業を始めようとして、答えを待っている
	checked = Signal()
	movesChanged = Signal()
	failed = Signal(str)
	notice = Signal(str)
	clockChanged = Signal()				# プレビューの時間帯

	def __init__(self, root):
		super().__init__()
		self.tool, self.numbers, self.turn = "select", {"wall": 1, "floor": 1, "ceiling": 1, "pillar": 1, "prop": 0, "stairs": 0, "zone": 0}, 0		# stairs の NONE は「なし」
		self.one_side, self.anchor = False, "floor"
		self.space = self.tool		# 「空間」の中で最後に選んだもの
		self.follow = True		# 空間を作ったグリッドやパーツを置いたグリッドへ、プレイヤーを移すか
		self.clip = None		# コピーした (フロアの識別名, 範囲, その時のフロア)
		self.queue, self.error, self.issues, self.moves = [], None, [], None
		self.files, self.disk, self.steps, self.at, self.mark, self.presence = {}, {}, [], 0, 0, None
		self.pitch, self.distance, self.clock = 0.0, None, daytime.DEFAULT
		self.saver = QTimer(self, singleShot=True, interval=1, timeout=self.flush)
		self.checker = QTimer(self, singleShot=True, interval=CHECK, timeout=self.check)
		self.keeper = QTimer(self, singleShot=True, interval=REMEMBER, timeout=self.remember)
		self.poller = QTimer(self, interval=POLL, timeout=self.poll)
		self.guarder, self.minutes = QTimer(self, interval=BACKUP * 60000, timeout=self.backup), BACKUP
		self._clear()
		self.open(root)

	def _clear(self):
		self.name = self.floor = self.view = self.walker = self.shown = None
		# rect が None なら、何も選んでいない。marked は、歩いて付いてきただけでなく、選んだものか
		self.rect, self.place, self.prop, self.marked = None, None, None, False

	#-----------------------------------------------------------
	# 開く、読み直す

	def open(self, root):
		"""プロジェクトを開き、最後に見ていた場所に戻す。未保存の変更は捨てる。"""
		project = projects.Project(projects.find(root))
		project.settings
		if self.presence and project.root != self.root:
			fresh = lock.Presence(project.root)
			self.presence.close()
			self.presence = fresh
		self.queue.clear()
		self.project, self.root = project, project.root
		# steps の中の、今の位置と、最後に保存した位置。保存した位置に戻れなくなったら None
		self.steps, self.at, self.mark = [], 0, 0
		self.disk = self._scan()
		self.files = dict(self.disk)
		# この画面で残したか読み込んだバックアップの内容。なければ None
		self.kept = None
		self.work = work.read(self.root)
		self.stamp = self._stamp()
		self.hold(None)
		self._clear()
		try:
			found = views.read(project)
		except ToolError:
			found = None
		floors = project.settings["floors"]
		self.projectChanged.emit()
		self.workChanged.emit()
		if found:
			self.pitch, self.distance, self.clock = found["pitch"], found["distance"], found["clock"]
			self.clockChanged.emit()
		for name in ([found["floor"]] if found else []) + floors:
			if self.open_floor(name, found if found and name == found["floor"] else None):
				break
		else:
			self.floorOpened.emit()

	def start(self):
		"""AI の動きを調べ始める。同じプロジェクトを別の画面で開いていたら、ToolError になる。"""
		self.presence = lock.Presence(self.root)
		self.poller.start()
		self.guard(self.minutes)

	def guard(self, minutes):
		"""バックアップの間隔（分）を変える。0 なら、残さない。選べない値は、既定とみなす。"""
		self.minutes = minutes if minutes in BACKUPS else BACKUP
		self.guarder.setInterval(self.minutes * 60000)
		if self.presence is None or not self.minutes:
			self.guarder.stop()
		else:
			self.guarder.start()

	def close(self):
		self.flush()
		if not self.dirty:
			self._drop_backup()
		self.remember()
		for timer in (self.saver, self.checker, self.keeper, self.poller, self.guarder):
			timer.stop()
		if self.presence:
			self.presence.close()
			self.presence = None

	def _scan(self):
		"""今のファイルの内容。"""
		data = self.project.data
		return {p: p.read_bytes() for p in (data / INDEX, *sorted((data / FLOORS).glob("*" + SUFFIX))) if p.is_file()}

	def _use(self, files):
		"""画面の内容を替える。プロジェクトは、ファイルと違うものを下書きとして見る。"""
		self.files = files
		self.project.pending = {p: files.get(p) for p in {*files, *self.disk} if files.get(p) != self.disk.get(p)}

	def open_floor(self, name, found=None):
		self.flush()
		try:
			floor = self.project.load(name)
		except ToolError as e:
			self.fail(e)
			return False
		self.name, self.floor, self.shown = name, floor, self.files.get(self.project.path(name))
		self.view = rules.View(floor, self.project.parts)
		cell = tuple(found["cell"]) if found else next(((x, y) for y in range(floor.height) for x in range(floor.width) if floor.used(x, y)), (0, 0))
		self.walker = Walker(self.view, cell, found["facing"] if found else "north", self.walker is not None and self.walker.ghost, found["openDoors"] if found else ())
		self.rect, self.place, self.prop, self.marked = [*cell, 1, 1], None, None, False
		self._only_parts()
		self._set_moves(None)
		self.floorOpened.emit()
		self.selectionChanged.emit()
		self.check()
		self.keeper.start()
		return True

	def _stamp(self):
		"""ファイルが変わったかを、安く調べるための値。"""
		out = {}
		paths = [self.project.data / projects.INDEX, *(self.project.data / projects.FLOORS).glob("*" + projects.SUFFIX)]
		try:
			paths += [self.project.data / s["path"] / "parts.json" for s in self.project.settings["partSets"]]
		except ToolError:
			pass
		for path in paths:
			try:
				stat = path.stat()
				out[path] = stat.st_mtime_ns, stat.st_size
			except OSError:
				out[path] = None
		return out

	def poll(self):
		"""AI の作業状態と、画面の外での変更を調べる。"""
		if self.queue:
			return
		found = work.read(self.root)
		if found["state"] == "requested" and work.expired(found):
			work.answer(self.root, found["id"], "idle")
			found = work.read(self.root)
		# 最後の変更と作業の終わりが同時に見つかっても、その作業の変更とみなす
		maker = found if found["state"] == "active" else self.work if self.work["state"] == "active" else None
		if found != self.work:
			self.work = found
			self.workChanged.emit()
		if found["state"] == "requested":
			self.asked.emit()
		stamp = self._stamp()
		if stamp != self.stamp:
			old, self.stamp = self.stamp, stamp
			self._outside({p for p in {*old, *stamp} if old.get(p) != stamp.get(p)}, maker)

	def _outside(self, paths, maker=None):
		"""外で変わったファイルを読み直す。画面でも変えているものは、保存するときに確かめるため、画面の内容を残す。"""
		fresh, mine, files, kept = self._scan(), {*self.project.pending}, dict(self.files), False
		for path in {*fresh, *self.disk}:
			data = fresh.get(path)
			if data == self.disk.get(path):
				continue
			if path in mine and data != self.files.get(path):
				kept = True
				continue
			try:
				if data is not None:
					value = jsonio.parse(data, self.project.label(path))
					projects.check(value, self.project.label(path)) if path.name == INDEX else model.Floor.from_json(value, self.project.label(path))
			except ToolError as e:
				# 書きかけや壊れたファイルでは、今の内容を保つ
				self.fail(e)
				continue
			for group in (self.disk, files):
				if data is None:
					group.pop(path, None)
				else:
					group[path] = data
		if files != self.files:
			self._push(files, f"AI の作業: {maker.get('text', '')}" if maker else "画面の外での変更", maker["id"] if maker else "outside")
		self._become(files, True, any(p.name == "parts.json" for p in paths))
		if kept:
			self.notice.emit("画面で変えているファイルが、外でも変わりました。保存するときに、どちらを残すかを確かめます")

	def _push(self, files, text, outside=None):
		"""操作を 1 つ残す。同じまとまりの外での変更は、1 つにする。"""
		last = self.steps[self.at - 1] if self.at else None
		if outside and last and last.outside == outside and self.at == len(self.steps):
			last.after = files
		else:
			if self.mark is not None and self.mark > self.at:
				self.mark = None
			self.steps[self.at:] = [Step(self.files, files, text, outside)]
			self.at += 1
			extra = len(self.steps) - STEPS
			if extra > 0:
				del self.steps[:extra]
				self.at -= extra
				self.mark = None if self.mark is None or self.mark < extra else self.mark - extra
		if files == self.disk:
			self.mark = self.at

	def _become(self, files, outside=False, parts=False):
		"""画面の内容を files に替え、変わった所を表示する。選択と視点は保つ。"""
		index = self.project.data / INDEX
		parts = parts or files.get(index) != self.files.get(index)
		self._use(files)
		if parts:
			self.project._parts = None
			self.projectChanged.emit()
		names = self.project.settings["floors"]
		if self.name not in names:
			self._clear()
			if not any(self.open_floor(n) for n in names):
				self.floorOpened.emit()
		elif parts or files.get(self.project.path(self.name)) != self.shown:
			try:
				floor = self.project.load(self.name)
			except ToolError as e:
				self.fail(e)
				return
			changed, moved = compare.cells(self.floor, floor), files.get(self.project.path(self.name)) != self.shown
			self.shown = files.get(self.project.path(self.name))
			self._show(floor, None if parts else changed)
			if outside and moved:
				self.outsideChanged.emit(changed or set())
		self.saved.emit()

	def usable(self, name):
		"""今のフロアで使えるもの（{セット名}/{名前}）か。セットが決まっていなければ、どれも使える。"""
		return self.floor is None or not self.floor.part_set or name.partition("/")[0] == self.floor.part_set

	#-----------------------------------------------------------
	# 編集

	@property
	def locked(self):
		return self.work["state"] == "active"

	def fail(self, error):
		self.error = error
		self.failed.emit(error.message)

	def edit(self, *steps, text=None):
		"""操作を順番に行い、1 件の変更として画面の内容に加える。結果の一覧を返し、失敗したら何も変えず None を返す。

		steps は (操作の名前, 値)。値の形は apply の JSON と同じ。
		"""
		if self.floor is None:
			return None
		walls = any(operations.OPERATIONS[n].walls for n, _ in steps)
		return self._change(lambda new: [operations.run(new, self.project.parts, n, v)[0] for n, v in steps], text or summary(steps, self.floor), walls)

	def hold(self, rect):
		"""範囲の今の中身を覚える。None なら忘れる。フロアは書き換えずに差し替えるため、写さなくてよい。"""
		self.clip = rect and (self.name, list(rect), self.floor)

	def put(self, to, rotate=0, flip=None):
		"""覚えた範囲を置く。覚えた後に、元の場所が変わっていてもよい。"""
		name, rect, source = self.clip
		home = name == self.name
		values = {"rect": rect, "to": list(to), "rotate": rotate, **({"flip": flip} if flip else {})}
		def act(new):
			before = family.crowds(new)
			result = region.copy_region(source, new, self.project.parts, home=home, **values)
			cells.check_crowd(new, before, self.project.parts)
			return [result]
		return self._change(act, summary([("copy", {**values, **({} if home else {"toFloor": self.floor.id})})], source))

	def _change(self, act, text, walls=False):
		"""act にフロアの写しを変えさせ、1 件の変更とする。"""
		new, self.error = self.floor.copy(), None
		try:
			work.idle(self.root)
			results = act(new)
			partset.guard(self.floor, new)
			known, found = (inspect.slots(f, self.project.parts) + inspect.families(f, self.project.parts) for f in (self.floor, new))
			bad = [i for i in found if i["level"] == "error" and i not in known]
			if bad:
				raise ToolError(bad[0]["code"], bad[0]["message"], bad[0]["target"])
		except ToolError as e:
			self.fail(e)
			return None
		self._apply(new, text, cells.shifted(new, self.floor, self.project.parts) if walls else [])
		return results

	def fit(self):
		"""壁の変更で合わなくなった置物の位置を直す。"""
		if self.moves:
			new = self.floor.copy()
			try:
				work.idle(self.root)
				cells.fit(new, self.moves)
			except ToolError as e:
				self.fail(e)
				return
			self._apply(new, f"置物 {len(self.moves)} 個の位置を合わせる {new.id}", [])

	def _apply(self, floor, text, moves):
		changed = compare.cells(self.floor, floor)
		if not changed and floor.to_json() == self.floor.to_json():
			return
		self.queue.append((self.name, floor, text))
		self._show(floor, changed)
		self._set_moves(moves)
		self.saver.start()

	def _set_moves(self, moves):
		self.moves = moves or None
		self.movesChanged.emit()

	def _show(self, floor, changed):
		"""表示を新しい内容にする。フロアの外になった選択は、中に戻す。選んでいた置物は、id で追う。"""
		mine = self.props_at(*self.rect[:2]) if self.prop is not None and self.rect else []
		mine = mine[self.prop]["id"] if self.prop is not None and self.prop < len(mine) else None
		self.floor = floor
		self.view = self.walker.view = rules.View(floor, self.project.parts)
		self._set_moves(None)
		if not floor.inside(*self.walker.at):
			self.walker.cell = tuple(min(v, n - 1) for v, n in zip(self.walker.at, (floor.width, floor.height)))
		x, y, w, h = self.rect or (0, 0, 0, 0)
		if x + w > floor.width or y + h > floor.height:
			self.rect, self.place, self.prop, self.marked = [*self.walker.at, 1, 1], None, None, False
		elif self.prop is not None:
			self.prop = next((i for i, p in enumerate(self.props_at(x, y)) if p["id"] == mine), None)
		self._only_parts()
		self.floorChanged.emit(changed)
		self.selectionChanged.emit()
		self.checker.start()

	def flush(self):
		"""表示を先に済ませた編集を、画面の内容に加える。ファイルには書かない。"""
		while self.queue:
			name, floor, text = self.queue.pop(0)
			path = self.project.path(name)
			try:
				self.project.save(name, floor)
			except ToolError as e:
				self.queue.clear()
				self.shown = None
				self._become(self.files)
				self.fail(e)
				return
			files = {**self.files, path: self.project.pending[path]}
			self._push(files, text)
			self._use(files)
			if name == self.name:
				self.shown = files[path]
			self.saved.emit()

	def command(self, *argv):
		"""コマンドを、画面の内容に対して実行する。結果を返し、失敗したら None を返す。"""
		self.flush()
		self.error = None
		project = projects.Project(self.root)
		# 履歴から戻すときは、未保存の変更を含めず、その時の状態にする
		project.pending = {} if argv[0] == "restore" else dict(self.project.pending)
		try:
			work.idle(self.root)
		except ToolError as e:
			self.fail(e)
			return None
		_, code, data, _, errors, _ = cli.execute([str(a) for a in argv], self.root, "human", project)
		if errors:
			e = errors[0]
			self.fail(ToolError(e["code"], e["message"], e.get("target"), e.get("issues")))
			return None
		files = {p: d for p, d in {**self.disk, **project.pending}.items() if d is not None}
		if files != self.files:
			self._push(files, " ".join(map(str, argv))[:200])
			self._become(files)
		return data

	#-----------------------------------------------------------
	# 元に戻す、保存する

	def _jump(self, to, files, empty):
		self.flush()
		self.error = None
		try:
			work.idle(self.root)
			if files is None:
				raise ToolError("history_empty", empty)
		except ToolError as e:
			self.fail(e)
			return False
		self.at = to
		self._become(files)
		return True

	def undo(self):
		self.flush()
		return self._jump(self.at - 1, self.steps[self.at - 1].before if self.at else None, "元に戻せる変更はありません。開く前の変更は、「プロジェクト設定」の「履歴」から戻せます")

	def redo(self):
		self.flush()
		return self._jump(self.at + 1, self.steps[self.at].after if self.at < len(self.steps) else None, "やり直せる変更はありません")

	def back(self, number):
		"""steps の number 番の操作をする前に戻す。"""
		return self._jump(number, self.steps[number].before if number < self.at else None, "その変更は、もう元に戻しています")

	@property
	def dirty(self):
		"""保存していない変更があるか。"""
		return bool(self.queue) or bool(self.project.pending)

	def unsaved(self):
		"""保存していない操作の番号。保存した位置から元に戻しているときは、空になる。"""
		return range(self.mark, self.at) if self.dirty and self.mark is not None else range(0)

	def save(self, force=False):
		"""画面の内容をファイルに書く。書けたら True。外でも変わっていれば、force でない限り書かない。"""
		self.flush()
		self.error = None
		if not self.dirty:
			return True
		steps = [self.steps[i].text for i in self.unsaved()]
		text = steps[0] if len(steps) == 1 else f"画面での編集 {len(steps)} 件: {steps[0]} ほか" if steps else "画面での編集"
		try:
			with lock.exclusive(self.root, 3):
				work.idle(self.root)
				project = projects.Project(self.root)
				project.pending = dict(self.project.pending)
				known = self._scan() if force else self.disk
				project.seen = {p: projects.digest(known[p]) for p in project.pending if p in known}
				changes.save(project, text[:200], "human")
		except (ToolError, OSError) as e:
			self.fail(e if isinstance(e, ToolError) else ToolError("io_failed", f"保存できません: {e}"))
			return False
		stamp, wrote = self._stamp(), dict(self.project.pending)
		for path, data in wrote.items():
			# 自分の保存を、外での変更と間違えない
			if path in stamp:
				self.stamp[path] = stamp[path]
			else:
				self.stamp.pop(path, None)
			if data is None:
				self.disk.pop(path, None)
			else:
				self.disk[path] = data
		self._use(self.files)
		self.mark = self.at
		self._drop_backup(True)
		self.keeper.start()
		self.saved.emit()
		return True

	def discard(self, outside=None):
		"""未保存の変更を捨てて、ファイルの内容にする。直後なら、元に戻すで取り戻せる。"""
		self.flush()
		if self.dirty:
			files = dict(self.disk)
			self._push(files, "未保存の変更の取り消し", outside)
			self._become(files)
		self._drop_backup()

	#-----------------------------------------------------------
	# バックアップ

	def backup(self):
		"""未保存の変更を残す。前のバックアップは上書きする。"""
		self.flush()
		pending = dict(self.project.pending)
		if not pending:
			self._drop_backup()
		elif pending != self.kept:
			try:
				backup.write(self.root, pending)
				self.kept = pending
			except (ToolError, OSError) as e:
				self.fail(ToolError("io_failed", f"バックアップを残せません: {getattr(e, 'message', e)}"))

	def _drop_backup(self, always=False):
		"""要らなくなったバックアップを消す。always でなければ、この画面で残したか読み込んだものだけを消す。"""
		if always or self.kept is not None:
			self.kept = None
			try:
				backup.drop(self.root)
			except OSError:
				# 残っても、保存した日時のほうが新しければ使わない
				pass

	def found_backup(self):
		"""最後に保存した後のバックアップがあれば、(その日時, 最後に保存した日時)。"""
		found = None if self.dirty else backup.newer(self.root, self.disk)
		return found and found[:2]

	def load_backup(self):
		"""バックアップを、未保存の変更として読み込む。"""
		at, _, pending = backup.newer(self.root, self.disk)
		try:
			for path, data in pending.items():
				if data is not None:
					value = jsonio.parse(data, self.project.label(path))
					projects.check(value, self.project.label(path)) if path.name == INDEX else model.Floor.from_json(value, self.project.label(path))
		except ToolError as e:
			self.fail(ToolError("backup_broken", f"バックアップを読み込めません: {e.message}", e.target))
			return False
		files = {p: d for p, d in {**self.disk, **pending}.items() if d is not None}
		self._push(files, f"{at:%m/%d %H:%M} のバックアップの読み込み")
		self._become(files)
		self.kept = pending
		return True

	def reread(self):
		"""外での変更を読み直し、画面の変更を捨てる。"""
		self.flush()
		self.disk, self.stamp = self._scan(), self._stamp()
		self.discard()

	def answer(self, allow, discard=False):
		"""AI の作業の開始に答える。作業を始めさせるときは、直ちに編集を止める。"""
		number = self.work.get("id")
		if not allow:
			work.answer(self.root, number, "refused", reason="画面で、作業の開始が取り消されました。利用者に確かめてから、やり直してください")
		elif work.answer(self.root, number, "active", unsaved="discarded" if discard else "none") and discard:
			self.discard(number)
		self.poll()

	def release(self):
		"""AI の作業状態を、人間が強制解除する。"""
		work.release(self.root)
		self.poll()

	def check(self):
		self.issues = inspect.everything(self.floor, self.project.parts) if self.floor else []
		self.checked.emit()

	#-----------------------------------------------------------
	# 選択と視点

	def props_at(self, x, y):
		"""グリッドにある置物。子は、最も上の親のグリッドにあるものとする。"""
		return [self.floor.props[i] for i in cells.at_cell(self.floor, [x, y])]

	def spots_at(self, x, y):
		"""props_at を、親子を解消した形で返す。"""
		return [self.view.flat[i] for i in cells.at_cell(self.floor, [x, y])]

	def area(self):
		"""操作の対象の範囲。何も選んでいなければ、現在地のグリッド。"""
		return self.rect or [*self.walker.at, 1, 1]

	def pick(self, number, go=True):
		"""id で指した置物を選ぶ。"""
		i = next(i for i, p in enumerate(self.floor.props) if p["id"] == number)
		at = family.roots(self.floor)[i]["at"]
		self.select([*at, 1, 1], None, cells.at_cell(self.floor, at).index(i), go)

	def copying(self, index, to=None):
		"""置物を子孫も含めて複製するときの、(1 グリッドの最大数を超えるか, マウスのそばに示す文)。to は置くグリッド。"""
		most = self.project.crowd
		full = family.crowded(self.floor, index, to, most) is not None
		return full, f"1 グリッドの最大数（{most} 個）を超えるため、複製できない" if full else "複製"

	def remove_prop(self, x, y, index):
		"""置物を、付いている子と一緒に消す。親があれば、続けて親を選ぶ。"""
		parent = self.props_at(x, y)[index].get("parent")
		done = self.edit(("prop remove", {"at": [x, y], "index": index}))
		if done and done[0]["removed"] > 1:
			self.notice.emit(f"付いていた子も合わせて、置物を {done[0]['removed']} 個消しました")
		if done and parent is not None:
			self.pick(parent, False)

	def select(self, rect, place=None, prop=None, go=True):
		"""1 グリッドを選んだときは、go でない場合を除き、プレビューの現在地も移す。"""
		self.rect, self.place, self.prop, self.marked = list(rect), place, prop, True
		self._only_parts()
		if go and rect[2:] == [1, 1] and self.floor.used(*rect[:2]) and tuple(rect[:2]) != self.walker.at:
			self.walker.cell = tuple(rect[:2])
			self.moved.emit()
		self.selectionChanged.emit()
		self.keeper.start()

	def _only_parts(self):
		"""空間だけの選択は、「空間」の「選択」でだけ残す。"""
		if self.tool != "select" and self.place is None and self.prop is None:
			self.rect, self.marked = None, False

	def go(self, cell):
		"""プレイヤーを移す。選んだものは変えない。"""
		if tuple(cell) != self.walker.at:
			self.walker.cell = tuple(cell)
			self.followed(False)

	def numbered(self, x, y, face):
		"""境界に壁があるか。「片側だけ」でなければ、隣のグリッドの側も見る。"""
		to = self.floor.neighbour(x, y, face)
		return self.floor.grid[face][y][x] or not self.one_side and to and self.floor.used(*to) and self.floor.grid[model.OPPOSITE[face]][to[1]][to[0]]

	def part(self):
		"""選んであるパーツの扱い。置物は prop、階段は stairs、ほかは fixed。グリッドや範囲だけの選択と、歩いて付いてきただけの選択では None。"""
		if self.floor is None or not self.marked or self.rect[2:] != [1, 1]:
			return None
		x, y = self.rect[:2]
		if self.prop is not None:
			if self.prop >= len(self.props_at(x, y)):
				return None
			return "stairs" if self.view.props[self.props_at(x, y)[self.prop]["slot"]] in STAIRS else "prop"
		if self.place is None or not self.floor.used(x, y):
			return None
		return "fixed" if (self.numbered(x, y, self.place) if self.place in model.WALLS else self.floor.grid[self.place][y][x]) else None

	def detailed(self):
		"""右の領域に、設定を表示するか。パーツのほか、「場所」で切り替えた、まだ何もない面も含む。"""
		return self.floor is not None and self.marked and self.rect[2:] == [1, 1] and (self.place is not None or self.prop is not None)

	def edit_with(self, step, places):
		"""step と一緒に、places の (X, Y, 面) に付いている置物を消す。子も消える。"""
		places = set(places)
		gone = [p["id"] for p in self.floor.props if "parent" not in p and (*p["at"], p["anchor"]) in places]
		done = self.edit(step, *(("prop remove", {"id": n}) for n in gone))
		if done and gone:
			self.notice.emit(f"付いていた置物 {sum(r['removed'] for r in done[1:])} 個も、一緒に消しました")
		return done

	def put_wall(self, faces, slot):
		"""壁を置く。slot が 0 なら、付いている置物も消す。"""
		sides = [tuple(f) for f in faces]
		if not self.one_side:
			sides += [(*to, model.OPPOSITE[f]) for x, y, f in faces if (to := self.floor.neighbour(x, y, f))]
		return self.edit_with(("wall", {"faces": [list(f) for f in faces], "slot": slot, **({"oneSide": True} if self.one_side else {})}), () if slot else sides)

	def put_pillar(self, x, y, place, slot):
		"""柱を変える。「片側だけ」でなければ、角を囲むグリッドのすべてを変える。"""
		return self.edit(("pillar", {"slot": slot, **({"oneSide": [x, y, place]} if self.one_side else {"corner": [x + (place[7] == "E"), y + (place[6] == "N")]})}))

	def swappable(self, x, y, place=None, index=None):
		"""今の道具で、一覧からドラッグして交換できるパーツか。index は、置物と階段の、フロアの中での番号。"""
		if self.locked or not self.floor.inside(x, y) or not self.floor.used(x, y):
			return False
		if index is not None:
			return self.tool == "stairs" and self.view.props[self.floor.props[index]["slot"]] in STAIRS
		if place in model.WALLS:
			return self.tool == "wall" and bool(self.numbered(x, y, place))
		return self.tool == ("pillar" if place in model.PILLARS else place) and bool(self.floor.grid[place][y][x])

	def swap(self, number, x, y, place=None, index=None):
		"""パーツを、number 番のものに交換する。向きは変えない。「なし」なら消す。"""
		grid = self.floor.grid
		if self.tool == "zone":
			if grid["zone"][y][x] != number:
				self.edit(("zone", {"rect": [x, y, 1, 1], "set": number}))
		elif index is not None:
			if number == NONE:
				self.edit(("stairs remove", {"at": [x, y]}))
			elif number != self.floor.props[index]["slot"]:
				self.edit(("stairs add", {"at": [x, y], "slot": number, "direction": cells.stairs_at(self.floor, self.view, [x, y])[1], "noWalls": True}))
		elif place in model.WALLS:
			to = None if self.one_side else self.floor.neighbour(x, y, place)
			if grid[place][y][x] != number or to and self.floor.used(*to) and grid[model.OPPOSITE[place]][to[1]][to[0]] != number:
				self.put_wall([(x, y, place)], number)
		elif place in model.PILLARS:
			self.put_pillar(x, y, place, number)
		elif grid[place][y][x] != number:
			self.put_surface(place, [x, y, 1, 1], {"slot": number})

	def put_surface(self, place, rect, values):
		"""床か天井を変える。slot が 0 なら、付いている置物も消す。"""
		x, y, w, h = rect
		cells = () if values.get("slot") != 0 else [(i, j, place) for i in range(x, x + w) for j in range(y, y + h)]
		return self.edit_with(("ground" if place == "floor" else "ceiling", {"rect": list(rect), **values}), cells)

	def deselect(self):
		"""選択を解除する。次に選ぶまで、歩いても選ばない。"""
		if self.rect is not None:
			self.rect, self.place, self.prop, self.marked = None, None, None, False
			self.selectionChanged.emit()
			self.keeper.start()

	def followed(self, walked=True):
		"""プレビューで動いた後に呼ぶ。1 グリッドの選択は、目の前の面へ付いていく。walked は、別のグリッドへ移ったか。

		選んだものは、その場で向きを変えただけでは手放さない。
		"""
		if self.rect and self.rect[2:] == [1, 1] and (walked or not self.marked):
			self.rect, self.place, self.prop, self.marked = [*self.walker.at, 1, 1], self.walker.facing, None, False
			self.selectionChanged.emit()
		self.moved.emit()
		if walked:
			self.walked.emit()
		self.keeper.start()

	def choose(self, tool=None, number=None, keep=False):
		"""道具と番号を選ぶ。パーツを置く道具に変えたときは、選んだパーツを保つ。空間を扱う道具に変えると、選択を解除する。keep は、AI の作業のために変えるときに使い、選択と、「空間」の中で最後に選んだものを変えない。"""
		changed = tool is not None and tool != self.tool
		self.tool = tool or self.tool
		if self.tool in SPACES and not keep:
			self.space = self.tool
		if number is not None and self.tool in self.numbers:
			self.numbers[self.tool] = number
		if changed and not keep and (self.tool in SPACES or not self.detailed()):
			self.deselect()
		self.toolChanged.emit()

	def set_clock(self, clock):
		"""プレビューの時間帯を変える。"""
		if clock != self.clock:
			self.clock = clock
			self.clockChanged.emit()
			self.keeper.start()

	def remember(self):
		# 保存していないフロアは、次に開いたときにないため残さない
		if self.floor is None or self.project.path(self.name) not in self.disk:
			return
		opened = places(self.view, {k: v for k, v in self.walker.opened.items() if self.floor.inside(*k[:2])})
		try:
			views.write(self.root, self.name, self.walker.at, self.walker.facing, round(self.pitch, 1), self.distance, opened, self.rect, self.clock)
		except ToolError as e:
			self.fail(e)
