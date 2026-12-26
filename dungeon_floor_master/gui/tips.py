"""部品の説明（TIPS）を、マウスを重ねた瞬間に示す。

Qt 標準のツールチップは表示が遅れ、下の部品への操作も受け止める。そのため、マウスを妨げない専用の表示を使う。
RetroSoundMaster と同じ考え方とし、説明の文は、主にこのファイルに置く。
"""

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QAbstractButton, QAbstractScrollArea, QAbstractSlider, QAbstractSpinBox, QApplication, QComboBox, QGroupBox, QLabel, QLineEdit, QListWidget, QPlainTextEdit, QScrollBar, QSplitterHandle, QTabBar, QWidget
from shiboken6 import isValid

SHOW_TIME, GAP = 12000, 3
ICON_GAP = 4		# 一覧の縮小画像の右の余白。ここまでを、縮小画像の上とみなす
CONTROLS = (QAbstractButton, QComboBox, QLineEdit, QAbstractSpinBox, QAbstractSlider)
# 部品の一部だけが説明の対象になるもの
PARTS = (QTabBar, QGroupBox, QSplitterHandle)
HIDING = {QEvent.Type.Leave, QEvent.Type.Hide, QEvent.Type.MouseButtonPress, QEvent.Type.Wheel, QEvent.Type.KeyPress}
CHANGING = {QEvent.Type.ToolTipChange, QEvent.Type.EnabledChange}
MOVING = {QEvent.Type.Enter, QEvent.Type.HoverMove, QEvent.Type.MouseMove}
BUSY = "AI が作業中のため"

