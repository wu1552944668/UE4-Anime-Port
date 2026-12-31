"""Hardware-accelerated Qt6 QOpenGLWidget 3D viewport with Starlit Season UE4-style
2048x2048 PCF shadow maps, linear HDR lighting, multi-pass Bloom, and 6-channel cel shader.
"""

from __future__ import annotations

import ctypes
import math
from collections import OrderedDict
from pathlib import Path

import numpy as np
from OpenGL import GL
from PIL import Image
from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QImage, QSurfaceFormat
from PySide6.QtOpenGLWidgets import QOpenGLWidget

from .gltf_loader import LoadedModel, MeshPrimitiveData

FULLSCREEN_VERT_SRC = """
#version 330 core
out vec2 v_uv;
void main() {
    vec2 pos[3] = vec2[3](vec2(-1.0, -1.0), vec2(3.0, -1.0), vec2(-1.0, 3.0));
    v_uv = pos[gl_VertexID] * 0.5 + 0.5;
    gl_Position = vec4(pos[gl_VertexID], 0.0, 1.0);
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
    float d = length((v_uv - vec2(0.5, 0.56)) * vec2(1.15, 0.92));
    float glow = exp(-d * d * 3.6);
    col += u_bg_glow * glow * 0.28;
    // Output in linear HDR space
    fragColor = vec4(pow(max(col, vec3(0.0)), vec3(2.2)), 1.0);
}
"""

SHADOW_VERT_SRC = """
#version 330 core
layout(location = 0) in vec3 a_pos;
uniform mat4 u_light_mvp;
uniform float u_glamor;
uniform float u_bounce;
uniform int u_deform_chest;
void main() {
    vec3 p = a_pos;
    if (u_deform_chest == 1 && p.y > 1.05 && p.y < 1.31 && p.z > 0.01 && abs(p.x) < 0.19) {
        float dl = length(vec2((p.x + 0.072) * 1.15, (p.y - 1.195) * 1.05));
        float dr = length(vec2((p.x - 0.072) * 1.15, (p.y - 1.195) * 1.05));
        float w = clamp(exp(-dl * dl / 0.0068) + exp(-dr * dr / 0.0068), 0.0, 1.0) * smoothstep(0.01, 0.07, p.z);
        float delta = (u_glamor - 1.0) * 0.045;
        p.z += w * (delta + abs(u_bounce) * 0.015);
        p.y += w * (delta * 0.18 + u_bounce * 0.035);
        p.x += sign(p.x) * w * delta * 0.16;
    }
    gl_Position = u_light_mvp * vec4(p, 1.0);
}
"""

SHADOW_FRAG_SRC = """
#version 330 core
void main() {}
"""

VERT_SHADER_SRC = """
#version 330 core
layout(location = 0) in vec3 a_pos;
layout(location = 1) in vec3 a_normal;
layout(location = 2) in vec2 a_uv;
layout(location = 3) in float a_outline_w;

uniform mat4 u_mvp;
uniform mat4 u_model;
uniform mat4 u_light_vp;
uniform float u_glamor;
uniform float u_bounce;
uniform int u_deform_chest;
uniform float u_outline_push;

out vec3 v_normal;
out vec3 v_world_pos;
out vec2 v_uv;
out vec4 v_light_pos;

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
        float w_scale = clamp(a_outline_w, 0.16, 1.0);
        p += n * (u_outline_push * w_scale);
    }

    vec4 wp = u_model * vec4(p, 1.0);
    v_world_pos = wp.xyz;
    v_normal = normalize(mat3(u_model) * n);
    v_uv = a_uv;
    v_light_pos = u_light_vp * wp;
    gl_Position = u_mvp * vec4(p, 1.0);
}
"""

