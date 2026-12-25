"""選んだ置物の原点に描く、動かすための印。移動の 3 本の矢印、回転の輪、拡縮のつまみ。"""

import math

import moderngl
import numpy as np

# X は東、Y は上、Z は北。描画の座標では、北は -Z になる
WAYS = np.array([(1, 0, 0), (0, 1, 0), (0, 0, -1)], float)
COLORS = ((1.0, .2, .16), (.2, .85, .28), (.2, .46, 1.0), (.95, .8, .3))		# 最後は、拡縮のつまみ
LENGTH, HEAD, THIN, WIDE = 1.0, .22, .014, .05		# 全体と円錐の長さ、円柱と円錐の半径（m）
CATCH = .07		# クリックで選べる、軸からの距離（m）
RADIUS, CUBE = .8, .06		# 輪の半径と、つまみの大きさの半分（m）
SIDES = 20
VERTEX = """
#version 330
uniform mat4 viewProj;
uniform vec3 origin;
uniform mat3 pose;
uniform float reach;
in vec3 pos; in vec3 nrm;
out vec3 P, N;
void main() { P = origin + pose * (pos + vec3(0.0, pos.y > 0.5 ? reach : 0.0, 0.0)); N = pose * nrm; gl_Position = viewProj * vec4(P, 1.0); }
"""
FRAGMENT = """
#version 330
uniform vec3 eye, color;
uniform float flat_;
in vec3 P, N;
out vec4 result;
void main() {
	// 向きが分かる程度に、輪郭へ向かって暗くする
	float k = 0.5 + 0.5 * max(dot(normalize(N), normalize(eye - P)), 0.0);
	result = vec4(mix(color * k, color, flat_), 1.0);
}
"""
SCREEN = """
#version 330
in vec2 pos;
out vec2 at;
void main() { at = pos * 0.5 + 0.5; gl_Position = vec4(pos, 0.0, 1.0); }
"""
COPY = """
#version 330
uniform sampler2D picture;
in vec2 at;
out vec4 result;
void main() { result = texture(picture, at); }
"""


def shape(way):
	"""way に伸びる矢印の (位置, 法線) の行。円柱と円錐と、その底の円。"""
	side = np.roll(way, 1)
	other = np.cross(way, side)
	turns = [side * math.cos(a) + other * math.sin(a) for a in np.linspace(0, 2 * math.pi, SIDES + 1)]
	neck, tip, rows = way * (LENGTH - HEAD), way * LENGTH, []
	for a, b in zip(turns, turns[1:]):
		p, q, m = a * THIN, b * THIN, (a + b) / 2
		slope = m * HEAD + way * WIDE
		rows += [(p, a), (q, b), (q + neck, b), (p, a), (q + neck, b), (p + neck, a)]
		rows += [(neck + a * WIDE, slope), (neck + b * WIDE, slope), (tip, slope)]
		rows += [(neck, -way), (neck + b * WIDE, -way), (neck + a * WIDE, -way), (0 * way, -way), (q, -way), (p, -way)]
	return np.array(rows, "f4").reshape(-1, 6)


def ring():
	"""XY の面の輪と、+X にある今の向きの目印の (位置, 法線) の行。"""
	def point(a, b):
		out = np.array((math.cos(a), math.sin(a), 0))
		side = out * math.cos(b) + np.array((0, 0, math.sin(b)))
		return out * RADIUS + side * THIN, side
	rows, turns, sides = [], np.linspace(0, 2 * math.pi, 73), np.linspace(0, 2 * math.pi, 9)
	for a, b in zip(turns, turns[1:]):
		for c, d in zip(sides, sides[1:]):
			p, q, s, t = point(a, c), point(b, c), point(b, d), point(a, d)
			rows += [p, q, s, p, s, t]
	# 原点から輪までの線と、輪の外へ向く円錐
	mark = shape(np.array((1.0, 0, 0)))
	mark[:, 0] += np.where(mark[:, 0] > .5, RADIUS + HEAD * .5 - LENGTH, 0)
	return np.concatenate([np.array(rows, "f4").reshape(-1, 6), mark])