# 説明の文。(説明, 使えないときの理由) とも書ける
COMMON = {"決定": "入力した内容を反映して閉じる（Enter）", "やめる": "何も変えずに閉じる（Esc）"}
SWITCH = "この説明の表示を切り替える"
MENUS = {
	"ファイル": "プロジェクトを開く、保存する、書き出す", "編集": "元に戻す、コピーする、貼り付ける", "表示": "地図とプレビューの見せ方", "操作": "使う回数の少ない編集", "ヘルプ": "説明書、更新履歴、このソフトウェアの情報",
	"プロジェクトを開く…": "最近開いたプロジェクトから選ぶ。新しく作ることもできる",
	"ゲーム用に書き出す…": "ゲームが読むファイルを、選んだフォルダに書き出す。保存した内容から作る", "プロジェクトを保存": "変更を、フロアも設定もまとめてファイルに書く。変更がなければ使えない",
	"閉じる": "画面を閉じる",
	"バックアップ間隔": "保存していない変更を、異常終了に備えて残す間隔", "無し": "バックアップを残さない。プロジェクトを開いた直後に、バックアップを読み込むかも尋ねない",
	**{f"{minutes} 分": f"保存していない変更があれば、{minutes} 分ごとに残す" for minutes in (5, 10, 30, 60)},
	"元に戻す": "直前の変更を取り消す", "やり直す": "取り消した変更を、もう 1 度行う", "コピー": "選んだ範囲を覚える", "貼り付け": "黄色い枠の場所に貼り付ける。枠が出ていなければ、枠を出す。T で回転、F で東西、G で北南に反転する", "すべてのグリッドを選ぶ": "フロアの全体を選ぶ",
	"フロア選択…": "フロアの切り替え、作成、名前の変更、複製、並べ替え、削除をする画面を開く",
	"プレビューの全体表示": "表示範囲いっぱいに描く。外すと、プロジェクトの縦横比で中央に描き、余った所を黒くする", "プレビューの設定…": "プレビューの縦横比と、カメラの縦の画角を決める", "地図の全体を表示": "フロアの全体が見える大きさにする",
	"ライトモード": "明るい配色にする", "ダークモード": "暗い配色にする", "TIPS を表示": SWITCH,
	"このソフトウェアについて": "版、制作、ライセンスを表示する", "マニュアル": "説明書をブラウザで開く", "プレビューの操作方法…": "プレビューの、キーとマウスの操作の一覧を開く", "リリースノート": "更新履歴をブラウザで開く",
}
FLOOR_MENU = {
	"名前の変更…": "フロアの名前を変える。ゲーム側で名前を指定している所は、合わせて直す必要がある", "中身も含めて複製…": "今のフロアを写して、新しいフロアを作る", "スロットだけを写して作成…": "使うパーツの登録だけを写して、空のフロアを作る",
	"上へ": "一覧の中で 1 つ上へ動かす", "下へ": "一覧の中で 1 つ下へ動かす",
}
SLOT_MENU = {"パーツの差し替え…": "この番号のパーツを変える。置いてある所の見た目も、すべて変わる", "番号の入れ替え…": "2 つの番号を入れ替える。見た目は変わらない", "空にする": "この番号の登録を消す。使っている番号は消せない"}
LOCKED, AXIS = "AI の作業中のため", "軸を選べるのは、壁に付けた置物だけのため"
WINDOW = {
	"強制解除": "AI の作業を止めて、編集できるようにする。押すと確認する",
	"位置を合わせる": "壁の表面に合わせて、置物の位置を直す", "そのままにする": "置物の位置を変えずに、この案内を閉じる",
	"全体表示": "フロアの全体が見える大きさにする",
	"設定…": "プレビューの縦横比と、カメラの縦の画角を決める",
	"表示距離をフォグに合わせる": "見える距離を、環境のフォグに合わせて自動で決める。外すと、右のつまみで決められる",
	"フロア選択": "フロアの切り替え、作成、名前の変更、複製、並べ替え、削除をする画面を開く",
	"フロア作成": ("名前、パーツセット、大きさを決めて、最初のフロアを作る", BUSY),
	"フロア設定": "フロアの名前、パーツセット、大きさ、端のつながり、外側の床、画面全体の演出と、環境（光、フォグ、空など）を開く",
	"プロジェクト設定": "プロジェクトの名前と説明、パーツセットの場所、エフェクトの登録、変更の履歴を開く",
	"壁抜け": "壁、閉じた扉、穴を通り抜けて歩く", "アニメーション停止": "炎や草、パーティクルなどの動きを止める", "プレビューの操作方法": "キーとマウスの操作の一覧を開く",
	"エフェクトの枠": "エフェクトの大きさと名前を、枠で示す", "瞬時に動く": "移動と旋回の途中の動きを省く",
	"移動": ("プレビューで選んだ置物を、マウスで動かす。矢印をドラッグすると、その向きだけに動く。Ctrl を押しながら動かすと、付いている子も合わせて複製する", LOCKED), "回転": ("プレビューで選んだ置物を、マウスで回す。輪か、置物そのものをドラッグする。15 度ずつ、Shift で 1 度ずつ", LOCKED), "拡縮": ("プレビューで選んだ置物の大きさを、マウスで変える。つまみか、置物そのものを、上へドラッグすると大きくなる", LOCKED),
	"X": ("壁に沿った水平な軸で回し、手前や奥へ倒す。軸を変えると、始めの向きに戻る", AXIS), "Y": ("上下の軸で回し、左右へ振る。軸を変えると、始めの向きに戻る", AXIS), "Z": ("壁から手前へ向かう軸で回し、傾ける。軸を変えると、始めの向きに戻る", AXIS),
	"コピー": ("選んだ範囲を覚え、貼り付ける場所の黄色い枠を出す（Ctrl+C）", "範囲を選んでいないか、すでにコピーしている"), "貼り付け": ("黄色い枠の場所に貼り付ける。続けて何度でも貼り付けられる（Ctrl+V）", "まだコピーしていない"),
	"削除": ("選んである壁、床、天井、柱、階段、置物を消す。床は穴に、天井は吹き抜けになり、付いている置物も一緒に消える。階段は、空いていた床か天井もふさぐ（Delete）", LOCKED),
	"左90度回転": ("選んである階段を、左へ 90 度回す。周りの壁は変えない", LOCKED), "右90度回転": ("選んである階段を、右へ 90 度回す。周りの壁は変えない（T）", LOCKED),
	"プレイヤーを追従": "空間を作るか、パーツを置いたグリッドへ、プレイヤーを移す。すでにある空間や置物のクリックでも移す。外すと動かさない",
	"片側だけ": "マウスのある側の面や角だけを変える。外すと、隣のグリッドの側も一緒に変える",
}
ZOOM = "地図の倍率。ホイールで変える"
CLOSENESS = "プレビューの倍率。100%～1000%。マウスのある所を中心に、ホイールで変える。100% から下へ回すと、カメラを 5m まで後ろへ下げる。ホイールのクリックで、どちらも戻る。戻っているときのクリックでは、カメラを水平にし、地図のプレイヤーの向きに合わせる"
WHOLE = "表示範囲いっぱいに描く。外すと、プロジェクトの縦横比で中央に描き、余った所を黒くする。縦横比と画角は「設定」で決める"
CLOCK = "プレビューの時間帯。環境の時間帯が「ゲームの時刻に従う」の場所で切り替わる"
DISTANCE = ("プレビューで見える距離（m）", "「表示距離をフォグに合わせる」を外すと使える")
ANCHOR = "置物を付ける面"
ISSUES = "検査の結果の一覧を開く。項目を選ぶと、その場所へ移る"
BORDER = "ドラッグで幅を変える"
FLOOR_PAGES = ("フロアの名前、パーツセット、大きさ、つながり、外側の床、画面全体の演出を変える", "環境ごとに、光、フォグ、空を変える")
PAGES = ("プロジェクトの名前と説明を変える", "登録済みのパーツセットの場所を変える", "ゲーム側で表示するエフェクトを登録する", "変更の一覧。古い変更の前まで戻せる")

