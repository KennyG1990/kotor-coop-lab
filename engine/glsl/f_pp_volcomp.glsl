#include "u_globals.glsl"
#include "i_math.glsl"
#include "i_shadowmap.glsl"

// Volumetric light composite & native-resolution GPU weather precipitation:
// upsamples half-res light/haze scatter depth-aware over 3x3/5x5 and renders
// 3 wind-tilted analytical world-space shells (rain, sand/dust, snow) occluded
// by both scene depth (walls/characters) and the directional overhead shadow map (roofs).

uniform sampler2D sMainTex;
uniform sampler2D sHilights;
uniform sampler2D sGBufDepth;
uniform sampler2DArray sShadowMap;

noperspective in vec2 fragUV1;

out vec4 fragColor;

float linearDepth(float depth) {
    float z = depth * 2.0 - 1.0;
    return (2.0 * uClipNear * uClipFar) / (uClipFar + uClipNear - z * (uClipFar - uClipNear));
}

float precipHash(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * 0.1031);
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.x + p3.y) * p3.z);
}

float precipNoise(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    return mix(
        mix(precipHash(i), precipHash(i + vec2(1.0, 0.0)), f.x),
        mix(precipHash(i + vec2(0.0, 1.0)), precipHash(i + vec2(1.0, 1.0)), f.x),
        f.y);
}

float precipShadowVis(vec3 worldPos, vec3 viewPos) {
    if (uVolumeShadow.x <= 0.5 || uVolumeShadow.x >= 1.5 || uShadowStrength <= 0.0) {
        return 1.0;
    }
    int cascade = NUM_SHADOW_CASCADES - 1;
    for (int i = 0; i < NUM_SHADOW_CASCADES; ++i) {
        if (abs(viewPos.z) < uShadowCascadeFarPlanes[i]) {
            cascade = i;
            break;
        }
    }
    vec4 ls = uShadowLightSpace[cascade] * vec4(worldPos, 1.0);
    vec3 p = 0.5 * (ls.xyz / ls.w) + 0.5;
    if (p.x < 0.0 || p.x > 1.0 || p.y < 0.0 || p.y > 1.0 || p.z > 1.0) {
        return 1.0;
    }
    return (p.z - 0.002 > texture(sShadowMap, vec3(p.xy, cascade)).r) ? 0.05 : 1.0;
}