FRAG_SHADER_SRC = """
#version 330 core
in vec3 v_normal;
in vec3 v_world_pos;
in vec2 v_uv;
in vec4 v_light_pos;

uniform sampler2D u_tex;
uniform sampler2D u_lut_tex;
uniform sampler2D u_sdw_tex;
uniform sampler2D u_nml_tex;
uniform sampler2D u_ref_tex;
uniform sampler2D u_cheek_tex;
uniform sampler2D u_shadow_map;

uniform int u_has_tex;
uniform int u_has_lut;
uniform int u_has_sdw;
uniform int u_has_nml;
uniform int u_has_ref;
uniform int u_has_cheek;
uniform int u_has_shadow_map;

uniform vec3 u_base_color;
uniform float u_part_alpha;
uniform float u_blush_strength;
uniform int u_stocking_mode;     // 0=off, 1=sheer/opaque tights, 2=fishnet
uniform vec3 u_stocking_color;
uniform float u_stocking_opacity;
uniform float u_stocking_height;
uniform vec3 u_cam_pos;
uniform vec3 u_light_dir;
uniform vec3 u_light_tint;
uniform vec3 u_rim_tint;
uniform int u_is_outline;
uniform int u_alpha_mode; // 0=opaque, 1=mask, 2=blend
uniform int u_mat_kind;   // 0=cloth, 1=skin, 2=face, 3=hair

out vec4 fragColor;

vec3 toLinear(vec3 c) { return pow(max(c, vec3(0.0)), vec3(2.2)); }

vec3 perturbNormal(vec3 N, vec3 pos, vec2 uv) {
    vec3 mapN = texture(u_nml_tex, uv).xyz * 2.0 - 1.0;
    mapN.xy *= 0.72;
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

float sampleSoftShadow(vec4 lightPos, float ndl_raw) {
    if (u_has_shadow_map == 0) return 1.0;
    vec3 proj = lightPos.xyz / max(lightPos.w, 1e-5);
    proj = proj * 0.5 + 0.5;
    if (proj.z > 0.999 || proj.x < 0.01 || proj.x > 0.99 || proj.y < 0.01 || proj.y > 0.99) {
        return 1.0;
    }
    float bias = max(0.0018 * (1.0 - max(ndl_raw, 0.0)), 0.00075);
    vec2 texel = 1.0 / vec2(textureSize(u_shadow_map, 0));
    float vis = 0.0;
    for (int x = -1; x <= 1; ++x) {
        for (int y = -1; y <= 1; ++y) {
            float d = texture(u_shadow_map, proj.xy + vec2(x, y) * texel * 1.45).r;
            vis += (proj.z - bias <= d) ? 1.0 : 0.0;
        }
    }
    return vis / 9.0;
}

void main() {
    vec4 baseS = vec4(u_base_color, 1.0);
    if (u_has_tex == 1) {
        baseS = texture(u_tex, v_uv);
    }

    // Surface-tinted delicate anime outline in linear space
    if (u_is_outline == 1) {
        vec3 lineSrgb = (u_has_tex == 1) ? (baseS.rgb * 0.34) : vec3(0.22, 0.16, 0.20);
        if (u_mat_kind == 1 || u_mat_kind == 2) {
            lineSrgb = mix(lineSrgb, vec3(0.45, 0.27, 0.25), 0.48);
        }
        fragColor = vec4(toLinear(clamp(lineSrgb, 0.04, 0.52)), 1.0);
        return;
    }

    vec4 texSrgb = vec4(u_base_color, 1.0);
    if (u_has_tex == 1) {
        if (u_alpha_mode == 1) {
            if (baseS.a < 0.33) discard;
            texSrgb = vec4(baseS.rgb * u_base_color, 1.0);
        } else if (u_alpha_mode == 2) {
            if (baseS.a < 0.02) discard;
            texSrgb = vec4(baseS.rgb * u_base_color, baseS.a);
        } else {
            texSrgb = vec4(baseS.rgb * u_base_color, 1.0);
        }
    }

    // Translucent anime eye highlights / brows stay sparkling (slight HDR pop for Bloom!)
    if (u_alpha_mode == 2 && u_mat_kind == 2) {
        vec3 lin = toLinear(texSrgb.rgb);
        float hi = smoothstep(0.72, 0.96, max(texSrgb.r, max(texSrgb.g, texSrgb.b)));
        fragColor = vec4(lin * (1.0 + hi * 0.45), texSrgb.a);
        return;
    }

    // Starlit Season anime cheek blush on face_base
    if (u_has_cheek == 1 && u_mat_kind == 2) {
        float blush = texture(u_cheek_tex, v_uv).g * u_blush_strength;
        texSrgb.rgb = mix(texSrgb.rgb, vec3(1.0, 0.50, 0.54), clamp(blush, 0.0, 0.78));
    }

    // Live Koikatsu-style procedural stockings / knee-highs / fishnets on leg skin
    if (u_mat_kind == 1 && u_stocking_mode > 0 && u_stocking_opacity > 0.01) {
        float hMask = 1.0 - smoothstep(u_stocking_height - 0.018, u_stocking_height + 0.008, v_world_pos.y);
        if (hMask > 0.001) {
            vec3 N_stk = normalize(v_normal);
            vec3 V_stk = normalize(u_cam_pos - v_world_pos);
            float ndv = clamp(abs(dot(N_stk, V_stk)), 0.0, 1.0);
            float fresnel = pow(1.0 - ndv, 1.65);
            float cov = u_stocking_opacity * mix(0.68, 1.18, fresnel);
            if (u_stocking_mode == 2) {
                float ang = atan(v_world_pos.x, v_world_pos.z);
                vec2 pNet = vec2(ang * 14.0, v_world_pos.y * 92.0);
                float d1 = abs(fract((pNet.x + pNet.y) * 0.5) - 0.5);
                float d2 = abs(fract((pNet.x - pNet.y) * 0.5) - 0.5);
                float netLine = 1.0 - smoothstep(0.055, 0.11, min(d1, d2));
                cov = max(netLine * max(u_stocking_opacity, 0.75), 0.12 * u_stocking_opacity);
            }
            float welt = smoothstep(u_stocking_height - 0.042, u_stocking_height - 0.024, v_world_pos.y)
                       * (1.0 - smoothstep(u_stocking_height - 0.016, u_stocking_height + 0.004, v_world_pos.y));
            if (u_stocking_height < 0.88) {
                cov = clamp(cov + welt * 0.28, 0.0, 0.98);
            }
            texSrgb.rgb = mix(texSrgb.rgb, u_stocking_color, clamp(cov * hMask, 0.0, 0.96));
        }
    }

    vec3 albedoLin = toLinear(texSrgb.rgb);
    vec3 N = normalize(v_normal);
    if (u_has_nml == 1 && u_mat_kind == 0) {
        N = perturbNormal(N, v_world_pos, v_uv);
    }
    vec3 L = normalize(u_light_dir);
    vec3 V = normalize(u_cam_pos - v_world_pos);
    vec3 H = normalize(L + V);

    float ndlSigned = dot(N, L);
    float rawNdl = ndlSigned * 0.5 + 0.5;
    float castShadow = sampleSoftShadow(v_light_pos, ndlSigned);

    // Artist-painted _sdw texture (A = baked fold/AO shadow, R = rim mask, G = emissive)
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
        // Idol face: soft hair-on-forehead shadow (never darkens eyes/cheeks harshly)
        float faceShadow = mix(0.62, 1.0, castShadow);
        shadeCoord = clamp(smoothstep(0.22, 0.58, rawNdl) * mix(0.78, 1.0, sdwAO) * faceShadow, 0.03, 0.98);
    } else if (u_mat_kind == 1) {
        // Skin: real chin-on-neck & collarbone soft shadow
        float skinShadow = mix(0.45, 1.0, castShadow);
        shadeCoord = clamp(smoothstep(0.26, 0.62, rawNdl) * mix(0.70, 1.0, sdwAO) * skinShadow, 0.03, 0.98);
    } else if (u_mat_kind == 3) {
        float hairShadow = mix(0.55, 1.0, castShadow);
        shadeCoord = clamp(smoothstep(0.30, 0.64, rawNdl) * mix(0.58, 1.0, sdwAO) * hairShadow, 0.03, 0.98);
    } else {
        float clothShadow = mix(0.42, 1.0, castShadow);
        shadeCoord = clamp(smoothstep(0.28, 0.66, rawNdl) * mix(0.54, 1.0, sdwAO) * clothShadow, 0.03, 0.98);
    }

    // Linearized Bandai Namco LUT colored cel shadow
    vec3 celShadeLin;
    if (u_has_lut == 1) {
        vec3 lutLin = toLinear(texture(u_lut_tex, vec2(0.5, shadeCoord)).rgb);
        if (u_mat_kind == 2) {
            celShadeLin = mix(lutLin * 0.88, vec3(1.04, 1.02, 1.00), smoothstep(0.20, 0.62, shadeCoord));
        } else if (u_mat_kind == 1) {
            celShadeLin = mix(lutLin * 0.80, vec3(1.02, 1.00, 0.98), smoothstep(0.22, 0.64, shadeCoord));
        } else if (u_mat_kind == 3) {
            celShadeLin = mix(lutLin * 0.64, vec3(1.05, 1.02, 1.02), smoothstep(0.24, 0.66, shadeCoord));
        } else {
            celShadeLin = mix(lutLin * 0.60, vec3(1.02, 1.02, 1.02), smoothstep(0.22, 0.66, shadeCoord));
        }
    } else if (u_mat_kind == 1 || u_mat_kind == 2) {
        celShadeLin = mix(toLinear(vec3(0.84, 0.66, 0.62)), vec3(1.02, 1.00, 0.98), shadeCoord);
    } else if (u_mat_kind == 3) {
        celShadeLin = mix(toLinear(vec3(0.56, 0.46, 0.54)), vec3(1.04, 1.02, 1.02), shadeCoord);
    } else {
        celShadeLin = mix(toLinear(vec3(0.60, 0.60, 0.68)), vec3(1.02, 1.02, 1.02), shadeCoord);
    }

    vec3 litLin = albedoLin * celShadeLin * u_light_tint;

    // Subtle cool sky ambient bounce in shadowed regions (UE4 SkyLight feel)
    litLin += albedoLin * vec3(0.06, 0.075, 0.12) * (1.0 - shadeCoord);

    // Hair angel-ring HDR specular & stage cloth satin/gold gleam
    if (u_mat_kind == 3) {
        float specBand = pow(max(dot(N, H), 0.0), 28.0) * 0.18 * castShadow;
        if (u_has_ref == 1) {
            float elev = clamp(dot(N, V) * 0.16, -0.14, 0.14);
            float hMask = texture(u_ref_tex, vec2(v_uv.x, clamp(v_uv.y + elev, 0.01, 0.99))).r;
            litLin += (albedoLin * 0.55 + vec3(0.22, 0.19, 0.28)) * hMask * 0.52 * castShadow;
        }
        litLin += vec3(0.95, 0.88, 1.05) * specBand;
    } else if (u_mat_kind == 0) {
        float clothSpec = pow(max(dot(N, H), 0.0), 34.0) * 0.24 * sdwRimMask * castShadow;
        litLin += vec3(1.05, 0.98, 0.92) * clothSpec;
        if (sdwEmissive > 0.15) {
            litLin += albedoLin * sdwEmissive * 0.45;
        }
    }

    // Crisp HDR anime rim light (triggers soft UE4-like Bloom on silhouettes!)
    float lum = dot(texSrgb.rgb, vec3(0.299, 0.587, 0.114));
    float rimFade = 1.0 - smoothstep(0.72, 0.96, lum);
    float rimBase = pow(1.0 - max(dot(N, V), 0.0), 3.4);
    float rimStrength = (u_mat_kind == 2) ? 0.07 : ((u_mat_kind == 1) ? 0.11 : 0.22 * sdwRimMask * rimFade);
    litLin += toLinear(u_rim_tint) * rimBase * rimStrength * mix(0.35, 1.0, castShadow);

    fragColor = vec4(max(litLin, vec3(0.0)), clamp(texSrgb.a * u_part_alpha, 0.0, 1.0));
}
"""