FLOORS = {"作成…": "名前、パーツセット、大きさを決めて、新しいフロアを作る", "削除…": ("選択中のフロアを消す。押すと確認する。元に戻す（Ctrl+Z）で戻せる", "フロアがない"), "操作": "今のフロアの名前の変更、複製、並べ替え"}
FLOOR_LIST = "クリックすると、そのフロアを開く。ドラッグすると、並び順を変える。ダブルクリックでは、開いてこの画面を閉じる。右クリックで、名前の変更や並べ替えなどを選べる"
SLOTS = {"登録…": "空いている番号に、使うパーツを登録する"}
SLOT_LIST = "選ぶと、置くものが決まる。地図のパーツを右クリックしても選べる。プレビューの同じ種類のパーツへドラッグすると差し替え、置物は落とした所に置き、環境はプレイヤーのいるグリッドのものを差し替える。一覧の中のほかのパーツへドラッグすると、番号を入れ替える。ダブルクリックで差し替え、右クリックで番号の入れ替えなどを選べる"
NO_AREA = "範囲を選んでいないか、貼り付ける場所を決めている間は使えない"
AREA = {k: (v, NO_AREA) for k, v in {
	"左へ90度": "選んだ範囲を、左へ 90 度回す", "右へ90度": "選んだ範囲を、右へ 90 度回す（T）", "東西反転": "選んだ範囲の、東と西を入れ替える", "北南反転": "選んだ範囲の、北と南を入れ替える",
	"周りを壁で囲む": "選んだ範囲の周りに、壁の道具で選んである番号の壁を置く", "柱を自動で置く…": "選んだ範囲の、柱が必要な角に置く",
	"壁を混ぜる…": "選んだ範囲の壁を、割合に従って別の番号に置き換える", "床を混ぜる…": "選んだ範囲の床を、割合に従って別の番号に置き換える", "天井を混ぜる…": "選んだ範囲の天井を、割合に従って別の番号に置き換える",
	"床の属性と動き…": "選んだ範囲の床に、属性とアニメーションを、まとめて指定する",
}.items()}
FOLD = "クリックで、開いたり閉じたりする"
SELECTION = {
	"属性の追加…": "ゲーム側で使う情報を、「名前=値」で加える", "属性の削除": "表で選んでいる属性を消す",
	"取り除く": "この置物を消す。付いている子も一緒に消える。親があれば、続けて親を選ぶ（Delete）",
}
SELECTION_FIELDS = {
	"place": "変える場所。プレビューでパーツをクリックしても選べる", "slot": ("この場所に置くパーツ。0 か「なし」で空け、付いている置物も一緒に消す", "使わないグリッドには置けない"), "turn": ("床や天井の模様の向き、または階段の進む向き（T）", "床、天井、階段だけで使える"),
	"passable": ("歩いて通れるかどうか。「種類に従う」では、壁や穴などの種類で決まる", "床と壁だけで使える"), "animation": "この配置パーツだけの動作。「スロットのデフォルト」では、スロットに割り当てられたパーツのアニメーションの設定に従う",
	"attributes": "この場所の属性。ダブルクリックで、名前と値を直せる", "props": "このグリッドにある置物パーツと、付いている所。選んでいる基本パーツに付いていないものは、灰色で示す。選ぶと、下で設定を変えられる",
	"count": "このグリッドの置物の数と、置ける最大数。最大数に達すると赤くなり、追加できない。最大数は、プロジェクトを作るときに決まる",
	"prop_slot": "この場所に置く置物パーツ。変えても、位置や向きは保つ", "parent_box": ("選んだ置物に、今の位置のまま付ける。親を動かすと、一緒に動く", "同じグリッドに、親にできる置物がない"), "mount": "親のパーツモデルが持つ、取り付ける場所。「親の原点」では、パーツモデルの原点に付ける", "anchor": "置物を付ける面",
	"axis": ("置物を回す軸。変えると、始めの向きに戻る", "軸を選べるのは、壁に付けた置物だけのため"), "rotation": "置物の向き（度）。X と Z の軸では、グリッドの内側を向いた姿勢を 0 とする。地図で選んで T を押すと、90 度ずつ回る", "size": "置物の大きさの倍率", "prop_animation": "この配置パーツだけの動作。「スロットのデフォルト」では、スロットに割り当てられたパーツのアニメーションの設定に従う",
}
ATTACH = "左の一覧で選んでいる置物「{}」を、この置物に付ける。親を動かすと、一緒に動く"
ATTACH_ASK = "付けられる置物の一覧を出し、選んだものを、この置物に付ける。親を動かすと、一緒に動く"
ATTACH_LIST = "クリックすると、選んでいる置物に付ける。外側のクリックか Esc で、付けずに閉じる"
NO_PARENT, NO_CHILD = "この種類の置物には、子を付けられない", "ほかの置物に付けられる置物が、スロットに登録されていない"
OFFSET = ("基準の位置からの、横のずれ（m）", "基準の位置からの、上下のずれ（m）", "基準の位置からの、縦（奥行き）のずれ（m）")
LAYERS = {"追加": "背景の絵を、最も手前に加える", "設定…": "選んでいる絵の高さや色を変える", "奥へ": "選んでいる絵を、1 つ奥へ動かす", "削除": "選んでいる絵を取り除く"}
LAYER_LIST = "上が奥、下が手前。ダブルクリックで設定を変える"
LAYER = {
	"texture": "使う絵。フロアのパーツセットの絵から選ぶ", "bottom": "絵の下端の高さ。地面より下まで延ばすと、隙間が見えない", "top": "絵の上端の高さ", "repeat": "周りを 1 周する間に、絵を繰り返す回数。0 で、絵の縦横比から決める",
	"turn": "絵を横に回す角度", "color": "絵に掛ける色。白で、元の色のまま", "haze": "フォグの色を混ぜる割合。大きいほど、霞んで遠く見える", "far": "山のように遠い絵にする。歩いても、見える高さが変わらない",
}
RESTORE = ("0 番と同じに戻す。0 番と時間帯では、はじめの値に戻す", "変えていないため、戻すものがない")
ZONE_FIELDS = {
	"index": "設定を変える環境。0 番が基本で、ほかの番号は、変えた項目だけを持つ", "id": "環境を区別する文字。ほかの環境と同じものは使えない", "name": "一覧などに表示する名前", "memo": "どのような環境かの説明。左の一覧の名前にマウスを重ねると出る", "time": "いつの明るさにするか。「カスタム」では、時刻によらず下の設定を使う",
	"part": "時間帯を選ぶと、その時間帯だけの値を変えられる。プレビューの時間帯も切り替わる", "more": "新しい環境を作る。道具「環境」で、地図に塗る", "delete": ("この環境を消す。塗ってあるグリッドは 0 番になる", "0 番は消せない"),
}
ZONE = {
	"light.on": "プレイヤーの持つカンテラを灯す", "light.kind": "光の広がり方。「全方向」は周りを、「前方」は正面だけを照らす", "light.color": "カンテラの光の色", "light.power": "カンテラの明るさ", "light.range": "カンテラの光が届く距離", "light.angle": "「前方」のときの、光の広がり", "light.offset": "カンテラの位置。目の位置から、右、上、前へのずれ",
	"ambient.color": "場所によらず、全体に当たる光の色", "ambient.power": "場所によらず、全体に当たる光の明るさ",
	"sun.on": "太陽や月の光を使う。天井のない場所にだけ当たる", "sun.color": "太陽や月の光の色", "sun.power": "太陽や月の光の明るさ", "sun.yaw": "太陽や月のある方角。北が 0 度で、右回り", "sun.pitch": "太陽や月の高さ。90 度で真上",
	"fog.on": "遠くを、フォグの色に溶け込ませる", "fog.color": "フォグの色", "fog.start": "フォグが掛かり始める距離", "fog.end": "フォグで何も見えなくなる距離。プレビューの表示距離にも使う", "fog.reach": "フォグの始まりと終わりに掛ける倍率。時間帯ごとに、見える距離を変えられる",
	"sky.kind": "天井のない場所で、上や遠くに見えるもの", "sky.top": "真上の空の色", "sky.horizon": "地平に近い空の色", "sky.darkStart": "「闇」のとき、上が暗くなり始める高さ", "sky.darkEnd": "「闇」のとき、上が真っ暗になる高さ", "sky.mist": "地平の近くの霞の濃さ", "sky.tint": "空と背景の絵に掛ける色", "sky.layers": "",
	"tone.saturation": "色の鮮やかさ。1 で元のまま、0 で白黒", "tone.brightness": "画面の明るさ。1 で元のまま", "tone.contrast": "明るい所と暗い所の差。1 で元のまま", "tone.tint": "画面全体に掛ける色。白で元のまま",
	"screen.on": "葉や雪などを、この環境で降らせる",
}
SCREEN_TITLE = "葉、雪、胞子などを、画面の手前に降らせる"
SCREEN = {
	"pictures": "画面に降らせる絵。複数に印を付けると混ぜる", "motion": "落ち方。変えると、数、大きさ、光の強さも、その動きに合う値になる",
	"density": "同時に見える数", "size": "粒の大きさ。左が奥、右が手前。画面の高さに対する割合", "speed": "落ちる速さの倍率", "wind": "横へ流す強さ。負の値で左へ流す", "color": "絵に掛ける色。白で元のまま", "glow": "暗い場所でも光って見える強さ",
}
NEW_FLOOR = {"作成する": ("フロアを作り、開く。空間作成に使う壁、床、天井、柱は、パーツセットから自動で登録する", "入力していないものがあるか、使えないものがある"), "キャンセル": "作らずに閉じる（Esc）", "選ぶ…": "DungeonModelMaster のプロジェクトの assets の中から、{セット名}.set.json を選ぶ"}
NEW_FLOOR_FIELDS = {"name": "フロアの名前。ゲーム側でも、この名前で指定する。日本語も使える", "width_": "東西のグリッドの数。後から「フロア設定」で変えられる", "height_": "南北のグリッドの数。後から「フロア設定」で変えられる"}
SET_LIST = "このフロアで使うパーツセット。1 つだけ選べる。一覧には、このプロジェクトで使ったことのあるものが並ぶ"
FLOOR = {"東と西の端をつなぐ": "東の端から出ると、西の端に入る", "北と南の端をつなぐ": "北の端から出ると、南の端に入る"}
FLOOR_FIELDS = {
	"name": "フロアの名前。ゲーム側でも、この名前で指定する。「変更」を押すと反映する", "name_button": ("左の名前にする。ゲーム側で名前を指定している所は、合わせて直す必要がある", "今の名前と同じか、使えない名前のため"),
	"change": "フロアで使うパーツセットを変える。同じ識別名のパーツに置き換える", "size_button": ("左の大きさにする。東と北の端を、広げるか縮める", "今の大きさと同じため"),
	"width_": "東西のグリッドの数。「変更」を押すと反映する", "height_": "南北のグリッドの数。「変更」を押すと反映する", "upper": "天井のない所で、壁の上に積む壁の番号",
	"outside": "使わないグリッドと、フロアの端の外に並べる床。「番号:割合」をコンマで区切る。空にすると、何も表示しない", "seed": "並びを決める数。変えると、並びが変わる", "description": "フロアの説明。AI に、このフロアの意図を伝えるときにも使う",
}
HISTORY = {"選んだ変更の前に戻す": "選んだ変更と、それより新しい変更を、すべて取り消す。保存するまで、ファイルは変わらない"}
HISTORY_LIST = "新しい順の変更の一覧。まだ保存していない操作は「未保存」と示す。戻したい所を選ぶ"
PART = {"list": "登録するパーツ。ダブルクリックで決定する。灰色のものは、ほかの番号に登録済みのため選べない", "door": ("枠と組にして表示する扉", "扉の枠を選ぶと使える"), "animation": "このスロットに割り当てるパーツの動作。「パーツのデフォルト」では、パーツモデルのアニメーションの設定に従う。配置パーツごとに、プロパティで変えることもできる"}
SETS = {"場所の変更…": ("選んでいるパーツセットを移したときに、移した先の *.set.json を選び直す", "一覧で選ぶと使える。AI の作業中は使えない"), "登録の解除": ("選んでいるパーツセットを使わないようにする。ファイルは消さない", "一覧で選ぶと使える。AI の作業中は使えない")}
ABOUT = {"設定する": ("名前と説明を、直ちに保存する。元に戻す（Ctrl+Z）では戻せない", "変えていないか、使えない内容がある。AI の作業中は使えない")}
EFFECTS = {"登録…": ("ゲーム側で表示するエフェクトの、識別名、表示する名前、説明、大きさを登録する", BUSY), "変更…": ("選んでいるエフェクトの、表示する名前、説明、大きさを変える", "一覧で選ぶと使える。AI の作業中は使えない"), "登録の解除": ("選んでいるエフェクトの登録を消す。使っているものは消せない", "一覧で選ぶと使える。AI の作業中は使えない")}
START = {
	"新規にプロジェクトを作成する": "フォルダを作る場所を選び、プロジェクトの名前などを決める。パーツセットは、フロアを作るときに選ぶ",
	"リストに無い既存のプロジェクトフォルダを選ぶ": "プロジェクトのフォルダの中の *.dfm.json を選ぶ。開いたものは、次からリストに出る",
	"最後に開いたプロジェクトを自動で開く": "次の起動から、この画面を出さずに開く。この画面は「ファイル」の「プロジェクトを開く」でも出せる",
	"開く": ("選んだプロジェクトを開く（Enter）", "開けるプロジェクトを選んでいない"), "キャンセル": "何も変えずに閉じる（Esc）",
	"設定する": ("名前と説明を、直ちに保存する", "入力した内容に、使えないものがある"),
	"プロジェクト作成": ("フォルダと管理ファイルを作り、開く", "入力した内容に、使えないものがある"),
}
START_LIST = "最近開いたプロジェクト。ダブルクリックで開く。右クリックで、名前の設定やリストからの削除をする"
START_MORE = "このプロジェクトのメニューを開く。右クリックでも開ける"
PROJECT_FIELDS = {"name": "表示する名前。日本語も使える", "memo": "プロジェクトの説明。リストでマウスを重ねると表示する"}
NEW_FIELDS = {
	"folder": "作るフォルダの名前", "most": "1 グリッドに置ける置物の最大数。作った後は変えられない",
}
PREVIEW = {"width_box": "想定する画面の幅。縦横比を決めるために使う", "height_box": "想定する画面の高さ。縦横比を決めるために使う", "angle": "カメラの縦の画角。大きいほど、広い範囲が小さく見える", "reset": "1920×1080、60 度に戻す。「決定」を押すまでは反映しない"}


