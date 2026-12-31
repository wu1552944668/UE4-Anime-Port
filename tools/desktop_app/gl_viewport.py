"""Hardware-accelerated Qt6 QOpenGLWidget 3D viewport with GLSL anime toon shader & glTF rendering."""

from __future__ import annotations

import ctypes
import math
from pathlib import Path

import numpy as np
from OpenGL import GL
from PIL import Image
from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QImage, QSurfaceFormat
from PySide6.QtOpenGLWidgets import QOpenGLWidget

from .gltf_loader import LoadedModel, MeshPrimitiveData

VERT_SHADER_SRC = """
#version 330 core
layout(location = 0) in vec3 a_pos;
layout(location = 1) in vec3 a_normal;
layout(location = 2) in vec2 a_uv;

uniform mat4 u_mvp;
uniform mat4 u_model;
uniform float u_glamor;
uniform float u_bounce;
uniform int u_deform_chest;
uniform float u_outline_push;

out vec3 v_normal;
out vec3 v_world_pos;
out vec2 v_uv;

void main() {
    vec3 p = a_pos;
    vec3 n = normalize(a_normal + vec3(0.0, 1e-5, 0.0));

    if (u_deform_chest == 1 && p.y > 1.05 && p.y < 1.31 && p.z > 0.01 && abs(p.x) < 0.19) {
        float dl = length(vec2((p.x + 0.072) * 1.15, (p.y - 1.195) * 1.05));
        float dr = length(vec2((p.x - 0.072) * 1.15, (p.y - 1.195) * 1.05));
        float wl = exp(-dl * dl / 0.0068);
        float wr = exp(-dr * dr / 0.0068);
        float w = clamp(wl + wr, 0.0, 1.0) * smoothstep(0.01, 0.07, p.z);
        float delta = (u_glamor - 1.0) * 0.045;
        p.z += w * (delta + abs(u_bounce) * 0.015);
        p.y += w * (delta * 0.18 + u_bounce * 0.035);
        p.x += sign(p.x) * w * delta * 0.16;
    }

    if (u_outline_push > 0.0) {
        p += n * u_outline_push;
    }

    vec4 wp = u_model * vec4(p, 1.0);
    v_world_pos = wp.xyz;
    v_normal = normalize(mat3(u_model) * n);
    v_uv = a_uv;
    gl_Position = u_mvp * vec4(p, 1.0);
}
"""

FRAG_SHADER_SRC = """
#version 330 core
in vec3 v_normal;
in vec3 v_world_pos;
in vec2 v_uv;

uniform sampler2D u_tex;
uniform int u_has_tex;
uniform vec3 u_base_color;
uniform vec3 u_cam_pos;
uniform int u_is_outline;
uniform int u_alpha_mode; // 0=opaque, 1=mask, 2=blend
uniform int u_is_face_or_skin;

out vec4 fragColor;

void main() {
    if (u_is_outline == 1) {
        fragColor = vec4(0.16, 0.12, 0.18, 1.0);
        return;
    }

    vec4 texCol = vec4(u_base_color, 1.0);
    if (u_has_tex == 1) {
        vec4 s = texture(u_tex, v_uv);
        if (u_alpha_mode == 1) {
            if (s.a < 0.33) discard;
            texCol = vec4(s.rgb * u_base_color, 1.0);
        } else if (u_alpha_mode == 2) {
            if (s.a < 0.02) discard;
            texCol = vec4(s.rgb * u_base_color, s.a);
        } else {
            // Opaque UE4 Toon materials (e.g. face_eyebase, face_constant, cloth) pack specular masks in Alpha!
            texCol = vec4(s.rgb * u_base_color, 1.0);
        }
    }

    // Translucent eye highlights/brows/lashes stay crisp without dark shadow muddying
    if (u_alpha_mode == 2 && u_is_face_or_skin == 1) {
        fragColor = vec4(clamp(texCol.rgb, 0.0, 1.0), texCol.a);
        return;
    }

    vec3 N = normalize(v_normal);
    vec3 L = normalize(vec3(0.34, 0.68, 0.88));
    vec3 V = normalize(u_cam_pos - v_world_pos);
    float ndl = dot(N, L) * 0.5 + 0.5;
    float lum = dot(texCol.rgb, vec3(0.299, 0.587, 0.114));

    vec3 finalRgb;
    if (u_is_face_or_skin == 1) {
        // Flattering soft anime skin/face shading
        float toon = mix(0.84, 0.99, smoothstep(0.30, 0.62, ndl));
        float rim = pow(1.0 - max(dot(N, V), 0.0), 3.6) * 0.045;
        finalRgb = texCol.rgb * toon + vec3(1.0, 0.94, 0.96) * rim;
    } else {
        // Balanced cloth & hair cel shading that preserves pleats/folds even on pure white dresses
        float toon = mix(0.64, 0.96, smoothstep(0.28, 0.70, ndl));
        float rimFade = 1.0 - smoothstep(0.65, 0.95, lum);
        float rim = pow(1.0 - max(dot(N, V), 0.0), 3.2) * 0.09 * rimFade;
        finalRgb = texCol.rgb * toon + vec3(0.92, 0.88, 1.0) * rim;
    }

    fragColor = vec4(clamp(finalRgb, 0.0, 1.0), texCol.a);
}
"""

