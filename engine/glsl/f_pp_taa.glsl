#include "u_screeneffect.glsl"

// Temporal AA resolve. The scene is drawn with a sub-pixel projection jitter
// (Halton 2,3); this blends the frame with the previous result, reprojected
// by camera motion from the opaque depth (nearest depth of the 3x3, so edges
// reproject with their foreground), and clips the history to the current
// neighbourhood's colour box in YCoCg (variance clipping) so moving objects
// without motion vectors do not ghost.
// uTAAParams: x = history weight, y = 1 when the history is valid.

const float CLIP_GAMMA = 1.0;

uniform sampler2D sMainTex;   // current frame
uniform sampler2D sHilights;  // history
uniform sampler2D sGBufDepth; // opaque depth

noperspective in vec2 fragUV1;

out vec4 fragColor;

vec3 toYCoCg(vec3 c) {
    return vec3(
        0.25 * c.r + 0.5 * c.g + 0.25 * c.b,
        0.5 * c.r - 0.5 * c.b,
        -0.25 * c.r + 0.5 * c.g - 0.25 * c.b);
}

vec3 fromYCoCg(vec3 c) {
    return vec3(c.x + c.y - c.z, c.x + c.z, c.x - c.y - c.z);
}

vec3 clipToBox(vec3 history, vec3 lo, vec3 hi) {
    vec3 center = 0.5 * (hi + lo);
    vec3 extent = 0.5 * (hi - lo) + 1e-4;
    vec3 v = history - center;
    vec3 units = abs(v / extent);
    float m = max(units.x, max(units.y, units.z));
    return m > 1.0 ? center + v / m : history;
}

vec3 sampleHistoryCatmullRom(sampler2D tex, vec2 uv, vec2 texSize) {
    vec2 samplePos = uv * texSize;
    vec2 texPos1 = floor(samplePos - 0.5) + 0.5;
    vec2 f = samplePos - texPos1;
    vec2 f2 = f * f;
    vec2 f3 = f2 * f;

    vec2 w0 = f2 - 0.5 * (f3 + f);
    vec2 w1 = 1.5 * f3 - 2.5 * f2 + 1.0;
    vec2 w3 = 0.5 * (f3 - f2);
    vec2 w2 = 1.0 - w0 - w1 - w3;

    vec2 w12 = w1 + w2;
    vec2 offset12 = w2 / max(w12, vec2(1e-4));

    vec2 invSize = 1.0 / texSize;
    vec2 tc0 = clamp((texPos1 - 1.0) * invSize, vec2(0.0), vec2(1.0));
    vec2 tc3 = clamp((texPos1 + 2.0) * invSize, vec2(0.0), vec2(1.0));
    vec2 tc12 = clamp((texPos1 + offset12) * invSize, vec2(0.0), vec2(1.0));

    vec3 result = vec3(0.0);
    result += texture(tex, vec2(tc12.x, tc0.y)).rgb * (w12.x * w0.y);
    result += texture(tex, vec2(tc0.x, tc12.y)).rgb * (w0.x * w12.y);
    result += texture(tex, vec2(tc12.x, tc12.y)).rgb * (w12.x * w12.y);
    result += texture(tex, vec2(tc3.x, tc12.y)).rgb * (w3.x * w12.y);
    result += texture(tex, vec2(tc12.x, tc3.y)).rgb * (w12.x * w3.y);
    return max(result, vec3(0.0));
}

void main() {
    ivec2 p = ivec2(gl_FragCoord.xy);
    ivec2 size = textureSize(sMainTex, 0);
    vec4 current = texelFetch(sMainTex, p, 0);
    current.rgb = vec3(
        (isnan(current.r) || isinf(current.r)) ? 0.0 : clamp(current.r, 0.0, 60000.0),
        (isnan(current.g) || isinf(current.g)) ? 0.0 : clamp(current.g, 0.0, 60000.0),
        (isnan(current.b) || isinf(current.b)) ? 0.0 : clamp(current.b, 0.0, 60000.0));

    vec3 m1 = vec3(0.0);
    vec3 m2 = vec3(0.0);
    float closest = 1.0;
    for (int y = -1; y <= 1; ++y) {
        for (int x = -1; x <= 1; ++x) {
            ivec2 q = clamp(p + ivec2(x, y), ivec2(0), size - 1);
            vec3 rawC = texelFetch(sMainTex, q, 0).rgb;
            rawC = vec3(
                (isnan(rawC.r) || isinf(rawC.r)) ? 0.0 : clamp(rawC.r, 0.0, 60000.0),
                (isnan(rawC.g) || isinf(rawC.g)) ? 0.0 : clamp(rawC.g, 0.0, 60000.0),
                (isnan(rawC.b) || isinf(rawC.b)) ? 0.0 : clamp(rawC.b, 0.0, 60000.0));
            vec3 c = toYCoCg(rawC);
            m1 += c;
            m2 += c * c;
            closest = min(closest, texelFetch(sGBufDepth, q, 0).r);
        }
    }
    if (uTAAParams.y < 0.5) {
        fragColor = current;
        return;
    }
    vec4 ndc = vec4(2.0 * vec3(fragUV1, closest) - 1.0, 1.0);
    vec4 prev = uReprojection * ndc;
    vec2 prevUV = 0.5 * prev.xy / prev.w + 0.5;
    if (any(lessThan(prevUV, vec2(0.0))) || any(greaterThan(prevUV, vec2(1.0)))) {
        fragColor = current;
        return;
    }
    vec3 mean = m1 / 9.0;
    vec3 sigma = sqrt(max(m2 / 9.0 - mean * mean, vec3(0.0)));
    vec3 lo = mean - CLIP_GAMMA * sigma;
    vec3 hi = mean + CLIP_GAMMA * sigma;
    vec3 rawHist = sampleHistoryCatmullRom(sHilights, prevUV, vec2(size));
    rawHist = vec3(
        (isnan(rawHist.r) || isinf(rawHist.r)) ? current.r : clamp(rawHist.r, 0.0, 60000.0),
        (isnan(rawHist.g) || isinf(rawHist.g)) ? current.g : clamp(rawHist.g, 0.0, 60000.0),
        (isnan(rawHist.b) || isinf(rawHist.b)) ? current.b : clamp(rawHist.b, 0.0, 60000.0));
    vec3 history = toYCoCg(rawHist);
    history = clipToBox(history, lo, hi);
    vec3 currYCoCg = toYCoCg(current.rgb);
    float wCurr = 1.0 / (1.0 + max(currYCoCg.x, 0.0));
    float wHist = 1.0 / (1.0 + max(history.x, 0.0));
    float blendCurr = (1.0 - uTAAParams.x) * wCurr;
    float blendHist = uTAAParams.x * wHist;
    vec3 resolved = (currYCoCg * blendCurr + history * blendHist) / max(blendCurr + blendHist, 1e-4);
    fragColor = vec4(max(fromYCoCg(resolved), vec3(0.0)), current.a);
}