class Tips(QObject):
	"""すべての画面で共通の説明表示。"""

	enabled, busy = True, False		# busy は、AI の作業中か
	_shared = None

	def __init__(self, parent):
		super().__init__(parent)
		self.target = self.label = self.part = None
		self.timer = QTimer(self, singleShot=True, interval=SHOW_TIME, timeout=self.hide)
		QApplication.instance().applicationStateChanged.connect(lambda state: None if state == Qt.ApplicationState.ApplicationActive else self.hide())

	@classmethod
	def shared(cls):
		if cls._shared is None or not isValid(cls._shared):
			cls._shared = cls(QApplication.instance())
		return cls._shared

	@classmethod
	def set_enabled(cls, on):
		cls.enabled = on
		if not on:
			cls.shared().hide()

	def eventFilter(self, target, event):
		kind = event.type()
		if kind == QEvent.Type.ToolTip:
			wide = target.parent() if target.property("tipsInner") else target
			if is_wide(wide):
				self.show(wide, item_message(wide, event.globalPos()), QRect(event.globalPos(), QSize(1, 16)))
			# 標準の表示は、どの部品でも使わない
			return True
		if isinstance(target, PARTS):
			if kind in MOVING:
				self._follow(target, event.position().toPoint())
			elif kind in HIDING and target is self.target:
				self.hide()
		elif kind == QEvent.Type.Enter:
			if not is_wide(target) and not target.property("tipsInner"):
				self.show(target, message(target))
		elif self.target is not None and (target is self.target or target.property("tipsInner") and target.parent() is self.target):
			if kind in HIDING or kind == QEvent.Type.HoverMove and is_wide(self.target):
				self.hide()
			elif kind in CHANGING and target is self.target:
				self.show(target, message(target))
		return False

	def _follow(self, target, pos):
		"""部品の中の、マウスのある部分に合わせる。"""
		text, rect = part_of(target, pos)
		if not text:
			if target is self.target:
				self.hide()
		elif (target, text) != (self.target, self.part):
			self.show(target, text, QRect(target.mapToGlobal(rect.topLeft()), rect.size()))
			self.part = text if self.target is target else None

	def show(self, target, text, rect=None, side=False):
		"""rect は、説明を添える画面上の四角。side なら右に、ほかは下に出す。"""
		self.hide()
		# ほかのアプリの使用中に出すと、Windows が主画面をダイアログの手前へ移してしまう
		if not Tips.enabled or not text or not active():
			return
		rect = rect or QRect(target.mapToGlobal(QPoint(0, 0)), target.size())
		label = label_of(target.window())
		label.setMinimumSize(0, 0)
		label.setText(text)
		label.adjustSize()
		area, size = target.screen().availableGeometry(), label.size()
		if side:
			x, y = rect.right() + GAP, rect.top()
			if x + size.width() > area.right():
				x = rect.left() - size.width() - GAP
		else:
			x, y = rect.left(), rect.bottom() + GAP
			if y + size.height() > area.bottom():
				y = rect.top() - size.height() - GAP
		label.move(max(area.left(), min(x, area.right() - size.width())), max(area.top(), min(y, area.bottom() - size.height())))
		label.show()
		label.raise_()
		self.target, self.label = target, label
		self.timer.start()

	def hide(self):
		# ダイアログごと消えた場合は、表示も先に消えている
		if self.label is not None and isValid(self.label):
			self.label.hide()
		self.target = self.label = self.part = None
		self.timer.stop()

	def hover_menu(self, menu, action):
		"""メニューの項目の説明を、メニューの横に出す。"""
		rect = menu.actionGeometry(action)
		self.show(menu, action_message(action), QRect(menu.mapToGlobal(QPoint(0, rect.y())), QSize(menu.width(), rect.height())), True)

	def hover_bar(self, bar, action):
		"""メニューを開いていない間だけ、メニューの名前の説明を出す。"""
		if any(a.menu() and a.menu().isVisible() for a in bar.actions()):
			return
		rect = bar.actionGeometry(action)
		self.show(bar, action_message(action), QRect(bar.mapToGlobal(rect.topLeft()), rect.size()))