def handle():
	"""上に伸びる線と、先の立方体の (位置, 法線) の行。"""
	line = shape(WAYS[1]).reshape(-1, 15, 6)[:, :6].reshape(-1, 6)		# 円柱の部分だけ
	line[line[:, 1] > .5, 1] = LENGTH - CUBE
	rows = [*line]
	for axis in range(3):
		for sign in (1, -1):
			way = np.eye(3)[axis] * sign
			u, v = np.roll(way, 1), np.cross(way, np.roll(way, 1))
			corners = [np.array((0, LENGTH - CUBE, 0)) + (way + u * a + v * b) * CUBE for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
			rows += [np.concatenate((corners[i], way)) for i in (0, 1, 2, 0, 2, 3)]
	return np.array(rows, "f4")


class Arrows:
	"""背景の深さと比べずに、最も手前へ描く。"""

	def __init__(self, renderer):
		self.renderer, self.size = renderer, None
		with renderer.ctx as ctx:
			self.program = ctx.program(vertex_shader=VERTEX, fragment_shader=FRAGMENT)
			self.shapes = [ctx.vertex_array(self.program, [(ctx.buffer(s.tobytes()), "3f 3f", "pos", "nrm")]) for s in (*map(shape, WAYS), ring(), handle())]
			self.copy = ctx.program(vertex_shader=SCREEN, fragment_shader=COPY)
			self.screen = ctx.vertex_array(self.copy, [(ctx.buffer(np.array([-1, -1, 3, -1, -1, 3], "f4").tobytes()), "2f", "pos")])

	def _paint(self, camera, origin, target, parts, flat):
		"""透明な背景に描き、縁をなめらかにして target へ写す。"""
		ctx = self.renderer.ctx
		self.multi.use()
		ctx.enable_only(moderngl.DEPTH_TEST | moderngl.CULL_FACE)
		ctx.clear(0, 0, 0, 0)
		self.program["viewProj"].write(camera.matrix(self.size[0] / self.size[1]).T.astype("f4").tobytes())
		self.program["origin"].value, self.program["eye"].value = tuple(map(float, origin)), tuple(map(float, camera.eye))
		self.program["flat_"].value = float(flat)
		for number, color, pose, reach in parts:
			self.program["color"].value = (1.0, 1.0, 1.0) if flat else COLORS[color]
			self.program["pose"].write(np.asarray(pose).T.astype("f4").tobytes())
			self.program["reach"].value = float(reach)
			self.shapes[number].render()
		ctx.copy_framebuffer(target, self.multi)

	def draw(self, camera, output, origin, parts, chosen, outline, width, color):
		"""parts は (形の番号, 色の番号, 向き, つまみを延ばす長さ) の一覧、chosen は、そのうち線で囲むものの番号。"""
		renderer = self.renderer
		with renderer.ctx as ctx:
			if self.size != renderer.size:
				self.size = renderer.size
				self.multi = ctx.framebuffer([ctx.renderbuffer(self.size, 4, samples=renderer.samples)], ctx.depth_renderbuffer(self.size, samples=renderer.samples))
				self.texture = ctx.texture(self.size, 4)
				self.buffer = ctx.framebuffer([self.texture])
			self._paint(camera, origin, self.buffer, parts, False)
			ctx.detect_framebuffer(output).use()
			ctx.enable_only(moderngl.BLEND)
			ctx.blend_func = moderngl.ONE, moderngl.ONE_MINUS_SRC_ALPHA, moderngl.ZERO, moderngl.ONE
			self.texture.use(0)
			self.copy["picture"].value = 0
			self.screen.render()
			ctx.disable(moderngl.BLEND)
			if chosen is not None:
				outline.prepare()
				self._paint(camera, origin, outline.buffer, [parts[chosen]], True)
		if chosen is not None:
			outline.line(output, width, color)