BLOOM_EXTRACT_FRAG_SRC = """
#version 330 core
in vec2 v_uv;
uniform sampler2D u_hdr_tex;
out vec4 fragColor;
void main() {
    vec3 c = texture(u_hdr_tex, v_uv).rgb;
    float br = max(c.r, max(c.g, c.b));
    float knee = smoothstep(0.82, 1.35, br);
    fragColor = vec4(c * knee, 1.0);
}
"""

BLUR_FRAG_SRC = """
#version 330 core
in vec2 v_uv;
uniform sampler2D u_img;
uniform vec2 u_dir;
out vec4 fragColor;
void main() {
    vec2 texel = 1.0 / vec2(textureSize(u_img, 0));
    float w[5] = float[](0.227027, 0.1945946, 0.1216216, 0.054054, 0.016216);
    vec3 res = texture(u_img, v_uv).rgb * w[0];
    for (int i = 1; i < 5; ++i) {
        vec2 off = u_dir * texel * float(i) * 1.4;
        res += texture(u_img, v_uv + off).rgb * w[i];
        res += texture(u_img, v_uv - off).rgb * w[i];
    }
    fragColor = vec4(res, 1.0);
}
"""

COMPOSITE_FRAG_SRC = """
#version 330 core
in vec2 v_uv;
uniform sampler2D u_hdr_tex;
uniform sampler2D u_bloom_tex;
out vec4 fragColor;

vec3 animeToneMap(vec3 x) {
    // Gentle highlight shoulder preserving vibrant anime colors & crisp whites
    vec3 a = x * (2.51 * x + 0.03);
    vec3 b = x * (2.43 * x + 0.59) + 0.14;
    vec3 aces = clamp(a / b, 0.0, 1.0);
    return mix(clamp(x, 0.0, 1.0), aces, 0.42);
}

void main() {
    vec3 hdr = texture(u_hdr_tex, v_uv).rgb;
    vec3 bloom = texture(u_bloom_tex, v_uv).rgb;
    vec3 col = hdr + bloom * 0.26;
    col = animeToneMap(col);
    // Subtle studio vignette
    float vg = 1.0 - smoothstep(0.55, 1.15, length((v_uv - 0.5) * vec2(1.1, 0.95))) * 0.12;
    col *= vg;
    // Linear -> sRGB
    vec3 srgb = pow(clamp(col, 0.0, 1.0), vec3(1.0 / 2.2));
    // Slight anime vibrancy polish
    float l = dot(srgb, vec3(0.299, 0.587, 0.114));
    srgb = mix(vec3(l), srgb, 1.06);
    fragColor = vec4(clamp(srgb, 0.0, 1.0), 1.0);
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
        float a = exp(-r * r * 3.0) * 0.52;
        fragColor = vec4(0.004, 0.004, 0.012, a);
        return;
    }
    fragColor = vec4(pow(max(u_color.rgb, vec3(0.0)), vec3(2.2)), u_color.a);
}
"""