def active():
	return QGuiApplication.applicationState() == Qt.ApplicationState.ApplicationActive


def is_wide(widget):
	"""一覧など、重ねてすぐに出すと操作の邪魔になる広い部品。マウスが止まったときに出す。"""
	return isinstance(widget, (QAbstractScrollArea, QPlainTextEdit))


def label_of(window):
	"""画面ごとの表示。画面と一緒に消えるよう、画面の子にする。"""
	label = window.findChild(QLabel, "tips", Qt.FindChildOption.FindDirectChildrenOnly)
	if label is None:
		kind = Qt.WindowType
		label = QLabel(window, kind.ToolTip | kind.WindowTransparentForInput | kind.WindowDoesNotAcceptFocus)
		label.setObjectName("tips")
		label.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
		label.setTextFormat(Qt.TextFormat.PlainText)
		label.setStyleSheet("background: #34373C; color: #F0F0F0; border: 1px solid #FFB000; padding: 5px 8px; font-size: 12px; font-weight: normal;")
	return label


def part_of(widget, pos):
	"""(説明, 部品の中の四角)。"""
	if isinstance(widget, QTabBar):
		i = widget.tabAt(pos)
		return (widget.tabToolTip(i), widget.tabRect(i)) if i >= 0 else ("", QRect())
	if isinstance(widget, QSplitterHandle):
		# 境目は長いため、マウスの近くに出す
		return widget.toolTip(), QRect(pos + QPoint(10, 0), QSize(1, 12))
	title = QRect(0, 0, widget.width(), widget.fontMetrics().height() + 8)
	return (message(widget), title) if title.contains(pos) else ("", QRect())


