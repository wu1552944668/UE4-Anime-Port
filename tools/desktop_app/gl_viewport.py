"""Hardware-accelerated Qt6 QOpenGLWidget 3D viewport with Starlit Season multi-texture anime cel shader."""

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

BG_VERT_SRC = """
#version 330 core
out vec2 v_uv;
void main() {
    vec2 pos[3] = vec2[3](vec2(-1.0, -1.0), vec2(3.0, -1.0), vec2(-1.0, 3.0));
    v_uv = pos[gl_VertexID] * 0.5 + 0.5;
    gl_Position = vec4(pos[gl_VertexID], 0.9999, 1.0);
}
"""

BG_FRAG_SRC = """
#version 330 core
in vec2 v_uv;
uniform vec3 u_bg_top;
uniform vec3 u_bg_bot;
uniform vec3 u_bg_glow;
out vec4 fragColor;
void main() {
    vec3 col = mix(u_bg_bot, u_bg_top, smoothstep(0.0, 1.0, v_uv.y));
    float d = length((v_uv - vec2(0.5, 0.54)) * vec2(1.15, 0.95));
    float glow = exp(-d * d * 3.8);
    col += u_bg_glow * glow * 0.34;
    fragColor = vec4(col, 1.0);
}
"""

VERT_SHADER_SRC = """
#version 330 core
layout(location = 0) in vec3 a_pos;
layout(location = 1) in vec3 a_normal;
layout(location = 2) in vec2 a_uv;
layout(location = 3) in float a_outline_w;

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
        float w_scale = clamp(a_outline_w, 0.18, 1.0);
        p += n * (u_outline_push * w_scale);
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
uniform sampler2D u_lut_tex;
uniform sampler2D u_sdw_tex;
uniform sampler2D u_nml_tex;
uniform sampler2D u_ref_tex;
uniform sampler2D u_cheek_tex;

uniform int u_has_tex;
uniform int u_has_lut;
uniform int u_has_sdw;
uniform int u_has_nml;
uniform int u_has_ref;
uniform int u_has_cheek;

uniform vec3 u_base_color;
uniform vec3 u_cam_pos;
uniform vec3 u_light_dir;
uniform vec3 u_light_tint;
uniform vec3 u_rim_tint;
uniform int u_is_outline;
uniform int u_alpha_mode; // 0=opaque, 1=mask, 2=blend
uniform int u_mat_kind;   // 0=cloth, 1=skin, 2=face, 3=hair

out vec4 fragColor;

vec3 perturbNormal(vec3 N, vec3 pos, vec2 uv) {
    vec3 mapN = texture(u_nml_tex, uv).xyz * 2.0 - 1.0;
    mapN.xy *= 0.65;
    vec3 dp1 = dFdx(pos);
    vec3 dp2 = dFdy(pos);
    vec2 duv1 = dFdx(uv);
    vec2 duv2 = dFdy(uv);
    vec3 dp2perp = cross(dp2, N);
    vec3 dp1perp = cross(N, dp1);
    vec3 T = dp2perp * duv1.x + dp1perp * duv2.x;
    vec3 B = dp2perp * duv1.y + dp1perp * duv2.y;
    float invmax = inversesqrt(max(dot(T, T), dot(B, B)) + 1e-6);
    mat3 TBN = mat3(T * invmax, B * invmax, N);
    return normalize(TBN * mapN);
}

void main() {
    vec4 baseS = vec4(u_base_color, 1.0);
    if (u_has_tex == 1) {
        baseS = texture(u_tex, v_uv);
    }

    // Surface-tinted anime outline (Starlit Season style: 36% of surface color instead of flat black!)
    if (u_is_outline == 1) {
        vec3 lineCol = (u_has_tex == 1) ? (baseS.rgb * 0.36) : vec3(0.24, 0.17, 0.22);
        if (u_mat_kind == 1 || u_mat_kind == 2) {
            lineCol = mix(lineCol, vec3(0.46, 0.28, 0.26), 0.45);
        }
        fragColor = vec4(clamp(lineCol, 0.05, 0.55), 1.0);
        return;
    }

    vec4 texCol = vec4(u_base_color, 1.0);
    if (u_has_tex == 1) {
        if (u_alpha_mode == 1) {
            if (baseS.a < 0.33) discard;
            texCol = vec4(baseS.rgb * u_base_color, 1.0);
        } else if (u_alpha_mode == 2) {
            if (baseS.a < 0.02) discard;
            texCol = vec4(baseS.rgb * u_base_color, baseS.a);
        } else {
            texCol = vec4(baseS.rgb * u_base_color, 1.0);
        }
    }

    // Translucent eye highlights / eyebrows / eyelashes stay crisp & vibrant
    if (u_alpha_mode == 2 && u_mat_kind == 2) {
        fragColor = vec4(clamp(texCol.rgb, 0.0, 1.0), texCol.a);
        return;
    }

    // Starlit Season anime cheek blush on face_base
    if (u_has_cheek == 1 && u_mat_kind == 2) {
        float blush = texture(u_cheek_tex, v_uv).g * 0.42;
        texCol.rgb = mix(texCol.rgb, vec3(1.0, 0.55, 0.56), clamp(blush, 0.0, 0.45));
    }

    vec3 N = normalize(v_normal);
    if (u_has_nml == 1 && u_mat_kind == 0) {
        N = perturbNormal(N, v_world_pos, v_uv);
    }
    vec3 L = normalize(u_light_dir);
    vec3 V = normalize(u_cam_pos - v_world_pos);
    vec3 H = normalize(L + V);

    // Half-Lambert base illumination
    float rawNdl = dot(N, L) * 0.5 + 0.5;

    // Artist-painted _sdw texture (A = baked fold/AO shadow, R = rim mask, G = emissive/sheen)
    float sdwAO = 1.0;
    float sdwRimMask = 0.65;
    float sdwEmissive = 0.0;
    if (u_has_sdw == 1) {
        vec4 sdw = texture(u_sdw_tex, v_uv);
        sdwAO = (sdw.a < 0.99) ? sdw.a : sdw.r;
        sdwRimMask = clamp(sdw.r, 0.2, 1.0);
        sdwEmissive = sdw.g;
    }

    float shadeCoord;
    if (u_mat_kind == 2) {
        // Soft flattering idol face shading (never muddy around nose/cheeks)
        shadeCoord = clamp(smoothstep(0.24, 0.62, rawNdl) * mix(0.76, 1.0, sdwAO), 0.03, 0.98);
    } else if (u_mat_kind == 1) {
        // Anime skin cel shading with soft collarbone/under-chin AO
        shadeCoord = clamp(smoothstep(0.28, 0.64, rawNdl) * mix(0.70, 1.0, sdwAO), 0.03, 0.98);
    } else if (u_mat_kind == 3) {
        // Anime hair 2-step cel ramp + strand shadow
        shadeCoord = clamp(smoothstep(0.32, 0.66, rawNdl) * mix(0.58, 1.0, sdwAO), 0.03, 0.98);
    } else {
        // Stage costume crisp folds & pleats
        shadeCoord = clamp(smoothstep(0.28, 0.68, rawNdl) * mix(0.54, 1.0, sdwAO), 0.03, 0.98);
    }

    // Chromatic Bandai Namco cel shadow LUT (v=0 is warm shadow tint, v=1 is lit white)
    // Apply LUT with crisp 2-tone cel contrast so shadows have rich depth & color
    vec3 celShade;
    if (u_has_lut == 1) {
        vec3 lutCol = texture(u_lut_tex, vec2(0.5, shadeCoord)).rgb;
        if (u_mat_kind == 2) {
            celShade = mix(lutCol * 0.94, vec3(1.01, 1.00, 0.99), smoothstep(0.18, 0.65, shadeCoord));
        } else if (u_mat_kind == 1) {
            celShade = mix(lutCol * 0.90, vec3(1.00, 0.99, 0.98), smoothstep(0.20, 0.65, shadeCoord));
        } else if (u_mat_kind == 3) {
            celShade = mix(lutCol * 0.80, vec3(1.03, 1.01, 1.01), smoothstep(0.25, 0.68, shadeCoord));
        } else {
            celShade = mix(lutCol * 0.78, vec3(1.00, 1.00, 1.00), smoothstep(0.22, 0.68, shadeCoord));
        }
    } else if (u_mat_kind == 1 || u_mat_kind == 2) {
        celShade = mix(vec3(0.86, 0.69, 0.64), vec3(1.00, 0.99, 0.98), shadeCoord);
    } else if (u_mat_kind == 3) {
        celShade = mix(vec3(0.60, 0.50, 0.58), vec3(1.02, 1.00, 1.00), shadeCoord);
    } else {
        celShade = mix(vec3(0.64, 0.63, 0.72), vec3(1.00, 1.00, 1.00), shadeCoord);
    }

    vec3 litRgb = texCol.rgb * celShade * u_light_tint;

    // Hair angel-ring specular (_hair_ref) & cloth satin/metallic highlight
    if (u_mat_kind == 3) {
        float specBand = pow(max(dot(N, H), 0.0), 26.0) * 0.14;
        if (u_has_ref == 1) {
            float elev = clamp(dot(N, V) * 0.16, -0.14, 0.14);
            float hMask = texture(u_ref_tex, vec2(v_uv.x, clamp(v_uv.y + elev, 0.01, 0.99))).r;
            litRgb += (texCol.rgb * 0.55 + vec3(0.22, 0.20, 0.26)) * hMask * 0.38;
        }
        litRgb += vec3(0.95, 0.90, 1.0) * specBand;
    } else if (u_mat_kind == 0) {
        float clothSpec = pow(max(dot(N, H), 0.0), 32.0) * 0.14 * sdwRimMask;
        litRgb += vec3(1.0, 0.97, 0.94) * clothSpec;
        if (sdwEmissive > 0.15) {
            litRgb += texCol.rgb * sdwEmissive * 0.16;
        }
    }

    // Crisp anime rim light (fades gently on pure white fabrics to prevent highlight clipping)
    float lum = dot(texCol.rgb, vec3(0.299, 0.587, 0.114));
    float rimFade = 1.0 - smoothstep(0.68, 0.95, lum);
    float rimBase = pow(1.0 - max(dot(N, V), 0.0), 3.6);
    float rimStrength = (u_mat_kind == 2) ? 0.05 : ((u_mat_kind == 1) ? 0.08 : 0.14 * sdwRimMask * rimFade);
    litRgb += u_rim_tint * rimBase * rimStrength;

    // Preserve rich blacks & anime color vibrancy (NO lifted-black tone curve!)
    vec3 finalRgb = clamp(litRgb, 0.0, 1.0);
    float finalLum = dot(finalRgb, vec3(0.299, 0.587, 0.114));
    finalRgb = mix(vec3(finalLum), finalRgb, 1.08);

    fragColor = vec4(clamp(finalRgb, 0.0, 1.0), texCol.a);
}
"""