void main() {
    vec4 color = texture(sMainTex, fragUV1);
    ivec2 fullSize = textureSize(sGBufDepth, 0);
    ivec2 halfSize = textureSize(sHilights, 0);
    float rawDepth = texelFetch(sGBufDepth, min(ivec2(gl_FragCoord.xy), fullSize - 1), 0).r;
    float centerDepth = linearDepth(rawDepth);
    ivec2 halfCoord = ivec2(gl_FragCoord.xy) / 2;
    vec4 sum = vec4(0.0);
    float weightSum = 0.0;
    for (int y = -2; y <= 2; ++y) {
        for (int x = -2; x <= 2; ++x) {
            ivec2 h = clamp(halfCoord + ivec2(x, y), ivec2(0), halfSize - 1);
            float d = linearDepth(texelFetch(sGBufDepth, min(h * 2, fullSize - 1), 0).r);
            float spatial = exp(-float(x * x + y * y) / 4.5);
            float depthStop = 1.0 / (1e-3 + 6.0 * abs(d - centerDepth) / max(centerDepth, 0.2));
            float w = spatial * depthStop;
            sum += w * texelFetch(sHilights, h, 0);
            weightSum += w;
        }
    }
    vec4 volume = sum / max(weightSum, 1e-4);
    vec3 outCol = color.rgb * volume.a + volume.rgb;

    float precipIntensity = clamp(uWeatherParams.x, 0.0, 1.0);
    float precipType = uWeatherConfig.x;
    if (uAtmosParams.x > 0.5 && precipIntensity > 0.01 && precipType > 0.5 && uForceSight.x <= 0.5) {
        vec4 clip = vec4(fragUV1 * 2.0 - 1.0, rawDepth * 2.0 - 1.0, 1.0);
        vec4 viewEnd = uProjectionInv * clip;
        viewEnd /= viewEnd.w;
        float surfaceDist = length(viewEnd.xyz);
        vec3 viewDir = viewEnd.xyz / max(surfaceDist, 1e-4);
        vec3 worldDir = normalize((uViewInv * vec4(viewDir, 0.0)).xyz);

        float time = uAtmosSunDir.w;
        float windScale = max(uWeatherParams.z, 1.0);
        float lightningFlash = clamp(uWeatherParams.w, 0.0, 1.0);
        vec2 windDir = (dot(uWeatherConfig.zw, uWeatherConfig.zw) > 0.01) ? normalize(uWeatherConfig.zw) : normalize(vec2(0.76, -0.65));
        float isSky = (rawDepth >= 0.9995 || surfaceDist > 160.0) ? 1.0 : 0.0;
        float horizLen = length(worldDir.xy);
        float invH = 1.0 / max(horizLen, 0.30);
        float theta01 = fract(atan(worldDir.y, worldDir.x) / (2.0 * PI) + 0.5);
        vec2 horizDir = (horizLen > 0.01) ? (worldDir.xy / horizLen) : vec2(1.0, 0.0);
        float windCross = dot(windDir, vec2(-horizDir.y, horizDir.x));
        float horizonFade = smoothstep(0.06, 0.28, horizLen);

        vec3 skyTint = mix(uAtmosHorizonColor.rgb * 0.55, vec3(0.72, 0.80, 0.90), 0.62);
        vec3 flashTint = vec3(0.55, 0.72, 1.15) * (lightningFlash * 0.42);
        vec3 rainTint = skyTint + flashTint;
        vec3 sandTint = mix(uAtmosHorizonColor.rgb, vec3(0.88, 0.66, 0.38), 0.55);
        vec3 snowTint = mix(vec3(0.86, 0.90, 0.96), uAtmosSunColor.rgb * 0.45 + vec3(0.55), 0.35) + flashTint * 0.3;

        const float cylRadii[4] = float[4](2.8, 5.6, 10.5, 18.0);
        vec3 atmosSunDir = normalize(uAtmosSunDir.xyz);
        float overcast = clamp(uWeatherConfig.y, 0.0, 1.0);
        float sunForwardScatter = pow(max(dot(worldDir, atmosSunDir), 0.0), 4.0) * (1.0 - overcast * 0.70);
        for (int layer = 0; layer < 4; ++layer) {
            float r = cylRadii[layer];
            float tCyl = r * invH;
            if (isSky < 0.5 && surfaceDist < tCyl) {
                continue;
            }
            vec3 cylPos = uCameraPosition.xyz + worldDir * tCyl;
            float vis = precipShadowVis(cylPos, viewDir * tCyl);
            if (vis <= 0.06) {
                continue;
            }
            float layerFade = mix(0.76, 0.32, float(layer) / 3.0) * vis * precipIntensity * horizonFade;

            if (precipType < 1.5) {
                float cols = floor(2.0 * PI * r * mix(10.5, 6.2, float(layer) / 3.0) + 0.5);
                float colPhase = theta01 * cols + windCross * cylPos.z * (0.28 * windScale) + float(layer) * 7.3;
                float colId = mod(floor(colPhase), cols);
                float colFrac = fract(colPhase);
                float colSeed = precipHash(vec2(colId, float(layer) * 31.3 + 7.1));
                float activeCol = step(1.0 - mix(0.24, 0.52, precipIntensity), colSeed);
                float fallRate = (21.0 + 4.5 * float(layer)) * (0.85 + 0.30 * colSeed);
                float vCoord = cylPos.z * (0.34 - 0.035 * float(layer)) + time * fallRate + colSeed * 47.0;
                float cellZ = floor(vCoord);
                float cellFrac = fract(vCoord);
                float dropSeed = precipHash(vec2(colId + cellZ * 17.0, float(layer) * 53.1));
                float dropJitter = (precipHash(vec2(colId * 13.0 + cellZ, float(layer) * 19.7)) - 0.5) * 0.52;
                float uOff = abs(colFrac - 0.5 - dropJitter);
                float streak = smoothstep(0.085, 0.010, uOff) *
                               smoothstep(0.02, 0.22, cellFrac) *
                               smoothstep(0.78, 0.26, cellFrac) *
                               step(0.40, dropSeed);
                float sunScatter = 1.0 + sunForwardScatter * 0.45;
                outCol += rainTint * (streak * activeCol * layerFade * 0.14 * sunScatter);
                if (layer >= 2) {
                    float sheetNoise = precipNoise(cylPos.xy * 0.26 - windDir * (time * 3.8 * windScale) + vec2(cylPos.z * 0.18, float(layer) * 4.1));
                    float sheet = smoothstep(0.32, 0.86, sheetNoise);
                    outCol = mix(outCol, rainTint * 0.78, clamp(sheet * layerFade * 0.08, 0.0, 0.14));
                }
                if (isSky < 0.5 && (surfaceDist - tCyl) < 1.8 && worldDir.z < -0.05) {
                    float splashProx = 1.0 - smoothstep(0.15, 1.8, surfaceDist - tCyl);
                    float splashSpray = precipNoise(cylPos.xy * 1.45 + vec2(time * 2.4, -time * 1.9));
                    outCol += rainTint * (splashProx * splashSpray * layerFade * 0.055);
                }
            } else if (precipType < 2.5) {
                vec3 sandSample = cylPos - vec3(windDir * (12.0 * windScale), -0.9) * time + vec3(float(layer) * 5.7);
                float gustVeil = precipNoise(sandSample.xy * 0.24 + vec2(sandSample.z * 0.35, float(layer) * 3.1));
                float gustMask = smoothstep(0.30, 0.85, gustVeil);
                outCol = mix(outCol, sandTint, clamp(gustMask * layerFade * 0.16, 0.0, 0.26));
                if (layer < 2) {
                    float wispNoise = precipNoise(sandSample.xy * 0.85 + vec2(cylPos.z * 0.55) - windDir * (time * 9.0 * windScale));
                    float wisp = smoothstep(0.76, 0.94, wispNoise) * gustMask;
                    outCol += sandTint * (wisp * layerFade * 0.12);
                }
            } else {
                float cols = floor(2.0 * PI * r * 2.0 + 0.5);
                float swirlU = sin(time * 1.8 + cylPos.z * 1.1 + float(layer)) * 0.35;
                float colPhase = theta01 * cols + windCross * cylPos.z * (0.12 * windScale) + swirlU + float(layer) * 11.3;
                float colId = mod(floor(colPhase), cols);
                float colSeed = precipHash(vec2(colId, float(layer) * 29.1));
                float fallRate = (2.4 + 0.6 * float(layer)) * (0.8 + 0.4 * colSeed);
                float zCoord = cylPos.z * (1.15 - 0.12 * float(layer)) + time * fallRate + colSeed * 23.0;
                float cellZ = floor(zCoord);
                float zFrac = fract(zCoord) - 0.5;
                float jX = (precipHash(vec2(colId + cellZ * 23.0, float(layer) * 41.3)) - 0.5) * 0.48;
                float fX = fract(colPhase) - 0.5 - jX;
                float r2 = fX * fX * 2.4 + zFrac * zFrac * 1.8;
                float flakeSeed = precipHash(vec2(colId * 17.0 + cellZ, float(layer) * 41.0));
                float flake = smoothstep(0.08, 0.012, r2) * step(0.50 - 0.24 * precipIntensity, flakeSeed);
                outCol += snowTint * (flake * layerFade * 0.42);
            }
        }
    }

    fragColor = vec4(outCol, color.a);
}