def message(widget):
	"""説明に、入力できる範囲と、使えない理由を、当てはまる場合だけ添える。"""
	lines = [widget.toolTip()]
	if not lines[0]:
		return ""
	if isinstance(widget, QComboBox) and (note := widget.currentData(Qt.ItemDataRole.ToolTipRole)):
		lines.append(note)
	if isinstance(widget, QAbstractSpinBox):
		lines.append(f"入力できる範囲: {widget.minimum():.10g}～{widget.maximum():.10g}")
	if not widget.isEnabled():
		reason = BUSY if Tips.busy else widget.property("tipsReason")
		if reason:
			lines.append(f"今は使えません: {reason}")
	return "\n".join(lines)


def item_message(widget, pos):
	"""一覧の項目の名前に重ねたときは、その項目の説明（パーツのメモ）を優先する。縮小画像の上と、説明のない項目では、一覧の説明とする。"""
	if isinstance(widget, QListWidget):
		pos = widget.viewport().mapFromGlobal(pos)
		item = widget.itemAt(pos)
		if item and item.toolTip() and pos.x() > widget.visualItemRect(item).left() + widget.iconSize().width() + ICON_GAP:
			return item.toolTip()
	return message(widget)


def action_message(action):
	"""メニューの項目の説明とショートカットキー。説明を付けていない項目は空とする。"""
	text = action.toolTip()
	# Qt は、説明がなければ項目名を返す
	if text == action.text().replace("&", "").removesuffix("…"):
		return ""
	if not action.shortcut().isEmpty():
		text += f"（{action.shortcut().toString()}）"
	return f"{text}\n今は使えません: {BUSY}" if Tips.busy and not action.isEnabled() else text