LINE_VERT_SRC = """
#version 330 core
layout(location = 0) in vec3 a_pos;
uniform mat4 u_vp;
void main() {
    gl_Position = u_vp * vec4(a_pos, 1.0);
}
"""

LINE_FRAG_SRC = """
#version 330 core
uniform vec4 u_color;
out vec4 fragColor;
void main() {
    fragColor = u_color;
}
"""


def _compile_program(vs_src: str, fs_src: str) -> int:
    vs = GL.glCreateShader(GL.GL_VERTEX_SHADER)
    GL.glShaderSource(vs, vs_src)
    GL.glCompileShader(vs)
    if not GL.glGetShaderiv(vs, GL.GL_COMPILE_STATUS):
        raise RuntimeError(GL.glGetShaderInfoLog(vs).decode(errors="ignore"))

    fs = GL.glCreateShader(GL.GL_FRAGMENT_SHADER)
    GL.glShaderSource(fs, fs_src)
    GL.glCompileShader(fs)
    if not GL.glGetShaderiv(fs, GL.GL_COMPILE_STATUS):
        raise RuntimeError(GL.glGetShaderInfoLog(fs).decode(errors="ignore"))

    prog = GL.glCreateProgram()
    GL.glAttachShader(prog, vs)
    GL.glAttachShader(prog, fs)
    GL.glLinkProgram(prog)
    if not GL.glGetProgramiv(prog, GL.GL_LINK_STATUS):
        raise RuntimeError(GL.glGetProgramInfoLog(prog).decode(errors="ignore"))
    GL.glDeleteShader(vs)
    GL.glDeleteShader(fs)
    return prog


def _perspective(fovy_rad: float, aspect: float, znear: float, zfar: float) -> np.ndarray:
    f = 1.0 / math.tan(max(0.1, fovy_rad) * 0.5)
    m = np.zeros((4, 4), dtype=np.float32)
    m[0, 0] = f / max(0.1, aspect)
    m[1, 1] = f
    m[2, 2] = (zfar + znear) / (znear - zfar)
    m[2, 3] = (2.0 * zfar * znear) / (znear - zfar)
    m[3, 2] = -1.0
    return m


def _look_at(eye: np.ndarray, target: np.ndarray, up: np.ndarray) -> np.ndarray:
    f = target - eye
    f = f / (np.linalg.norm(f) + 1e-8)
    s = np.cross(f, up)
    s = s / (np.linalg.norm(s) + 1e-8)
    u = np.cross(s, f)
    m = np.eye(4, dtype=np.float32)
    m[0, :3] = s
    m[1, :3] = u
    m[2, :3] = -f
    m[0, 3] = -np.dot(s, eye)
    m[1, 3] = -np.dot(u, eye)
    m[2, 3] = np.dot(f, eye)
    return m


