#include "u_globals.glsl"

#include "i_coords.glsl"

// Darken the opaque colour by GTAO and short-range directional screen-space
// contact shadows so feet, props, rocks, and walls stay tightly grounded.

const float GTAO_STRENGTH = 0.85;
const int CS_STEPS = 12;

uniform sampler2D sMainTex;
uniform sampler2D sSSAO;
uniform sampler2D sGBufDepth;

noperspective in vec2 fragUV1;

out vec4 fragColor;

vec3 viewNormal(vec2 uv, vec3 center, vec2 texelSize) {
    vec3 l = reconstructViewPos(uv - vec2(texelSize.x, 0.0), sGBufDepth);
    vec3 r = reconstructViewPos(uv + vec2(texelSize.x, 0.0), sGBufDepth);
    vec3 b = reconstructViewPos(uv - vec2(0.0, texelSize.y), sGBufDepth);
    vec3 u = reconstructViewPos(uv + vec2(0.0, texelSize.y), sGBufDepth);
    vec3 dx = abs(r.z - center.z) < abs(center.z - l.z) ? r - center : center - l;
    vec3 dy = abs(u.z - center.z) < abs(center.z - b.z) ? u - center : center - b;
    vec3 n = cross(dx, dy);
    n = dot(n, n) > 1e-12 ? normalize(n) : vec3(0.0, 0.0, 1.0);
    if (dot(n, normalize(-center)) < 0.0) {
        n = -n;
    }
    return n;
}

float contactShadow(vec2 uv, ivec2 pixel, vec3 colorRgb, float colorAlpha, out vec3 shadeTint) {
    shadeTint = vec3(0.42);
    if (uForceSight.x > 0.5 || (uAtmosParams.x <= 0.5 && uAtmosParams.w <= 0.5)) {
        return 0.0;
    }
    if (uParticleParams.y > 0.5 && colorAlpha > 0.90) {
        return 0.0;
    }
    float depth = texelFetch(sGBufDepth, pixel, 0).r;
    if (depth >= 0.9999) {
        return 0.0;
    }
    vec3 pos = reconstructViewPos(uv, sGBufDepth);
    float dist = -pos.z;
    if (dist <= 0.05 || dist >= 34.0) {
        return 0.0;
    }

    vec2 texelSize = 1.0 / vec2(textureSize(sGBufDepth, 0));
    vec3 N = viewNormal(uv, pos, texelSize);

    vec3 lightDirView;
    float strength;
    if (uAtmosParams.x > 0.5) {
        vec3 lightDirWorld = normalize(vec3(uAtmosSunDir.xy, max(uAtmosSunDir.z, 0.34)));
        lightDirView = normalize(mat3(uView) * lightDirWorld);
        strength = 0.65;
        shadeTint = mix(vec3(0.42), clamp(uAtmosShadowTint.rgb * 1.10, vec3(0.30), vec3(0.62)), 0.55);
    } else {
        vec3 lightDirWorld;
        if (uShadowStrength > 0.05) {
            vec3 worldPos = (uViewInv * vec4(pos, 1.0)).xyz;
            vec3 toL = uShadowLightPosition.xyz - worldPos;
            lightDirWorld = dot(toL, toL) > 1e-4 ? normalize(toL) : vec3(0.20, 0.15, 0.96);
            strength = 0.42;
            shadeTint = vec3(0.38);
        } else {
            lightDirWorld = normalize(vec3(0.20, 0.15, 0.96));
            strength = 0.25;
            shadeTint = vec3(0.45);
        }
        lightDirView = normalize(mat3(uView) * lightDirWorld);
    }

    float facing = smoothstep(-0.05, 0.25, dot(N, lightDirView));
    if (facing <= 0.001) {
        return 0.0;
    }

    float luma = dot(colorRgb, vec3(0.2126, 0.7152, 0.0722));
    float brightGuard = 1.0 - smoothstep(1.1, 2.0, luma);
    float distFade = 1.0 - smoothstep(18.0, 34.0, dist);
    if (brightGuard <= 0.001 || distFade <= 0.001) {
        return 0.0;
    }

    float bayer = float((pixel.x & 1) + 2 * (pixel.y & 1)) * 0.2 + 0.2;
    float rayLen = mix(0.30, 0.55, clamp(dist / 20.0, 0.0, 1.0));
    vec3 startPos = pos + N * (0.012 + 0.002 * dist);
    float minBias = 0.015 + 0.003 * dist;
    float thickness = 0.14 + 0.025 * dist;

    float occ = 0.0;
    for (int i = 0; i < CS_STEPS; ++i) {
        float t = (float(i) + bayer) / float(CS_STEPS);
        vec3 samplePos = startPos + lightDirView * (t * rayLen);
        vec4 clip = uProjection * vec4(samplePos, 1.0);
        if (clip.w <= 1e-4) {
            break;
        }
        vec2 suv = clip.xy / clip.w * 0.5 + 0.5;
        if (suv.x < 0.001 || suv.x > 0.999 || suv.y < 0.001 || suv.y > 0.999) {
            break;
        }
        float sampleDepth = texture(sGBufDepth, suv).r;
        if (sampleDepth >= 0.9999) {
            continue;
        }
        vec3 hitPos = reconstructViewPos(suv, sGBufDepth);
        float diff = hitPos.z - samplePos.z;
        if (diff > minBias && diff < thickness) {
            float stepFade = 1.0 - smoothstep(0.55, 1.0, t);
            float thickFade = 1.0 - smoothstep(thickness * 0.55, thickness, diff);
            occ = max(occ, stepFade * thickFade);
        }
    }

    return occ * strength * facing * distFade * brightGuard;
}

void main() {
    ivec2 pixel = ivec2(gl_FragCoord.xy);
    vec4 color = texture(sMainTex, fragUV1);
    float ao = texelFetch(sSSAO, pixel, 0).r;
    float shapedAO = pow(clamp(ao, 0.0, 1.0), 1.26);
    vec3 bounceAlbedo = clamp(color.rgb, vec3(0.0), vec3(1.0));
    vec3 multiBounceAO = vec3(shapedAO) + (1.0 - shapedAO) * shapedAO * bounceAlbedo * 0.42;
    vec3 rgb = color.rgb * mix(vec3(1.0), multiBounceAO, GTAO_STRENGTH);
    vec3 shadeTint = vec3(0.42);
    float cs = contactShadow(fragUV1, pixel, color.rgb, color.a, shadeTint);
    float detailCrevice = (uForceSight.x <= 0.5 && (uAtmosParams.x > 0.5 || uAtmosParams.w > 0.5)) ? clamp((1.0 - shapedAO) * 0.22, 0.0, 0.20) : 0.0;
    rgb *= mix(vec3(1.0), shadeTint, clamp(cs + detailCrevice * 0.45, 0.0, 0.85));
    fragColor = vec4(rgb, color.a);
}