LIGHTING_PRESETS: dict[str, dict[str, tuple[float, float, float]]] = {
    "stage_warm": {
        "dir": (0.38, 0.64, 0.84),
        "tint": (1.04, 1.01, 0.99),
        "rim": (1.00, 0.86, 0.98),
        "bg_top": (0.12, 0.14, 0.24),
        "bg_bot": (0.055, 0.065, 0.115),
        "bg_glow": (0.76, 0.46, 0.72),
    },
    "studio_soft": {
        "dir": (0.26, 0.54, 0.90),
        "tint": (1.02, 1.02, 1.03),
        "rim": (0.85, 0.94, 1.00),
        "bg_top": (0.16, 0.19, 0.28),
        "bg_bot": (0.09, 0.10, 0.16),
        "bg_glow": (0.48, 0.66, 0.92),
    },
    "daylight": {
        "dir": (0.48, 0.78, 0.72),
        "tint": (1.05, 1.03, 0.98),
        "rim": (1.00, 0.96, 0.88),
        "bg_top": (0.20, 0.26, 0.38),
        "bg_bot": (0.10, 0.13, 0.21),
        "bg_glow": (0.80, 0.84, 0.96),
    },
}

SHADOW_MAP_RES = 2048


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


def _ortho(l: float, r: float, b: float, t: float, n: float, f: float) -> np.ndarray:
    m = np.eye(4, dtype=np.float32)
    m[0, 0] = 2.0 / (r - l)
    m[1, 1] = 2.0 / (t - b)
    m[2, 2] = -2.0 / (f - n)
    m[0, 3] = -(r + l) / (r - l)
    m[1, 3] = -(t + b) / (t - b)
    m[2, 3] = -(f + n) / (f - n)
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
        material_name: str = "",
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
        self.material_name = material_name


