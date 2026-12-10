#version 440
// MagentaStudio background: layered audio waveform ribbons drifting across a
// deep purple stage, with a row of VU bars along the bottom that pulse while
// a generation runs (energy). Light theme = lavender paper, darker ink ribbons.
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;

layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    float time;        // accumulated animation time (already speed-scaled in QML)
    vec2 resolution;
    float energy;      // 0 = idle, 1 = excited (generating)
    float quality;     // 1 = full, 0 = low power (skip expensive layers)
    float night;       // 0 = light theme, 1 = dark theme (animated in QML)
};

float hash(vec2 p) {
    p = fract(p * vec2(123.34, 456.21));
    p += dot(p, p + 45.32);
    return fract(p.x * p.y);
}

float noise(float x) {
    float i = floor(x), f = fract(x);
    f = f * f * (3.0 - 2.0 * f);
    return mix(hash(vec2(i, 1.7)), hash(vec2(i + 1.0, 1.7)), f);
}

// A band-limited "audio" signal: a few partials with a slowly wandering envelope.
float signal(float x, float seed, float t) {
    float env = 0.35 + 0.65 * noise(x * 1.3 + seed * 7.0 + t * 0.25);
    float s = sin(x * (6.0 + seed * 3.0) + t * (0.9 + seed * 0.3)) * 0.55
            + sin(x * (13.0 + seed * 5.0) - t * 1.4 + seed * 4.0) * 0.28
            + sin(x * (27.0 + seed * 9.0) + t * 2.3 + seed) * 0.17;
    return s * env;
}

void main() {
    vec2 uv = qt_TexCoord0;
    float asp = resolution.x / resolution.y;
    vec2 p = vec2(uv.x * asp, uv.y);

    // stage
    vec3 top = mix(vec3(0.95, 0.91, 0.98), vec3(0.09, 0.04, 0.14), night);
    vec3 bot = mix(vec3(0.89, 0.84, 0.96), vec3(0.04, 0.02, 0.07), night);
    vec3 col = mix(top, bot, uv.y);

    vec3 magenta = mix(vec3(0.76, 0.18, 0.53), vec3(0.89, 0.25, 0.64), night);
    vec3 violet  = mix(vec3(0.44, 0.27, 0.90), vec3(0.55, 0.38, 1.00), night);

    // soft glow pools behind the ribbons
    float pool = exp(-pow(length(p - vec2(asp * (0.3 + 0.1 * sin(time * 0.07)), 0.45)) * 1.6, 2.0));
    float pool2 = exp(-pow(length(p - vec2(asp * (0.78 + 0.08 * cos(time * 0.05)), 0.62)) * 1.8, 2.0));
    col = mix(col, magenta, pool * (0.10 + 0.08 * night));
    col = mix(col, violet, pool2 * (0.10 + 0.08 * night));

    // waveform ribbons
    int ribbons = quality > 0.5 ? 5 : 2;
    float amp = 0.055 + 0.05 * energy;
    for (int i = 0; i < 5; i++) {
        if (i >= ribbons) break;
        float fi = float(i);
        float y0 = 0.30 + fi * 0.095;
        float speed = 0.35 + fi * 0.12;
        float w = signal(p.x * 0.9 + fi * 1.7, fi * 0.37, time * speed);
        float d = abs(uv.y - (y0 + w * amp * (1.0 + 0.4 * sin(time * 0.2 + fi))));
        float px = 1.0 / resolution.y;
        float core = smoothstep(2.2 * px, 0.0, d);
        float glow = exp(-d * (90.0 - 30.0 * energy)) * (0.35 + 0.35 * energy);
        vec3 rc = mix(magenta, violet, fract(fi * 0.41 + 0.15));
        float a = (0.55 - fi * 0.06) * (0.6 + 0.4 * night);
        col = mix(col, rc, clamp(core * a + glow * a * 0.6, 0.0, 1.0));
    }

    // VU bars along the bottom
    if (quality > 0.5) {
        float n = 48.0;
        float bx = floor(uv.x * n);
        float fx = fract(uv.x * n);
        float lvl = 0.25 + 0.75 * noise(bx * 0.73 + time * (1.2 + 2.5 * energy));
        lvl *= 0.03 + 0.045 * energy + 0.015 * sin(time * 0.6 + bx);
        float h = 1.0 - uv.y;
        float bar = step(0.18, fx) * step(fx, 0.82) * step(h, lvl);
        float seg = step(0.25, fract(h * resolution.y / 6.0));   // LED segments
        vec3 bc = mix(violet, magenta, clamp(h / 0.14, 0.0, 1.0));
        col = mix(col, bc, bar * seg * (0.35 + 0.35 * night));
    }

    // vignette + grain
    vec2 q = uv - 0.5;
    col *= 1.0 - (0.18 + 0.20 * night) * dot(q * 1.2, q * 1.2);
    col += (hash(uv * resolution + fract(time)) - 0.5) * 0.018;
    fragColor = vec4(clamp(col, 0.0, 1.0), 1.0) * qt_Opacity;
}