LINE_VERT_SRC = """
#version 330 core
layout(location = 0) in vec3 a_pos;
uniform mat4 u_vp;
out vec3 v_pos;
void main() {
    v_pos = a_pos;
    gl_Position = u_vp * vec4(a_pos, 1.0);
}
"""

LINE_FRAG_SRC = """
#version 330 core
in vec3 v_pos;
uniform vec4 u_color;
uniform int u_is_shadow;
out vec4 fragColor;
void main() {
    if (u_is_shadow == 1) {
        float r = length(v_pos.xz) / 0.42;
        float a = exp(-r * r * 3.2) * 0.46;
        fragColor = vec4(0.03, 0.03, 0.07, a);
        return;
    }
    fragColor = u_color;
}
"""

LIGHTING_PRESETS: dict[str, dict[str, tuple[float, float, float]]] = {
    "stage_warm": {
        "dir": (0.36, 0.62, 0.86),
        "tint": (1.03, 1.00, 0.99),
        "rim": (1.00, 0.86, 0.98),
        "bg_top": (0.11, 0.13, 0.22),
        "bg_bot": (0.06, 0.07, 0.12),
        "bg_glow": (0.72, 0.44, 0.68),
    },
    "studio_soft": {
        "dir": (0.24, 0.52, 0.92),
        "tint": (1.01, 1.01, 1.02),
        "rim": (0.85, 0.94, 1.00),
        "bg_top": (0.15, 0.18, 0.27),
        "bg_bot": (0.09, 0.10, 0.16),
        "bg_glow": (0.48, 0.64, 0.90),
    },
    "daylight": {
        "dir": (0.48, 0.78, 0.72),
        "tint": (1.04, 1.02, 0.97),
        "rim": (1.00, 0.96, 0.88),
        "bg_top": (0.18, 0.24, 0.36),
        "bg_bot": (0.10, 0.13, 0.20),
        "bg_glow": (0.78, 0.82, 0.95),
    },
}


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
        lut_id: int,
        sdw_id: int,
        nml_id: int,
        ref_id: int,
        cheek_id: int,
        is_outline: bool,
        mat_kind: int,
        alpha_mode: str,
    ):
        self.vao = vao
        self.vbo = vbo
        self.ebo = ebo
        self.index_count = index_count
        self.tex_id = tex_id
        self.lut_id = lut_id
        self.sdw_id = sdw_id
        self.nml_id = nml_id
        self.ref_id = ref_id
        self.cheek_id = cheek_id
        self.is_outline = is_outline
        self.mat_kind = mat_kind
        self.alpha_mode = alpha_mode