def put(widget, entry):
	"""部品に説明を付ける。"""
	text, reason = entry if isinstance(entry, tuple) else (entry, "")
	widget.setToolTip(text)
	widget.setProperty("tipsReason", reason)
	watch(widget)


def watch(widget):
	tips = Tips.shared()
	if isinstance(widget, PARTS):
		widget.setAttribute(Qt.WidgetAttribute.WA_Hover)
	widget.installEventFilter(tips)
	if is_wide(widget):
		# 一覧の中身へのマウスの操作でも、消せるようにする
		inner = widget.viewport()
		inner.setProperty("tipsInner", True)
		inner.setAttribute(Qt.WidgetAttribute.WA_Hover)
		inner.installEventFilter(tips)


def describe(root, table=None, owner=None, fields=None):
	"""root の中のボタンに、文字が一致する説明を付ける。fields は、owner の属性の名前 → 説明。"""
	table = {**COMMON, **(table or {})}
	for button in root.findChildren(QAbstractButton):
		if button.text() in table:
			put(button, table[button.text()])
	for name, entry in (fields or {}).items():
		put(getattr(owner or root, name), entry)


def describe_tabs(bar, texts):
	for i, text in enumerate(texts):
		bar.setTabToolTip(i, text)
	watch(bar)


def describe_menu(menu, table=None):
	"""項目に説明を付け、マウスを重ねた瞬間に示す。"""
	for action in menu.actions():
		if (table or {}).get(action.text()):
			action.setToolTip(table[action.text()])
		if action.menu():
			describe_menu(action.menu(), table)
	tips = Tips.shared()
	menu.installEventFilter(tips)
	menu.hovered.connect(lambda action: tips.hover_menu(menu, action))
	menu.aboutToHide.connect(tips.hide)


def missing(root):
	"""説明のない部品。Qt が内部で作る、名前のない部品は除く。試験で使う。"""
	found = []
	for w in root.findChildren(QWidget):
		if not isinstance(w, CONTROLS) or isinstance(w, QScrollBar) or w.toolTip():
			continue
		names = [p.objectName() for p in (w, w.parent()) if p]
		if any(n.startswith(("qt_", "Scroll")) for n in names) or type(w) is QAbstractButton or isinstance(w.parent(), (QComboBox, QAbstractSpinBox)):
			continue
		found.append((type(w).__name__, w.text() if hasattr(w, "text") else "", type(w.parent()).__name__))
	return found