class StarlitGLViewport(QOpenGLWidget):
    """Real-time OpenGL 3.3 3D viewport with 2K PCF shadows, Linear HDR, and multi-pass Bloom."""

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

        self.yaw = 0.18
        self.pitch = 0.04
        self.dist = 2.18
        self.target = np.array([0.0, 0.88, 0.0], dtype=np.float32)
        self.focal_length = 52.0

        self.glamor_scale = 1.15
        self.mass_scale = 1.20
        self.damping_scale = 0.75
        self.show_outline = True
        self.show_grid = True
        self.lighting_preset = "stage_warm"
        self.skin_tint = (1.0, 0.99, 0.98)
        self.hair_tint = (1.0, 1.0, 1.0)
        self.iris_tint = (1.0, 1.0, 1.0)
        self.eyebrow_tint = (1.0, 1.0, 1.0)
        self.eyelash_tint = (1.0, 1.0, 1.0)
        self.blush_strength = 0.44
        self.show_tears = False
        self.stocking_mode = 0
        self.stocking_color = (0.05, 0.05, 0.07)
        self.stocking_opacity = 0.62
        self.stocking_height = 0.78
        self.hair_offset_y = 0.0
        self.hair_offset_z = 0.0
        self.hair_scale = 1.0
        self.material_overrides: dict[str, dict[str, object]] = {}

        self._bounce_pos = 0.0
        self._bounce_vel = 0.0

        self._pending_models: list[tuple[LoadedModel, tuple[float, float, float], bool]] = []
        self._gpu_groups: list[tuple[list[_GpuPrimitive], np.ndarray, bool]] = []
        self._tex_cache: OrderedDict[str, int] = OrderedDict()
        self._max_cached_textures = 48

        self._prog = 0
        self._shadow_prog = 0
        self._bg_prog = 0
        self._bloom_ext_prog = 0
        self._blur_prog = 0
        self._comp_prog = 0
        self._line_prog = 0
        self._fs_vao = 0

        self._grid_vao = 0
        self._grid_count = 0
        self._ring_vao = 0
        self._ring_count = 0
        self._shadow_disc_vao = 0
        self._shadow_disc_count = 0

        # Shadow map FBO (2048x2048)
        self._shadow_fbo = 0
        self._shadow_tex = 0

        # HDR MSAA + Resolve + Bloom FBOs
        self._hdr_size = (0, 0)
        self._hdr_msaa_fbo = 0
        self._hdr_msaa_col = 0
        self._hdr_msaa_dep = 0
        self._hdr_fbo = 0
        self._hdr_tex = 0
        self._bloom_fbo = [0, 0]
        self._bloom_tex = [0, 0]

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
            base_off = head_anchor if float(hair_model.bbox_max[1]) < 0.75 else (0.0, 0.0, 0.0)
            hair_offset = (
                base_off[0],
                base_off[1] + float(self.hair_offset_y),
                base_off[2] + float(self.hair_offset_z),
            )
            items.append((hair_model, hair_offset, False))

        self._pending_models = items
        if self._gl_ready:
            self.makeCurrent()
            self._upload_pending()
            self.doneCurrent()
            self.update()

    def capture_card_qimage(self) -> QImage:
        if self._gl_ready:
            self.makeCurrent()
            self.paintGL()
            GL.glFinish()
            self.doneCurrent()
        self.repaint()
        return self.grabFramebuffer()

    # ------------------------------------------------------------------
    # OpenGL Lifecycle & FBO Setup
    # ------------------------------------------------------------------
    def initializeGL(self) -> None:
        GL.glEnable(GL.GL_DEPTH_TEST)
        GL.glEnable(GL.GL_MULTISAMPLE)
        self._fs_vao = GL.glGenVertexArrays(1)
        self._bg_prog = _compile_program(FULLSCREEN_VERT_SRC, BG_FRAG_SRC)
        self._shadow_prog = _compile_program(SHADOW_VERT_SRC, SHADOW_FRAG_SRC)
        self._prog = _compile_program(VERT_SHADER_SRC, FRAG_SHADER_SRC)
        self._bloom_ext_prog = _compile_program(FULLSCREEN_VERT_SRC, BLOOM_EXTRACT_FRAG_SRC)
        self._blur_prog = _compile_program(FULLSCREEN_VERT_SRC, BLUR_FRAG_SRC)
        self._comp_prog = _compile_program(FULLSCREEN_VERT_SRC, COMPOSITE_FRAG_SRC)
        self._line_prog = _compile_program(LINE_VERT_SRC, LINE_FRAG_SRC)
        self._build_floor_grid()
        self._init_shadow_fbo()
        self._gl_ready = True
        if self._pending_models:
            self._upload_pending()

    def _init_shadow_fbo(self) -> None:
        self._shadow_fbo = GL.glGenFramebuffers(1)
        self._shadow_tex = GL.glGenTextures(1)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self._shadow_tex)
        GL.glTexImage2D(
            GL.GL_TEXTURE_2D,
            0,
            GL.GL_DEPTH_COMPONENT24,
            SHADOW_MAP_RES,
            SHADOW_MAP_RES,
            0,
            GL.GL_DEPTH_COMPONENT,
            GL.GL_FLOAT,
            None,
        )
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_BORDER)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_BORDER)
        GL.glTexParameterfv(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_BORDER_COLOR, (1.0, 1.0, 1.0, 1.0))

        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self._shadow_fbo)
        GL.glFramebufferTexture2D(GL.GL_FRAMEBUFFER, GL.GL_DEPTH_ATTACHMENT, GL.GL_TEXTURE_2D, self._shadow_tex, 0)
        GL.glDrawBuffer(GL.GL_NONE)
        GL.glReadBuffer(GL.GL_NONE)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.defaultFramebufferObject())

    def _ensure_hdr_fbos(self, fbw: int, fbh: int) -> None:
        if self._hdr_size == (fbw, fbh) and self._hdr_fbo:
            return
        # Clean previous FBOs
        if self._hdr_msaa_fbo:
            GL.glDeleteFramebuffers(1, [self._hdr_msaa_fbo])
            GL.glDeleteRenderbuffers(2, [self._hdr_msaa_col, self._hdr_msaa_dep])
        if self._hdr_fbo:
            GL.glDeleteFramebuffers(1, [self._hdr_fbo])
            GL.glDeleteTextures(1, [self._hdr_tex])
        if self._bloom_fbo[0]:
            GL.glDeleteFramebuffers(2, self._bloom_fbo)
            GL.glDeleteTextures(2, self._bloom_tex)

        self._hdr_size = (fbw, fbh)

        # 1. 4x MSAA HDR Render FBO
        self._hdr_msaa_fbo = GL.glGenFramebuffers(1)
        self._hdr_msaa_col = GL.glGenRenderbuffers(1)
        self._hdr_msaa_dep = GL.glGenRenderbuffers(1)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self._hdr_msaa_fbo)
        GL.glBindRenderbuffer(GL.GL_RENDERBUFFER, self._hdr_msaa_col)
        GL.glRenderbufferStorageMultisample(GL.GL_RENDERBUFFER, 4, GL.GL_RGBA16F, fbw, fbh)
        GL.glFramebufferRenderbuffer(GL.GL_FRAMEBUFFER, GL.GL_COLOR_ATTACHMENT0, GL.GL_RENDERBUFFER, self._hdr_msaa_col)
        GL.glBindRenderbuffer(GL.GL_RENDERBUFFER, self._hdr_msaa_dep)
        GL.glRenderbufferStorageMultisample(GL.GL_RENDERBUFFER, 4, GL.GL_DEPTH24_STENCIL8, fbw, fbh)
        GL.glFramebufferRenderbuffer(GL.GL_FRAMEBUFFER, GL.GL_DEPTH_STENCIL_ATTACHMENT, GL.GL_RENDERBUFFER, self._hdr_msaa_dep)

        # 2. Resolved HDR Texture FBO
        self._hdr_fbo = GL.glGenFramebuffers(1)
        self._hdr_tex = GL.glGenTextures(1)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self._hdr_tex)
        GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGBA16F, fbw, fbh, 0, GL.GL_RGBA, GL.GL_FLOAT, None)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self._hdr_fbo)
        GL.glFramebufferTexture2D(GL.GL_FRAMEBUFFER, GL.GL_COLOR_ATTACHMENT0, GL.GL_TEXTURE_2D, self._hdr_tex, 0)

        # 3. Half-Res Ping-Pong Bloom FBOs
        bw, bh = max(1, fbw // 2), max(1, fbh // 2)
        self._bloom_fbo = list(GL.glGenFramebuffers(2))
        self._bloom_tex = list(GL.glGenTextures(2))
        for i in range(2):
            GL.glBindTexture(GL.GL_TEXTURE_2D, self._bloom_tex[i])
            GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGBA16F, bw, bh, 0, GL.GL_RGBA, GL.GL_FLOAT, None)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE)
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self._bloom_fbo[i])
            GL.glFramebufferTexture2D(GL.GL_FRAMEBUFFER, GL.GL_COLOR_ATTACHMENT0, GL.GL_TEXTURE_2D, self._bloom_tex[i], 0)

        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.defaultFramebufferObject())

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

        disc = [[0.0, 0.0015, 0.0]]
        for i in range(steps + 1):
            a = (i / steps) * math.pi * 2.0
            disc.append([math.cos(a) * 0.44, 0.0015, math.sin(a) * 0.44])
        darr = np.array(disc, dtype=np.float32)
        self._shadow_disc_count = len(darr)
        self._shadow_disc_vao = GL.glGenVertexArrays(1)
        svbo = GL.glGenBuffers(1)
        GL.glBindVertexArray(self._shadow_disc_vao)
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
            self._tex_cache.move_to_end(key)
            return self._tex_cache[key]
        with Image.open(png_path) as src_img:
            img = src_img.convert("RGBA")
            if max(img.width, img.height) > 2048:
                img.thumbnail((2048, 2048), Image.Resampling.LANCZOS)
            raw = img.tobytes("raw", "RGBA")
            w, h = img.width, img.height
        tex_id = GL.glGenTextures(1)
        GL.glBindTexture(GL.GL_TEXTURE_2D, tex_id)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR_MIPMAP_LINEAR)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
        wrap = GL.GL_CLAMP_TO_EDGE if clamp else GL.GL_REPEAT
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, wrap)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, wrap)
        GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGBA, w, h, 0, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE, raw)
        GL.glGenerateMipmap(GL.GL_TEXTURE_2D)
        self._tex_cache[key] = tex_id
        return tex_id

    def _active_texture_ids(self) -> set[int]:
        active: set[int] = set()
        for prims, _, _ in self._gpu_groups:
            for gp in prims:
                for tid in (gp.tex_id, gp.lut_id, gp.sdw_id, gp.nml_id, gp.ref_id, gp.cheek_id):
                    if tid:
                        active.add(tid)
        return active

    def _evict_lru_textures(self, max_keep: int | None = None) -> int:
        """Delete oldest OpenGL textures beyond `max_keep` that are not bound to the current scene."""
        limit = self._max_cached_textures if max_keep is None else max_keep
        if len(self._tex_cache) <= limit:
            return 0
        active = self._active_texture_ids()
        to_delete_keys: list[str] = []
        to_delete_ids: list[int] = []
        for k, tid in self._tex_cache.items():
            if len(self._tex_cache) - len(to_delete_keys) <= limit:
                break
            if tid not in active:
                to_delete_keys.append(k)
                to_delete_ids.append(tid)
        for k in to_delete_keys:
            del self._tex_cache[k]
        if to_delete_ids:
            GL.glDeleteTextures(len(to_delete_ids), to_delete_ids)
        return len(to_delete_ids)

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
                        material_name=prim.material_name,
                    )
                )
            GL.glBindVertexArray(0)
            self._gpu_groups.append((gpu_prims, _translation(*offset), deform_chest))
        self._evict_lru_textures()

    def paintGL(self) -> None:
        lp = LIGHTING_PRESETS.get(self.lighting_preset, LIGHTING_PRESETS["stage_warm"])
        dpr = max(1.0, float(self.devicePixelRatioF()))
        fbw = max(1, int(round(self.width() * dpr)))
        fbh = max(1, int(round(self.height() * dpr)))
        self._ensure_hdr_fbos(fbw, fbh)

        # Light-space orthographic VP for 2048x2048 real-time character self-shadowing
        ldir = np.array(lp["dir"], dtype=np.float32)
        ldir = ldir / (np.linalg.norm(ldir) + 1e-8)
        light_target = np.array([0.0, 0.88, 0.0], dtype=np.float32)
        light_eye = light_target + ldir * 2.4
        light_vp = _ortho(-1.05, 1.05, -1.05, 1.05, 0.2, 5.0) @ _look_at(
            light_eye, light_target, np.array([0.0, 1.0, 0.0], dtype=np.float32)
        )

        # ------------------------------------------------------------------
        # PASS 0: 2048x2048 Shadow Map Depth Pass
        # ------------------------------------------------------------------
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self._shadow_fbo)
        GL.glViewport(0, 0, SHADOW_MAP_RES, SHADOW_MAP_RES)
        GL.glEnable(GL.GL_DEPTH_TEST)
        GL.glDepthMask(GL.GL_TRUE)
        GL.glClear(GL.GL_DEPTH_BUFFER_BIT)
        GL.glDisable(GL.GL_CULL_FACE)
        GL.glUseProgram(self._shadow_prog)
        u_lmvp = GL.glGetUniformLocation(self._shadow_prog, "u_light_mvp")
        u_sglam = GL.glGetUniformLocation(self._shadow_prog, "u_glamor")
        u_sbnc = GL.glGetUniformLocation(self._shadow_prog, "u_bounce")
        u_sdef = GL.glGetUniformLocation(self._shadow_prog, "u_deform_chest")
        GL.glUniform1f(u_sglam, float(self.glamor_scale))
        GL.glUniform1f(u_sbnc, float(self._bounce_pos))
        for prims, model_mat, deform_chest in self._gpu_groups:
            GL.glUniformMatrix4fv(u_lmvp, 1, GL.GL_TRUE, light_vp @ model_mat)
            GL.glUniform1i(u_sdef, 1 if deform_chest else 0)
            for gp in prims:
                if gp.is_outline or gp.alpha_mode == "blend":
                    continue
                GL.glBindVertexArray(gp.vao)
                GL.glDrawElements(GL.GL_TRIANGLES, gp.index_count, GL.GL_UNSIGNED_INT, ctypes.c_void_p(0))

        # ------------------------------------------------------------------
        # PASS 1: 4x MSAA Linear HDR Main Scene Pass
        # ------------------------------------------------------------------
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self._hdr_msaa_fbo)
        GL.glViewport(0, 0, fbw, fbh)
        GL.glDepthMask(GL.GL_TRUE)
        GL.glClear(GL.GL_COLOR_BUFFER_BIT | GL.GL_DEPTH_BUFFER_BIT)

        # Stage Gradient Backdrop
        GL.glDisable(GL.GL_DEPTH_TEST)
        GL.glDisable(GL.GL_CULL_FACE)
        GL.glDisable(GL.GL_BLEND)
        GL.glUseProgram(self._bg_prog)
        GL.glUniform3f(GL.glGetUniformLocation(self._bg_prog, "u_bg_top"), *lp["bg_top"])
        GL.glUniform3f(GL.glGetUniformLocation(self._bg_prog, "u_bg_bot"), *lp["bg_bot"])
        GL.glUniform3f(GL.glGetUniformLocation(self._bg_prog, "u_bg_glow"), *lp["bg_glow"])
        GL.glBindVertexArray(self._fs_vao)
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)
        GL.glEnable(GL.GL_DEPTH_TEST)

        fovy = 2.0 * math.atan(18.0 / max(18.0, self.focal_length))
        proj = _perspective(fovy, fbw / max(1.0, float(fbh)), 0.05, 30.0)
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
        GL.glUniformMatrix4fv(GL.glGetUniformLocation(self._line_prog, "u_vp"), 1, GL.GL_TRUE, vp)
        loc_col = GL.glGetUniformLocation(self._line_prog, "u_color")
        loc_shd = GL.glGetUniformLocation(self._line_prog, "u_is_shadow")
        if self.show_grid:
            GL.glUniform1i(loc_shd, 0)
            GL.glEnable(GL.GL_BLEND)
            GL.glBlendFunc(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA)
            GL.glUniform4f(loc_col, 0.42, 0.50, 0.72, 0.24)
            GL.glBindVertexArray(self._grid_vao)
            GL.glDrawArrays(GL.GL_LINES, 0, self._grid_count)
            GL.glUniform4f(loc_col, 1.0, 0.50, 0.72, 0.72)
            GL.glBindVertexArray(self._ring_vao)
            GL.glDrawArrays(GL.GL_LINE_STRIP, 0, self._ring_count)

        GL.glEnable(GL.GL_BLEND)
        GL.glBlendFunc(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA)
        GL.glDepthMask(GL.GL_FALSE)
        GL.glUniform1i(loc_shd, 1)
        GL.glBindVertexArray(self._shadow_disc_vao)
        GL.glDrawArrays(GL.GL_TRIANGLE_FAN, 0, self._shadow_disc_count)
        GL.glDepthMask(GL.GL_TRUE)
        GL.glDisable(GL.GL_BLEND)

        # Character Shader
        GL.glUseProgram(self._prog)
        u_mvp = GL.glGetUniformLocation(self._prog, "u_mvp")
        u_model = GL.glGetUniformLocation(self._prog, "u_model")
        u_lvp = GL.glGetUniformLocation(self._prog, "u_light_vp")
        u_glamor = GL.glGetUniformLocation(self._prog, "u_glamor")
        u_bounce = GL.glGetUniformLocation(self._prog, "u_bounce")
        u_def = GL.glGetUniformLocation(self._prog, "u_deform_chest")
        u_push = GL.glGetUniformLocation(self._prog, "u_outline_push")
        u_base_col = GL.glGetUniformLocation(self._prog, "u_base_color")
        u_part_alpha = GL.glGetUniformLocation(self._prog, "u_part_alpha")
        u_blush = GL.glGetUniformLocation(self._prog, "u_blush_strength")
        u_stk_mode = GL.glGetUniformLocation(self._prog, "u_stocking_mode")
        u_stk_col = GL.glGetUniformLocation(self._prog, "u_stocking_color")
        u_stk_op = GL.glGetUniformLocation(self._prog, "u_stocking_opacity")
        u_stk_h = GL.glGetUniformLocation(self._prog, "u_stocking_height")
        u_cam = GL.glGetUniformLocation(self._prog, "u_cam_pos")
        u_is_out = GL.glGetUniformLocation(self._prog, "u_is_outline")
        u_amode = GL.glGetUniformLocation(self._prog, "u_alpha_mode")
        u_mkind = GL.glGetUniformLocation(self._prog, "u_mat_kind")

        for u_name, unit in [
            ("u_tex", 0),
            ("u_lut_tex", 1),
            ("u_sdw_tex", 2),
            ("u_nml_tex", 3),
            ("u_ref_tex", 4),
            ("u_cheek_tex", 5),
            ("u_shadow_map", 6),
        ]:
            GL.glUniform1i(GL.glGetUniformLocation(self._prog, u_name), unit)

        GL.glActiveTexture(GL.GL_TEXTURE6)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self._shadow_tex)
        GL.glUniform1i(GL.glGetUniformLocation(self._prog, "u_has_shadow_map"), 1)

        u_has_tex = GL.glGetUniformLocation(self._prog, "u_has_tex")
        u_has_lut = GL.glGetUniformLocation(self._prog, "u_has_lut")
        u_has_sdw = GL.glGetUniformLocation(self._prog, "u_has_sdw")
        u_has_nml = GL.glGetUniformLocation(self._prog, "u_has_nml")
        u_has_ref = GL.glGetUniformLocation(self._prog, "u_has_ref")
        u_has_chk = GL.glGetUniformLocation(self._prog, "u_has_cheek")

        GL.glUniformMatrix4fv(u_lvp, 1, GL.GL_TRUE, light_vp)
        GL.glUniform1f(u_glamor, float(self.glamor_scale))
        GL.glUniform1f(u_bounce, float(self._bounce_pos))
        GL.glUniform3f(u_cam, float(eye[0]), float(eye[1]), float(eye[2]))
        GL.glUniform3f(GL.glGetUniformLocation(self._prog, "u_light_dir"), *lp["dir"])
        GL.glUniform3f(GL.glGetUniformLocation(self._prog, "u_light_tint"), *lp["tint"])
        GL.glUniform3f(GL.glGetUniformLocation(self._prog, "u_rim_tint"), *lp["rim"])
        GL.glUniform1f(u_blush, float(self.blush_strength))
        GL.glUniform1i(u_stk_mode, int(self.stocking_mode))
        GL.glUniform3f(u_stk_col, *[float(c) for c in self.stocking_color])
        GL.glUniform1f(u_stk_op, float(self.stocking_opacity))
        GL.glUniform1f(u_stk_h, float(self.stocking_height))

        def _prim_override(gp: _GpuPrimitive) -> tuple[bool, tuple[float, float, float], float]:
            mlow = gp.material_name.lower()
            ov = self.material_overrides.get(gp.material_name) or self.material_overrides.get(mlow)
            hidden = bool(ov.get("hidden", False)) if isinstance(ov, dict) else False
            tint = tuple(ov.get("tint", (1.0, 1.0, 1.0))) if isinstance(ov, dict) else (1.0, 1.0, 1.0)
            alpha = float(ov.get("alpha", 1.0)) if isinstance(ov, dict) else 1.0
            if gp.mat_kind == 2:
                if "tears" in mlow and not self.show_tears:
                    hidden = True
                elif "iris" in mlow:
                    tint = (tint[0] * self.iris_tint[0], tint[1] * self.iris_tint[1], tint[2] * self.iris_tint[2])
                elif "eyebrow" in mlow:
                    tint = (tint[0] * self.eyebrow_tint[0], tint[1] * self.eyebrow_tint[1], tint[2] * self.eyebrow_tint[2])
                elif "eyeshadow" in mlow or "eyelash" in mlow:
                    tint = (tint[0] * self.eyelash_tint[0], tint[1] * self.eyelash_tint[1], tint[2] * self.eyelash_tint[2])
                elif "face_base" in mlow:
                    tint = (tint[0] * self.skin_tint[0], tint[1] * self.skin_tint[1], tint[2] * self.skin_tint[2])
            elif gp.mat_kind == 3:
                tint = (tint[0] * self.hair_tint[0], tint[1] * self.hair_tint[1], tint[2] * self.hair_tint[2])
            elif gp.mat_kind == 1:
                tint = (tint[0] * self.skin_tint[0], tint[1] * self.skin_tint[1], tint[2] * self.skin_tint[2])
            return hidden, tint, alpha

        def _bind_tex(unit: int, tex_id: int, flag_loc: int) -> None:
            if tex_id:
                GL.glActiveTexture(GL.GL_TEXTURE0 + unit)
                GL.glBindTexture(GL.GL_TEXTURE_2D, tex_id)
                GL.glUniform1i(flag_loc, 1)
            else:
                GL.glUniform1i(flag_loc, 0)

        def _draw_prim(gp: _GpuPrimitive, tint: tuple[float, float, float], alpha: float) -> None:
            GL.glUniform1i(u_mkind, gp.mat_kind)
            GL.glUniform1f(u_part_alpha, float(alpha))
            _bind_tex(0, gp.tex_id, u_has_tex)
            _bind_tex(1, gp.lut_id, u_has_lut)
            _bind_tex(2, gp.sdw_id, u_has_sdw)
            _bind_tex(3, gp.nml_id, u_has_nml)
            _bind_tex(4, gp.ref_id, u_has_ref)
            _bind_tex(5, gp.cheek_id, u_has_chk)
            if gp.tex_id:
                GL.glUniform3f(u_base_col, float(tint[0]), float(tint[1]), float(tint[2]))
            else:
                if gp.mat_kind in (1, 2):
                    GL.glUniform3f(u_base_col, 0.99 * tint[0], 0.89 * tint[1], 0.83 * tint[2])
                else:
                    GL.glUniform3f(u_base_col, 0.78 * tint[0], 0.82 * tint[1], 0.92 * tint[2])
            GL.glBindVertexArray(gp.vao)
            GL.glDrawElements(GL.GL_TRIANGLES, gp.index_count, GL.GL_UNSIGNED_INT, ctypes.c_void_p(0))

        # Opaque & Mask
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
                hidden, tint, alpha = _prim_override(gp)
                if hidden or gp.is_outline or gp.alpha_mode == "blend" or alpha < 0.985:
                    continue
                GL.glUniform1i(u_amode, 1 if gp.alpha_mode == "mask" else 0)
                _draw_prim(gp, tint, 1.0)

        # Surface-Tinted Delicate Cel Outlines
        if self.show_outline:
            GL.glEnable(GL.GL_CULL_FACE)
            GL.glCullFace(GL.GL_FRONT)
            GL.glUniform1i(u_is_out, 1)
            GL.glUniform1f(u_part_alpha, 1.0)
            for prims, model_mat, deform_chest in self._gpu_groups:
                GL.glUniformMatrix4fv(u_mvp, 1, GL.GL_TRUE, vp @ model_mat)
                GL.glUniformMatrix4fv(u_model, 1, GL.GL_TRUE, model_mat)
                GL.glUniform1i(u_def, 1 if deform_chest else 0)
                for gp in prims:
                    if not gp.is_outline:
                        continue
                    hidden, _, alpha = _prim_override(gp)
                    if hidden or alpha < 0.35:
                        continue
                    GL.glUniform1i(u_mkind, gp.mat_kind)
                    _bind_tex(0, gp.tex_id, u_has_tex)
                    GL.glUniform1f(u_push, 0.0009 if gp.mat_kind == 2 else 0.0016)
                    GL.glBindVertexArray(gp.vao)
                    GL.glDrawElements(GL.GL_TRIANGLES, gp.index_count, GL.GL_UNSIGNED_INT, ctypes.c_void_p(0))
            GL.glDisable(GL.GL_CULL_FACE)

        # Translucent Eyes / Brows / Semi-Translucent Cloth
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
                hidden, tint, alpha = _prim_override(gp)
                if hidden or gp.is_outline:
                    continue
                if gp.alpha_mode != "blend" and alpha >= 0.985:
                    continue
                _draw_prim(gp, tint, alpha)

        GL.glDepthMask(GL.GL_TRUE)
        GL.glDepthFunc(GL.GL_LESS)
        GL.glDisable(GL.GL_BLEND)

        # ------------------------------------------------------------------
        # PASS 2: Resolve MSAA -> HDR Texture + 2-Pass Separable Bloom Blur
        # ------------------------------------------------------------------
        GL.glBindFramebuffer(GL.GL_READ_FRAMEBUFFER, self._hdr_msaa_fbo)
        GL.glBindFramebuffer(GL.GL_DRAW_FRAMEBUFFER, self._hdr_fbo)
        GL.glBlitFramebuffer(0, 0, fbw, fbh, 0, 0, fbw, fbh, GL.GL_COLOR_BUFFER_BIT, GL.GL_NEAREST)

        bw, bh = max(1, fbw // 2), max(1, fbh // 2)
        GL.glDisable(GL.GL_DEPTH_TEST)
        GL.glBindVertexArray(self._fs_vao)

        # Bright-pass extract -> bloom[0]
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self._bloom_fbo[0])
        GL.glViewport(0, 0, bw, bh)
        GL.glUseProgram(self._bloom_ext_prog)
        GL.glActiveTexture(GL.GL_TEXTURE0)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self._hdr_tex)
        GL.glUniform1i(GL.glGetUniformLocation(self._bloom_ext_prog, "u_hdr_tex"), 0)
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)

        # 2x Ping-Pong Separable Gaussian Blur
        GL.glUseProgram(self._blur_prog)
        u_bdir = GL.glGetUniformLocation(self._blur_prog, "u_dir")
        GL.glUniform1i(GL.glGetUniformLocation(self._blur_prog, "u_img"), 0)
        for _ in range(2):
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self._bloom_fbo[1])
            GL.glBindTexture(GL.GL_TEXTURE_2D, self._bloom_tex[0])
            GL.glUniform2f(u_bdir, 1.0, 0.0)
            GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)

            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self._bloom_fbo[0])
            GL.glBindTexture(GL.GL_TEXTURE_2D, self._bloom_tex[1])
            GL.glUniform2f(u_bdir, 0.0, 1.0)
            GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)

        # ------------------------------------------------------------------
        # PASS 3: Final Tone-Mapped sRGB Composite -> Qt Default Framebuffer
        # ------------------------------------------------------------------
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.defaultFramebufferObject())
        GL.glViewport(0, 0, fbw, fbh)
        GL.glUseProgram(self._comp_prog)
        GL.glActiveTexture(GL.GL_TEXTURE0)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self._hdr_tex)
        GL.glUniform1i(GL.glGetUniformLocation(self._comp_prog, "u_hdr_tex"), 0)
        GL.glActiveTexture(GL.GL_TEXTURE1)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self._bloom_tex[0])
        GL.glUniform1i(GL.glGetUniformLocation(self._comp_prog, "u_bloom_tex"), 1)
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)

        GL.glEnable(GL.GL_DEPTH_TEST)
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