class StarlitGLViewport(QOpenGLWidget):
    """Real-time OpenGL 3.3 3D viewport with Starlit Season LUT/NML/SDW/REF/Blush anime cel shader."""

    def __init__(self, parent=None) -> None:
        fmt = QSurfaceFormat()
        fmt.setVersion(3, 3)
        fmt.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
        fmt.setDepthBufferSize(24)
        fmt.setSamples(4)
        QSurfaceFormat.setDefaultFormat(fmt)
        super().__init__(parent)
        self.setFormat(fmt)
        self.setMinimumSize(420, 380)

        # Camera state (flattering 3/4 idol portrait framing)
        self.yaw = 0.18
        self.pitch = 0.04
        self.dist = 2.18
        self.target = np.array([0.0, 0.88, 0.0], dtype=np.float32)
        self.focal_length = 52.0

        # Live character & studio parameters
        self.glamor_scale = 1.15
        self.mass_scale = 1.20
        self.damping_scale = 0.75
        self.show_outline = True
        self.show_grid = True
        self.lighting_preset = "stage_warm"
        self.skin_tint = (1.0, 0.99, 0.98)

        # Spring physics state
        self._bounce_pos = 0.0
        self._bounce_vel = 0.0

        # Pending / uploaded scene data
        self._pending_models: list[tuple[LoadedModel, tuple[float, float, float], bool]] = []
        self._gpu_groups: list[tuple[list[_GpuPrimitive], np.ndarray, bool]] = []
        self._tex_cache: dict[str, int] = {}

        self._prog = 0
        self._bg_prog = 0
        self._bg_vao = 0
        self._line_prog = 0
        self._grid_vao = 0
        self._grid_count = 0
        self._ring_vao = 0
        self._ring_count = 0
        self._shadow_vao = 0
        self._shadow_count = 0
        self._gl_ready = False

        self._last_mouse = QPoint()
        self._drag_btn = Qt.MouseButton.NoButton

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(16)

    def set_lighting_preset(self, preset_key: str) -> None:
        if preset_key in LIGHTING_PRESETS:
            self.lighting_preset = preset_key
            self.update()

    def set_view_preset(self, mode: str) -> None:
        if mode == "full":
            self.yaw, self.pitch, self.dist = 0.18, 0.04, 2.18
            self.target[:] = [0.0, 0.88, 0.0]
        elif mode == "upper":
            self.yaw, self.pitch, self.dist = 0.15, 0.04, 1.02
            self.target[:] = [0.0, 1.24, 0.0]
        elif mode == "face":
            self.yaw, self.pitch, self.dist = 0.08, 0.02, 0.54
            self.target[:] = [0.0, 1.46, 0.0]
        elif mode == "low":
            self.yaw, self.pitch, self.dist = 0.28, -0.38, 1.82
            self.target[:] = [0.0, 0.84, 0.0]
        elif mode == "back":
            self.yaw, self.pitch, self.dist = math.pi - 0.18, 0.06, 2.18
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
            hair_offset = head_anchor if float(hair_model.bbox_max[1]) < 0.75 else (0.0, 0.0, 0.0)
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
        self._bg_prog = _compile_program(BG_VERT_SRC, BG_FRAG_SRC)
        self._bg_vao = GL.glGenVertexArrays(1)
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
            ring.append([math.cos(a) * 0.56, 0.003, math.sin(a) * 0.56])
        rarr = np.array(ring, dtype=np.float32)
        self._ring_count = len(rarr)
        self._ring_vao = GL.glGenVertexArrays(1)
        rvbo = GL.glGenBuffers(1)
        GL.glBindVertexArray(self._ring_vao)
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, rvbo)
        GL.glBufferData(GL.GL_ARRAY_BUFFER, rarr.nbytes, rarr, GL.GL_STATIC_DRAW)
        GL.glEnableVertexAttribArray(0)
        GL.glVertexAttribPointer(0, 3, GL.GL_FLOAT, GL.GL_FALSE, 12, ctypes.c_void_p(0))

        # Ground contact shadow disc (triangle fan)
        disc = [[0.0, 0.0015, 0.0]]
        for i in range(steps + 1):
            a = (i / steps) * math.pi * 2.0
            disc.append([math.cos(a) * 0.44, 0.0015, math.sin(a) * 0.44])
        darr = np.array(disc, dtype=np.float32)
        self._shadow_count = len(darr)
        self._shadow_vao = GL.glGenVertexArrays(1)
        svbo = GL.glGenBuffers(1)
        GL.glBindVertexArray(self._shadow_vao)
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, svbo)
        GL.glBufferData(GL.GL_ARRAY_BUFFER, darr.nbytes, darr, GL.GL_STATIC_DRAW)
        GL.glEnableVertexAttribArray(0)
        GL.glVertexAttribPointer(0, 3, GL.GL_FLOAT, GL.GL_FALSE, 12, ctypes.c_void_p(0))
        GL.glBindVertexArray(0)

    def _load_gl_texture(self, png_path: Path | None, clamp: bool = False) -> int:
        if not png_path or not png_path.exists():
            return 0
        key = f"{png_path.resolve()}:{'c' if clamp else 'r'}"
        if key in self._tex_cache:
            return self._tex_cache[key]
        img = Image.open(png_path).convert("RGBA")
        raw = img.tobytes("raw", "RGBA")
        tex_id = GL.glGenTextures(1)
        GL.glBindTexture(GL.GL_TEXTURE_2D, tex_id)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR_MIPMAP_LINEAR)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
        wrap = GL.GL_CLAMP_TO_EDGE if clamp else GL.GL_REPEAT
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, wrap)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, wrap)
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
                ow = (
                    prim.outline_weights.reshape(-1, 1).astype(np.float32)
                    if prim.outline_weights is not None and len(prim.outline_weights) == len(prim.positions)
                    else np.full((len(prim.positions), 1), 0.55, dtype=np.float32)
                )
                interleaved = np.hstack([prim.positions, prim.normals, prim.uvs, ow]).astype(np.float32)
                vao = GL.glGenVertexArrays(1)
                vbo = GL.glGenBuffers(1)
                ebo = GL.glGenBuffers(1)
                GL.glBindVertexArray(vao)
                GL.glBindBuffer(GL.GL_ARRAY_BUFFER, vbo)
                GL.glBufferData(GL.GL_ARRAY_BUFFER, interleaved.nbytes, interleaved, GL.GL_STATIC_DRAW)
                GL.glBindBuffer(GL.GL_ELEMENT_ARRAY_BUFFER, ebo)
                GL.glBufferData(GL.GL_ELEMENT_ARRAY_BUFFER, prim.indices.nbytes, prim.indices, GL.GL_STATIC_DRAW)

                stride = 9 * 4
                GL.glEnableVertexAttribArray(0)
                GL.glVertexAttribPointer(0, 3, GL.GL_FLOAT, GL.GL_FALSE, stride, ctypes.c_void_p(0))
                GL.glEnableVertexAttribArray(1)
                GL.glVertexAttribPointer(1, 3, GL.GL_FLOAT, GL.GL_FALSE, stride, ctypes.c_void_p(12))
                GL.glEnableVertexAttribArray(2)
                GL.glVertexAttribPointer(2, 2, GL.GL_FLOAT, GL.GL_FALSE, stride, ctypes.c_void_p(24))
                GL.glEnableVertexAttribArray(3)
                GL.glVertexAttribPointer(3, 1, GL.GL_FLOAT, GL.GL_FALSE, stride, ctypes.c_void_p(32))

                mat_kind = 2 if prim.is_face else (1 if prim.is_skin else (3 if prim.is_hair else 0))
                gpu_prims.append(
                    _GpuPrimitive(
                        vao=vao,
                        vbo=vbo,
                        ebo=ebo,
                        index_count=len(prim.indices),
                        tex_id=self._load_gl_texture(prim.texture_path),
                        lut_id=self._load_gl_texture(prim.lut_texture_path, clamp=True),
                        sdw_id=self._load_gl_texture(prim.sdw_texture_path),
                        nml_id=self._load_gl_texture(prim.nml_texture_path),
                        ref_id=self._load_gl_texture(prim.ref_texture_path),
                        cheek_id=self._load_gl_texture(prim.cheek_texture_path),
                        is_outline=prim.is_outline,
                        mat_kind=mat_kind,
                        alpha_mode=prim.alpha_mode,
                    )
                )
            GL.glBindVertexArray(0)
            self._gpu_groups.append((gpu_prims, _translation(*offset), deform_chest))

    def paintGL(self) -> None:
        lp = LIGHTING_PRESETS.get(self.lighting_preset, LIGHTING_PRESETS["stage_warm"])

        GL.glDepthMask(GL.GL_TRUE)
        GL.glClear(GL.GL_COLOR_BUFFER_BIT | GL.GL_DEPTH_BUFFER_BIT)

        # Pass 0: Starlit Stage Gradient Backdrop
        GL.glDisable(GL.GL_DEPTH_TEST)
        GL.glDisable(GL.GL_CULL_FACE)
        GL.glDisable(GL.GL_BLEND)
        GL.glUseProgram(self._bg_prog)
        GL.glUniform3f(GL.glGetUniformLocation(self._bg_prog, "u_bg_top"), *lp["bg_top"])
        GL.glUniform3f(GL.glGetUniformLocation(self._bg_prog, "u_bg_bot"), *lp["bg_bot"])
        GL.glUniform3f(GL.glGetUniformLocation(self._bg_prog, "u_bg_glow"), *lp["bg_glow"])
        GL.glBindVertexArray(self._bg_vao)
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)
        GL.glEnable(GL.GL_DEPTH_TEST)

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

        # Floor grid & soft ground contact shadow
        GL.glUseProgram(self._line_prog)
        loc_vp = GL.glGetUniformLocation(self._line_prog, "u_vp")
        loc_col = GL.glGetUniformLocation(self._line_prog, "u_color")
        loc_shd = GL.glGetUniformLocation(self._line_prog, "u_is_shadow")
        GL.glUniformMatrix4fv(loc_vp, 1, GL.GL_TRUE, vp)

        if self.show_grid:
            GL.glUniform1i(loc_shd, 0)
            GL.glEnable(GL.GL_BLEND)
            GL.glBlendFunc(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA)
            GL.glUniform4f(loc_col, 0.42, 0.50, 0.72, 0.25)
            GL.glBindVertexArray(self._grid_vao)
            GL.glDrawArrays(GL.GL_LINES, 0, self._grid_count)
            GL.glUniform4f(loc_col, 1.0, 0.50, 0.72, 0.72)
            GL.glBindVertexArray(self._ring_vao)
            GL.glDrawArrays(GL.GL_LINE_STRIP, 0, self._ring_count)

        GL.glEnable(GL.GL_BLEND)
        GL.glBlendFunc(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA)
        GL.glDepthMask(GL.GL_FALSE)
        GL.glUniform1i(loc_shd, 1)
        GL.glBindVertexArray(self._shadow_vao)
        GL.glDrawArrays(GL.GL_TRIANGLE_FAN, 0, self._shadow_count)
        GL.glDepthMask(GL.GL_TRUE)
        GL.glDisable(GL.GL_BLEND)

        # Character Shader Uniforms
        GL.glUseProgram(self._prog)
        u_mvp = GL.glGetUniformLocation(self._prog, "u_mvp")
        u_model = GL.glGetUniformLocation(self._prog, "u_model")
        u_glamor = GL.glGetUniformLocation(self._prog, "u_glamor")
        u_bounce = GL.glGetUniformLocation(self._prog, "u_bounce")
        u_def = GL.glGetUniformLocation(self._prog, "u_deform_chest")
        u_push = GL.glGetUniformLocation(self._prog, "u_outline_push")
        u_base_col = GL.glGetUniformLocation(self._prog, "u_base_color")
        u_cam = GL.glGetUniformLocation(self._prog, "u_cam_pos")
        u_is_out = GL.glGetUniformLocation(self._prog, "u_is_outline")
        u_amode = GL.glGetUniformLocation(self._prog, "u_alpha_mode")
        u_mkind = GL.glGetUniformLocation(self._prog, "u_mat_kind")

        GL.glUniform1i(GL.glGetUniformLocation(self._prog, "u_tex"), 0)
        GL.glUniform1i(GL.glGetUniformLocation(self._prog, "u_lut_tex"), 1)
        GL.glUniform1i(GL.glGetUniformLocation(self._prog, "u_sdw_tex"), 2)
        GL.glUniform1i(GL.glGetUniformLocation(self._prog, "u_nml_tex"), 3)
        GL.glUniform1i(GL.glGetUniformLocation(self._prog, "u_ref_tex"), 4)
        GL.glUniform1i(GL.glGetUniformLocation(self._prog, "u_cheek_tex"), 5)

        u_has_tex = GL.glGetUniformLocation(self._prog, "u_has_tex")
        u_has_lut = GL.glGetUniformLocation(self._prog, "u_has_lut")
        u_has_sdw = GL.glGetUniformLocation(self._prog, "u_has_sdw")
        u_has_nml = GL.glGetUniformLocation(self._prog, "u_has_nml")
        u_has_ref = GL.glGetUniformLocation(self._prog, "u_has_ref")
        u_has_chk = GL.glGetUniformLocation(self._prog, "u_has_cheek")

        GL.glUniform1f(u_glamor, float(self.glamor_scale))
        GL.glUniform1f(u_bounce, float(self._bounce_pos))
        GL.glUniform3f(u_cam, float(eye[0]), float(eye[1]), float(eye[2]))
        GL.glUniform3f(GL.glGetUniformLocation(self._prog, "u_light_dir"), *lp["dir"])
        GL.glUniform3f(GL.glGetUniformLocation(self._prog, "u_light_tint"), *lp["tint"])
        GL.glUniform3f(GL.glGetUniformLocation(self._prog, "u_rim_tint"), *lp["rim"])

        def _bind_tex(unit: int, tex_id: int, flag_loc: int) -> None:
            if tex_id:
                GL.glActiveTexture(GL.GL_TEXTURE0 + unit)
                GL.glBindTexture(GL.GL_TEXTURE_2D, tex_id)
                GL.glUniform1i(flag_loc, 1)
            else:
                GL.glUniform1i(flag_loc, 0)

        def _draw_prim(gp: _GpuPrimitive) -> None:
            GL.glUniform1i(u_mkind, gp.mat_kind)
            _bind_tex(0, gp.tex_id, u_has_tex)
            _bind_tex(1, gp.lut_id, u_has_lut)
            _bind_tex(2, gp.sdw_id, u_has_sdw)
            _bind_tex(3, gp.nml_id, u_has_nml)
            _bind_tex(4, gp.ref_id, u_has_ref)
            _bind_tex(5, gp.cheek_id, u_has_chk)

            if gp.tex_id:
                if gp.mat_kind == 1:
                    GL.glUniform3f(u_base_col, *self.skin_tint)
                else:
                    GL.glUniform3f(u_base_col, 1.0, 1.0, 1.0)
            else:
                if gp.mat_kind in (1, 2):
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

        # Pass 2: Surface-Tinted Delicate Cel Outlines (scaled by COLOR_0.a)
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
                    GL.glUniform1i(u_mkind, gp.mat_kind)
                    _bind_tex(0, gp.tex_id, u_has_tex)
                    GL.glUniform1f(u_push, 0.0010 if gp.mat_kind == 2 else 0.0017)
                    GL.glBindVertexArray(gp.vao)
                    GL.glDrawElements(GL.GL_TRIANGLES, gp.index_count, GL.GL_UNSIGNED_INT, ctypes.c_void_p(0))
            GL.glDisable(GL.GL_CULL_FACE)

        # Pass 3: Translucent anime eye highlights / brows / semi-translucent cloth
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
        GL.glActiveTexture(GL.GL_TEXTURE0)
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