def _translation(tx: float, ty: float, tz: float) -> np.ndarray:
    m = np.eye(4, dtype=np.float32)
    m[0, 3] = tx
    m[1, 3] = ty
    m[2, 3] = tz
    return m


def smoothstep_py(e0: float, e1: float, x: float) -> float:
    t = max(0.0, min(1.0, (x - e0) / max(1e-6, e1 - e0)))
    return t * t * (3.0 - 2.0 * t)


def build_procedural_anime_head(cache_dir: Path | None = None) -> MeshPrimitiveData:
    """Emergency fallback head ONLY used if game retail Paks are unavailable."""
    tex_path: Path | None = None
    if cache_dir is not None:
        cache_dir.mkdir(parents=True, exist_ok=True)
        tex_path = cache_dir / "_anime_head_face_v2.png"
        if not tex_path.exists():
            from PIL import ImageDraw

            img = Image.new("RGBA", (512, 512), (255, 228, 214, 255))
            dr = ImageDraw.Draw(img)
            dr.ellipse((118, 286, 178, 318), fill=(255, 182, 184, 255))
            dr.ellipse((334, 286, 394, 318), fill=(255, 182, 184, 255))
            for cx in (176, 336):
                dr.arc((cx - 34, 232, cx + 34, 280), start=190, end=350, fill=(44, 30, 42, 255), width=6)
                dr.ellipse((cx - 26, 242, cx + 26, 286), fill=(252, 252, 255, 255))
                dr.ellipse((cx - 19, 244, cx + 19, 286), fill=(88, 104, 205, 255))
                dr.ellipse((cx - 11, 254, cx + 11, 278), fill=(42, 50, 124, 255))
                dr.ellipse((cx - 15, 248, cx - 4, 259), fill=(255, 255, 255, 255))
                dr.arc((cx - 26, 212, cx + 26, 234), start=200, end=340, fill=(115, 88, 96, 255), width=3)
            dr.arc((240, 318, 272, 335), start=15, end=165, fill=(210, 122, 126, 255), width=3)
            img.save(tex_path, "PNG")

    rings, segs = 24, 28
    verts, norms, uvs, indices = [], [], [], []
    for iy in range(rings + 1):
        v = iy / rings
        y = 1.352 + v * 0.223
        sv = max(0.0, (v - 0.16) / 0.84)
        rx = 0.055 if v < 0.16 else 0.092 * (math.sin(sv * math.pi) ** 0.72)
        rz = 0.055 if v < 0.16 else 0.098 * (math.sin(sv * math.pi) ** 0.72)
        for ix in range(segs + 1):
            u = ix / segs
            ang = (u - 0.5) * 2.0 * math.pi
            sx, cz_dir = math.sin(ang), math.cos(ang)
            verts.append([sx * rx, y, cz_dir * rz])
            norms.append([sx, (v - 0.5), cz_dir])
            uvs.append([0.5 + sx * 0.42, 0.82 - v * 0.64] if cz_dir > 0.1 else [0.05, 0.05])
    row = segs + 1
    for iy in range(rings):
        for ix in range(segs):
            a = iy * row + ix
            indices.extend([a, a + row, a + 1, a + 1, a + row, a + row + 1])

    return MeshPrimitiveData(
        positions=np.array(verts, dtype=np.float32),
        normals=np.array(norms, dtype=np.float32),
        uvs=np.array(uvs, dtype=np.float32),
        indices=np.array(indices, dtype=np.uint32),
        material_name="anime_head_skin",
        texture_path=tex_path,
        is_face=True,
    )


