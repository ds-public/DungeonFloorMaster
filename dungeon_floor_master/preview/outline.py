"""選んだものを囲む太い線。形を白く塗った画像を作り、その周りに線を引く。"""

import moderngl
import numpy as np
from dungeon_kit.render import Lighting

# 動かせないもの（壁、床、天井、柱、階段）、動かせる置物、選んだ軸。軸の矢印の赤、緑、青と紛らわしい色は使わない
FIXED, LOOSE, AXIS = (.706, .549, 1.0), (1.0, .627, 0.0), (1.0, 1.0, 1.0)
# すべてをフォグの色に染める光。形と切り抜きは、普段の描画と同じになる
WHITE = Lighting(fog=(-2.0, -1.0), fog_color=(1.0, 1.0, 1.0))
VERTEX = """
#version 330
in vec2 pos;
out vec2 at;
void main() { at = pos * 0.5 + 0.5; gl_Position = vec4(pos, 0.0, 1.0); }
"""
FRAGMENT = """
#version 330
uniform sampler2D shape;
uniform vec2 step;
uniform vec3 color;
in vec2 at;
out vec4 result;
void main() {
	float around = 0.0;
	for (int i = 0; i < 24; i++) {
		float a = 6.2831853 * float(i) / 24.0;
		vec2 way = vec2(cos(a), sin(a)) * step;
		around = max(around, max(texture(shape, at + way).r, texture(shape, at + way * 0.5).r));
	}
	float line = smoothstep(0.15, 0.6, around) * (1.0 - smoothstep(0.4, 0.85, texture(shape, at).r));
	if (line <= 0.0) discard;
	result = vec4(color, line);
}
"""


class Outline:
	def __init__(self, renderer):
		self.renderer, self.size = renderer, None
		with renderer.ctx as ctx:
			self.program = ctx.program(vertex_shader=VERTEX, fragment_shader=FRAGMENT)
			self.vertices = ctx.vertex_array(self.program, [(ctx.buffer(np.array([-1, -1, 3, -1, -1, 3], "f4").tobytes()), "2f", "pos")])

	def prepare(self):
		"""形を塗る画像を、画面と同じ大きさにする。描画の環境を選んだ状態で呼ぶ。"""
		if self.size != self.renderer.size:
			ctx = self.renderer.ctx
			self.size, self.texture = self.renderer.size, ctx.texture(self.renderer.size, 4)
			# 画面の端に線を引かないよう、外側は端と同じとみなす
			self.texture.repeat_x = self.texture.repeat_y = False
			self.buffer = ctx.framebuffer([self.texture])

	def draw(self, camera, output, width, color, **shapes):
		"""shapes は Renderer.draw に渡す、選んだもの。output は描画先の番号、width は線の太さ（画素）。"""
		with self.renderer.ctx:
			self.prepare()
		self.renderer.draw(shapes.pop("items"), camera, WHITE, output=self.buffer.glo, **shapes)
		self.line(output, width, color)

	def line(self, output, width, color):
		"""塗ってある形の周りに線を引く。"""
		with self.renderer.ctx as ctx:
			ctx.detect_framebuffer(output).use()
			ctx.enable_only(moderngl.BLEND)
			ctx.blend_func = moderngl.SRC_ALPHA, moderngl.ONE_MINUS_SRC_ALPHA, moderngl.ZERO, moderngl.ONE
			self.texture.use(0)
			self.program["shape"].value, self.program["color"].value = 0, color
			self.program["step"].value = width / self.size[0], width / self.size[1]
			self.vertices.render()
			ctx.disable(moderngl.BLEND)