class _GpuPrimitive:
    def __init__(
        self,
        vao: int,
        vbo: int,
        ebo: int,
        index_count: int,
        tex_id: int,
        is_outline: bool,
        is_skin: bool,
        is_face: bool,
        alpha_mode: str,
    ):
        self.vao = vao
        self.vbo = vbo
        self.ebo = ebo
        self.index_count = index_count
        self.tex_id = tex_id
        self.is_outline = is_outline
        self.is_skin = is_skin
        self.is_face = is_face
        self.alpha_mode = alpha_mode


class StarlitGLViewport(QOpenGLWidget):
    """Real-time OpenGL 3.3 3D viewport rendering Starlit Season glTF idol face, hair & costume models."""

    def __init__(self, parent=None) -> None:
        fmt = QSurfaceFormat()
        fmt.setVersion(3, 3)
        fmt.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
        fmt.setDepthBufferSize(24)
        fmt.setSamples(4)
        QSurfaceFormat.setDefaultFormat(fmt)
        super().__init__(parent)
        self.setFormat(fmt)
        self.setMinimumSize(520, 520)

        # Camera state (front-angled flattering idol portrait framing)
        self.yaw = 0.16
        self.pitch = 0.05
        self.dist = 2.25
        self.target = np.array([0.0, 0.88, 0.0], dtype=np.float32)
        self.focal_length = 50.0

        # Live character parameters
        self.glamor_scale = 1.15
        self.mass_scale = 1.20
        self.damping_scale = 0.75
        self.show_outline = True
        self.show_grid = True
        self.skin_tint = (1.0, 0.985, 0.975)

        # Spring physics state
        self._bounce_pos = 0.0
        self._bounce_vel = 0.0

        # Pending / uploaded scene data
        self._pending_models: list[tuple[LoadedModel, tuple[float, float, float], bool]] = []
        self._gpu_groups: list[tuple[list[_GpuPrimitive], np.ndarray, bool]] = []
        self._tex_cache: dict[str, int] = {}

        self._prog = 0
        self._line_prog = 0
        self._grid_vao = 0
        self._grid_count = 0
        self._ring_vao = 0
        self._ring_count = 0
        self._gl_ready = False

        self._last_mouse = QPoint()
        self._drag_btn = Qt.MouseButton.NoButton

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(16)

    def set_view_preset(self, mode: str) -> None:
        if mode == "full":
            self.yaw, self.pitch, self.dist = 0.16, 0.05, 2.25
            self.target[:] = [0.0, 0.88, 0.0]
        elif mode == "upper":
            self.yaw, self.pitch, self.dist = 0.14, 0.04, 1.08
            self.target[:] = [0.0, 1.24, 0.0]
        elif mode == "face":
            self.yaw, self.pitch, self.dist = 0.08, 0.02, 0.56
            self.target[:] = [0.0, 1.46, 0.0]
        elif mode == "low":
            self.yaw, self.pitch, self.dist = 0.28, -0.40, 1.85
            self.target[:] = [0.0, 0.84, 0.0]
        elif mode == "back":
            self.yaw, self.pitch, self.dist = math.pi - 0.18, 0.06, 2.25
            self.target[:] = [0.0, 0.88, 0.0]
        self.update()

    def trigger_bounce(self, velocity_scale: float = 1.2) -> None:
        self._bounce_vel = 0.95 * self.mass_scale * min(2.2, velocity_scale)

    def set_scene_models(
        self,
        body_model: LoadedModel | None,
        hair_model: LoadedModel | None = None,
        face_model: LoadedModel | None = None,
        add_head_bridge: bool = True,
        cache_dir: Path | None = None,
    ) -> None:
        """Upload body, real idol face, and hair aligned to the exact AO_Head skeleton anchor."""
        items: list[tuple[LoadedModel, tuple[float, float, float], bool]] = []
        head_anchor = (0.0, 1.37547, 0.0046)

        if body_model:
            items.append((body_model, (0.0, 0.0, 0.0), True))
            head_anchor = body_model.head_anchor

        if face_model:
            items.append((face_model, (0.0, 0.0, 0.0), False))
            head_anchor = face_model.head_anchor
        elif body_model and add_head_bridge:
            head_prim = build_procedural_anime_head(cache_dir=cache_dir)
            head_mdl = LoadedModel(name="_anime_head", gltf_path=Path("_head"), primitives=[head_prim])
            items.append((head_mdl, (0.0, 0.0, 0.0), False))

        if hair_model:
            # SK_chr_*_hair is authored in Root_Head space -> attach directly to AO_Head (0.0, 1.37547, 0.0046)
            if float(hair_model.bbox_max[1]) < 0.75:
                hair_offset = head_anchor
            else:
                hair_offset = (0.0, 0.0, 0.0)
            items.append((hair_model, hair_offset, False))

        self._pending_models = items
        if self._gl_ready:
            self.makeCurrent()
            self._upload_pending()
            self.doneCurrent()
            self.update()

    def capture_card_qimage(self) -> QImage:
        return self.grabFramebuffer()

    # ------------------------------------------------------------------
    # OpenGL Lifecycle
    # ------------------------------------------------------------------
    def initializeGL(self) -> None:
        GL.glEnable(GL.GL_DEPTH_TEST)
        GL.glEnable(GL.GL_MULTISAMPLE)
        self._prog = _compile_program(VERT_SHADER_SRC, FRAG_SHADER_SRC)
        self._line_prog = _compile_program(LINE_VERT_SRC, LINE_FRAG_SRC)
        self._build_floor_grid()
        self._gl_ready = True
        if self._pending_models:
            self._upload_pending()

    def _build_floor_grid(self) -> None:
        lines = []
        for i in range(-6, 7):
            v = i * 0.25
            lines.extend([[v, 0.0, -1.5], [v, 0.0, 1.5], [-1.5, 0.0, v], [1.5, 0.0, v]])
        arr = np.array(lines, dtype=np.float32)
        self._grid_count = len(arr)
        self._grid_vao = GL.glGenVertexArrays(1)
        vbo = GL.glGenBuffers(1)
        GL.glBindVertexArray(self._grid_vao)
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, vbo)
        GL.glBufferData(GL.GL_ARRAY_BUFFER, arr.nbytes, arr, GL.GL_STATIC_DRAW)
        GL.glEnableVertexAttribArray(0)
        GL.glVertexAttribPointer(0, 3, GL.GL_FLOAT, GL.GL_FALSE, 12, ctypes.c_void_p(0))

        ring = []
        steps = 64
        for i in range(steps + 1):
            a = (i / steps) * math.pi * 2.0
            ring.append([math.cos(a) * 0.58, 0.003, math.sin(a) * 0.58])
        rarr = np.array(ring, dtype=np.float32)
        self._ring_count = len(rarr)
        self._ring_vao = GL.glGenVertexArrays(1)
        rvbo = GL.glGenBuffers(1)
        GL.glBindVertexArray(self._ring_vao)
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, rvbo)
        GL.glBufferData(GL.GL_ARRAY_BUFFER, rarr.nbytes, rarr, GL.GL_STATIC_DRAW)
        GL.glEnableVertexAttribArray(0)
        GL.glVertexAttribPointer(0, 3, GL.GL_FLOAT, GL.GL_FALSE, 12, ctypes.c_void_p(0))
        GL.glBindVertexArray(0)

    def _load_gl_texture(self, png_path: Path | None) -> int:
        if not png_path or not png_path.exists():
            return 0
        key = str(png_path.resolve())
        if key in self._tex_cache:
            return self._tex_cache[key]
        img = Image.open(png_path).convert("RGBA")
        raw = img.tobytes("raw", "RGBA")
        tex_id = GL.glGenTextures(1)
        GL.glBindTexture(GL.GL_TEXTURE_2D, tex_id)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR_MIPMAP_LINEAR)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, GL.GL_REPEAT)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, GL.GL_REPEAT)
        GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGBA, img.width, img.height, 0, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE, raw)
        GL.glGenerateMipmap(GL.GL_TEXTURE_2D)
        self._tex_cache[key] = tex_id
        return tex_id

    def _clear_gpu_groups(self) -> None:
        for prims, _, _ in self._gpu_groups:
            for gp in prims:
                GL.glDeleteVertexArrays(1, [gp.vao])
                GL.glDeleteBuffers(2, [gp.vbo, gp.ebo])
        self._gpu_groups.clear()

    def _upload_pending(self) -> None:
        self._clear_gpu_groups()
        for mdl, offset, deform_chest in self._pending_models:
            gpu_prims: list[_GpuPrimitive] = []
            for prim in mdl.primitives:
                interleaved = np.hstack([prim.positions, prim.normals, prim.uvs]).astype(np.float32)
                vao = GL.glGenVertexArrays(1)
                vbo = GL.glGenBuffers(1)
                ebo = GL.glGenBuffers(1)
                GL.glBindVertexArray(vao)
                GL.glBindBuffer(GL.GL_ARRAY_BUFFER, vbo)
                GL.glBufferData(GL.GL_ARRAY_BUFFER, interleaved.nbytes, interleaved, GL.GL_STATIC_DRAW)
                GL.glBindBuffer(GL.GL_ELEMENT_ARRAY_BUFFER, ebo)
                GL.glBufferData(GL.GL_ELEMENT_ARRAY_BUFFER, prim.indices.nbytes, prim.indices, GL.GL_STATIC_DRAW)

                stride = 8 * 4
                GL.glEnableVertexAttribArray(0)
                GL.glVertexAttribPointer(0, 3, GL.GL_FLOAT, GL.GL_FALSE, stride, ctypes.c_void_p(0))
                GL.glEnableVertexAttribArray(1)
                GL.glVertexAttribPointer(1, 3, GL.GL_FLOAT, GL.GL_FALSE, stride, ctypes.c_void_p(12))
                GL.glEnableVertexAttribArray(2)
                GL.glVertexAttribPointer(2, 2, GL.GL_FLOAT, GL.GL_FALSE, stride, ctypes.c_void_p(24))

                tex_id = self._load_gl_texture(prim.texture_path)
                gpu_prims.append(
                    _GpuPrimitive(
                        vao,
                        vbo,
                        ebo,
                        len(prim.indices),
                        tex_id,
                        prim.is_outline,
                        prim.is_skin,
                        prim.is_face,
                        prim.alpha_mode,
                    )
                )
            GL.glBindVertexArray(0)
            self._gpu_groups.append((gpu_prims, _translation(*offset), deform_chest))

    def paintGL(self) -> None:
        GL.glClearColor(0.082, 0.094, 0.140, 1.0)
        GL.glDepthMask(GL.GL_TRUE)
        GL.glClear(GL.GL_COLOR_BUFFER_BIT | GL.GL_DEPTH_BUFFER_BIT)

        w = max(1, self.width())
        h = max(1, self.height())
        fovy = 2.0 * math.atan(18.0 / max(18.0, self.focal_length))
        proj = _perspective(fovy, w / h, 0.05, 30.0)

        cp = math.cos(self.pitch)
        eye = self.target + np.array(
            [
                math.sin(self.yaw) * cp * self.dist,
                math.sin(self.pitch) * self.dist,
                math.cos(self.yaw) * cp * self.dist,
            ],
            dtype=np.float32,
        )
        view = _look_at(eye, self.target, np.array([0.0, 1.0, 0.0], dtype=np.float32))
        vp = proj @ view

        if self.show_grid:
            GL.glDisable(GL.GL_BLEND)
            GL.glUseProgram(self._line_prog)
            loc_vp = GL.glGetUniformLocation(self._line_prog, "u_vp")
            loc_col = GL.glGetUniformLocation(self._line_prog, "u_color")
            GL.glUniformMatrix4fv(loc_vp, 1, GL.GL_TRUE, vp)
            GL.glUniform4f(loc_col, 0.35, 0.42, 0.62, 0.35)
            GL.glBindVertexArray(self._grid_vao)
            GL.glDrawArrays(GL.GL_LINES, 0, self._grid_count)
            GL.glUniform4f(loc_col, 1.0, 0.44, 0.65, 0.85)
            GL.glBindVertexArray(self._ring_vao)
            GL.glDrawArrays(GL.GL_LINE_STRIP, 0, self._ring_count)

        GL.glUseProgram(self._prog)
        u_mvp = GL.glGetUniformLocation(self._prog, "u_mvp")
        u_model = GL.glGetUniformLocation(self._prog, "u_model")
        u_glamor = GL.glGetUniformLocation(self._prog, "u_glamor")
        u_bounce = GL.glGetUniformLocation(self._prog, "u_bounce")
        u_def = GL.glGetUniformLocation(self._prog, "u_deform_chest")
        u_push = GL.glGetUniformLocation(self._prog, "u_outline_push")
        u_has_tex = GL.glGetUniformLocation(self._prog, "u_has_tex")
        u_base_col = GL.glGetUniformLocation(self._prog, "u_base_color")
        u_cam = GL.glGetUniformLocation(self._prog, "u_cam_pos")
        u_is_out = GL.glGetUniformLocation(self._prog, "u_is_outline")
        u_amode = GL.glGetUniformLocation(self._prog, "u_alpha_mode")
        u_fs = GL.glGetUniformLocation(self._prog, "u_is_face_or_skin")

        GL.glUniform1f(u_glamor, float(self.glamor_scale))
        GL.glUniform1f(u_bounce, float(self._bounce_pos))
        GL.glUniform3f(u_cam, float(eye[0]), float(eye[1]), float(eye[2]))

        def _draw_prim(gp: _GpuPrimitive) -> None:
            GL.glUniform1i(u_fs, 1 if (gp.is_face or gp.is_skin) else 0)
            if gp.tex_id:
                GL.glActiveTexture(GL.GL_TEXTURE0)
                GL.glBindTexture(GL.GL_TEXTURE_2D, gp.tex_id)
                GL.glUniform1i(u_has_tex, 1)
                if gp.is_skin:
                    GL.glUniform3f(u_base_col, *self.skin_tint)
                else:
                    GL.glUniform3f(u_base_col, 1.0, 1.0, 1.0)
            else:
                GL.glUniform1i(u_has_tex, 0)
                if gp.is_skin or gp.is_face:
                    GL.glUniform3f(u_base_col, 0.99 * self.skin_tint[0], 0.89 * self.skin_tint[1], 0.83 * self.skin_tint[2])
                else:
                    GL.glUniform3f(u_base_col, 0.78, 0.82, 0.92)
            GL.glBindVertexArray(gp.vao)
            GL.glDrawElements(GL.GL_TRIANGLES, gp.index_count, GL.GL_UNSIGNED_INT, ctypes.c_void_p(0))

        # Pass 1: Opaque & Alpha-Masked surfaces
        GL.glDisable(GL.GL_BLEND)
        GL.glDisable(GL.GL_CULL_FACE)
        GL.glDepthMask(GL.GL_TRUE)
        GL.glDepthFunc(GL.GL_LESS)
        GL.glUniform1i(u_is_out, 0)
        GL.glUniform1f(u_push, 0.0)
        for prims, model_mat, deform_chest in self._gpu_groups:
            GL.glUniformMatrix4fv(u_mvp, 1, GL.GL_TRUE, vp @ model_mat)
            GL.glUniformMatrix4fv(u_model, 1, GL.GL_TRUE, model_mat)
            GL.glUniform1i(u_def, 1 if deform_chest else 0)
            for gp in prims:
                if gp.is_outline or gp.alpha_mode == "blend":
                    continue
                GL.glUniform1i(u_amode, 1 if gp.alpha_mode == "mask" else 0)
                _draw_prim(gp)

        # Pass 2: Inverted-Hull Cel Outlines
        if self.show_outline:
            GL.glEnable(GL.GL_CULL_FACE)
            GL.glCullFace(GL.GL_FRONT)
            GL.glUniform1i(u_is_out, 1)
            for prims, model_mat, deform_chest in self._gpu_groups:
                GL.glUniformMatrix4fv(u_mvp, 1, GL.GL_TRUE, vp @ model_mat)
                GL.glUniformMatrix4fv(u_model, 1, GL.GL_TRUE, model_mat)
                GL.glUniform1i(u_def, 1 if deform_chest else 0)
                for gp in prims:
                    if not gp.is_outline:
                        continue
                    GL.glUniform1f(u_push, 0.0008 if gp.is_face else 0.0014)
                    GL.glBindVertexArray(gp.vao)
                    GL.glDrawElements(GL.GL_TRIANGLES, gp.index_count, GL.GL_UNSIGNED_INT, ctypes.c_void_p(0))
            GL.glDisable(GL.GL_CULL_FACE)

        # Pass 3: Translucent anime eye layers (eyebrow, eyeshadow, iris specular, eyelens highlights)
        GL.glEnable(GL.GL_BLEND)
        GL.glBlendFunc(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA)
        GL.glDepthMask(GL.GL_FALSE)
        GL.glDepthFunc(GL.GL_LEQUAL)
        GL.glUniform1i(u_is_out, 0)
        GL.glUniform1f(u_push, 0.0)
        GL.glUniform1i(u_amode, 2)
        for prims, model_mat, deform_chest in self._gpu_groups:
            GL.glUniformMatrix4fv(u_mvp, 1, GL.GL_TRUE, vp @ model_mat)
            GL.glUniformMatrix4fv(u_model, 1, GL.GL_TRUE, model_mat)
            GL.glUniform1i(u_def, 1 if deform_chest else 0)
            for gp in prims:
                if gp.is_outline or gp.alpha_mode != "blend":
                    continue
                _draw_prim(gp)

        GL.glDepthMask(GL.GL_TRUE)
        GL.glDepthFunc(GL.GL_LESS)
        GL.glDisable(GL.GL_BLEND)
        GL.glBindVertexArray(0)

    def _tick(self) -> None:
        if abs(self._bounce_pos) > 1e-4 or abs(self._bounce_vel) > 1e-4:
            k = 28.0 / max(0.35, self.mass_scale)
            d = 4.5 * max(0.2, self.damping_scale)
            acc = -k * self._bounce_pos - d * self._bounce_vel
            self._bounce_vel += acc * 0.016
            self._bounce_pos += self._bounce_vel * 0.016
            self.update()

    # ------------------------------------------------------------------
    # Mouse Orbit / Pan / Zoom
    # ------------------------------------------------------------------
    def mousePressEvent(self, event) -> None:
        self._last_mouse = event.position().toPoint()
        self._drag_btn = event.button()

    def mouseReleaseEvent(self, event) -> None:
        self._drag_btn = Qt.MouseButton.NoButton

    def mouseMoveEvent(self, event) -> None:
        pos = event.position().toPoint()
        dx = pos.x() - self._last_mouse.x()
        dy = pos.y() - self._last_mouse.y()
        self._last_mouse = pos
        if self._drag_btn == Qt.MouseButton.LeftButton:
            self.yaw -= dx * 0.008
            self.pitch = max(-1.15, min(1.15, self.pitch + dy * 0.007))
            self.update()
        elif self._drag_btn in (Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton):
            self.target[1] = max(0.1, min(1.8, float(self.target[1]) + dy * 0.0025 * self.dist))
            self.target[0] = max(-0.8, min(0.8, float(self.target[0]) - dx * 0.0025 * self.dist))
            self.update()

    def wheelEvent(self, event) -> None:
        delta = event.angleDelta().y()
        self.dist = max(0.42, min(5.5, self.dist - delta * 0.0014))
        self.update()
