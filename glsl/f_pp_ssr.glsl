#include "u_screeneffect.glsl"

#include "i_coords.glsl"
#include "i_water.glsl"

// Screen-space reflections for the retro pipeline, with a static reflection
// probe behind them (design note graphics_preset). The opaque pass leaves
// each pixel's reflectivity in its colour's alpha (the env-map strength of
// env-mapped surfaces, 0 elsewhere). For reflective pixels a view-space ray
// is marched over the depth buffer (refined by bisection); a miss, or a
// fading hit, falls back to the area's probe: six 90-degree faces side by
// side in sEnvMap. The result replaces part of the surface colour, by
// reflectivity and a Schlick Fresnel term. Alpha leaves as 1.
// uSSRParams: strength, max distance (m), probe valid, noise frame.

const int STEPS = 40;
const int REFINE = 6;

uniform sampler2D sMainTex;
uniform sampler2D sGBufDepth;
uniform sampler2D sEnvMap;

noperspective in vec2 fragUV1;

out vec4 fragColor;

vec3 viewPosAt(vec2 uv) {
    return reconstructViewPos(uv, sGBufDepth);
}

vec3 viewNormalScaled(vec2 uv, vec3 center, float pxScale) {
    vec2 t = uScreenResolutionRcp * pxScale;
    vec3 l = viewPosAt(uv - vec2(t.x, 0.0));
    vec3 r = viewPosAt(uv + vec2(t.x, 0.0));
    vec3 b = viewPosAt(uv - vec2(0.0, t.y));
    vec3 u = viewPosAt(uv + vec2(0.0, t.y));
    vec3 dx = abs(r.z - center.z) < abs(center.z - l.z) ? r - center : center - l;
    vec3 dy = abs(u.z - center.z) < abs(center.z - b.z) ? u - center : center - b;
    return normalize(cross(dx, dy));
}

vec3 smoothViewNormal(vec2 uv, vec3 center) {
    // Scale the Depth24 finite-difference tap spacing with distance so gentle
    // outdoor sand/floor slopes at 10..35m do not quantize into stair-step rings.
    float pxScale = clamp(length(center) * 0.24, 1.0, 4.0);
    vec3 nCenter = viewNormalScaled(uv, center, pxScale);
    vec2 step2 = uScreenResolutionRcp * (pxScale * 2.0);
    vec3 acc = nCenter;
    float wSum = 1.0;
    const vec2 offsets[8] = vec2[](
        vec2(1.0, 0.0), vec2(-1.0, 0.0), vec2(0.0, 1.0), vec2(0.0, -1.0),
        vec2(1.0, 1.0), vec2(-1.0, 1.0), vec2(1.0, -1.0), vec2(-1.0, -1.0));
    for (int i = 0; i < 8; ++i) {
        vec2 nuv = clamp(uv + offsets[i] * step2, vec2(0.001), vec2(0.999));
        vec3 np = viewPosAt(nuv);
        float dz = abs(np.z - center.z);
        if (dz < 0.28) {
            vec3 nn = viewNormalScaled(nuv, np, pxScale);
            float nAgree = smoothstep(0.55, 0.95, dot(nCenter, nn));
            float w = exp(-dz * 10.0) * nAgree;
            acc += nn * w;
            wSum += w;
        }
    }
    return normalize(acc / max(wSum, 1e-4));
}

vec2 projectToUV(vec3 viewPos) {
    vec4 clip = uProjection * vec4(viewPos, 1.0);
    return clip.xy / clip.w * 0.5 + 0.5;
}

// The probe: face i looks along PROBE_DIRS[i] with PROBE_UPS[i] up, the
// same bases the scene graph renders them with.
const vec3 PROBE_DIRS[6] = vec3[](vec3(1, 0, 0), vec3(-1, 0, 0), vec3(0, 1, 0), vec3(0, -1, 0), vec3(0, 0, 1), vec3(0, 0, -1));
const vec3 PROBE_UPS[6] = vec3[](vec3(0, 0, 1), vec3(0, 0, 1), vec3(0, 0, 1), vec3(0, 0, 1), vec3(0, -1, 0), vec3(0, 1, 0));

vec3 sampleProbe(vec3 dir) {
    vec3 a = abs(dir);
    int face;
    if (a.x >= a.y && a.x >= a.z) {
        face = dir.x > 0.0 ? 0 : 1;
    } else if (a.y >= a.z) {
        face = dir.y > 0.0 ? 2 : 3;
    } else {
        face = dir.z > 0.0 ? 4 : 5;
    }
    vec3 f = PROBE_DIRS[face];
    vec3 right = normalize(cross(f, PROBE_UPS[face]));
    vec3 up = cross(right, f);
    float d = dot(dir, f);
    vec2 st = vec2(dot(dir, right), dot(dir, up)) / max(d, 1e-4);
    vec2 size = vec2(textureSize(sEnvMap, 0));
    float halfTexel = 0.5 * 6.0 / size.x;
    float x = clamp(st.x * 0.5 + 0.5, halfTexel, 1.0 - halfTexel);
    float y = clamp(st.y * 0.5 + 0.5, 0.5 / size.y, 1.0 - 0.5 / size.y);
    return textureLod(sEnvMap, vec2((float(face) + x) / 6.0, y), 0.0).rgb;
}

float noise(vec2 p) {
    return fract(52.9829189 * fract(dot(p, vec2(0.06711056, 0.00583715))));
}

void main() {
    vec4 color = texture(sMainTex, fragUV1);
    float reflectivity = color.a;
    if (reflectivity <= 0.01) {
        fragColor = vec4(color.rgb, 1.0);
        return;
    }
    bool isWater = (reflectivity > 0.93);
    vec3 P = viewPosAt(fragUV1);
    mat3 viewRot = transpose(mat3(uSSRViewInv));
    // Reconstructing flatN from Depth24 finite differences creates stair-step contours on flat water.
    vec3 N = isWater ? normalize(viewRot * vec3(0.0, 0.0, 1.0)) : smoothViewNormal(fragUV1, P);
    if (!isWater && length(P) > 1.8) {
        vec3 worldApproxN = (uSSRViewInv * vec4(N, 0.0)).xyz;
        float horizAmt = smoothstep(0.82, 0.96, worldApproxN.z) * smoothstep(1.8, 6.5, length(P));
        vec3 leveledWorldN = normalize(vec3(worldApproxN.xy * mix(1.0, 0.14, horizAmt), max(worldApproxN.z, 0.82)));
        N = normalize(mix(N, normalize(viewRot * leveledWorldN), horizAmt * 0.88));
    }
    vec3 flatN = N;
    vec3 V = normalize(P);
    if (isWater && uLensParams.y > 0.5) {
        vec3 worldPos = (uSSRViewInv * vec4(P, 1.0)).xyz;
        vec2 wGrad = waterWaveGradient(worldPos.xy, uLensParams.x, length(P)) * 0.26;
        vec3 worldWaterN = normalize(vec3(-wGrad.x, -wGrad.y, 1.0));
        vec3 waterViewN = normalize(viewRot * worldWaterN);
        if (dot(waterViewN, flatN) > 0.25) {
            N = waterViewN;
        }
    }
    vec3 R = normalize(reflect(V, N));
    if (isWater && dot(R, flatN) < 0.04) {
        R = normalize(R + flatN * (0.05 - dot(R, flatN)));
    }

    float maxDistance = isWater ? max(uSSRParams.y, 110.0) : uSSRParams.y;
    int totalSteps = isWater ? 48 : STEPS;
    float tStart = isWater ? 0.06 : 0.035;
    float jitter = noise(gl_FragCoord.xy + 3.7 * uSSRParams.w);
    vec3 hitColor = vec3(0.0);
    float hitWeight = 0.0;
    float hitDist = maxDistance;
    float previous = 0.0;
    for (int i = 1; i <= totalSteps; ++i) {
        // Hybrid step spacing captures nearby NPC silhouettes near water/floors while reaching far rooms.
        float s = (float(i) - 1.0 + jitter) / float(totalSteps);
        float t = maxDistance * mix(s, s * s, 0.68) + tStart;
        vec3 Q = P + R * t;
        if (Q.z > -0.05) {
            break; // behind the camera
        }
        vec2 uv = projectToUV(Q);
        if (any(lessThan(uv, vec2(0.0))) || any(greaterThan(uv, vec2(1.0)))) {
            break;
        }
        float sceneZ = viewPosAt(uv).z;
        float stepSpan = max(t - previous, 0.03);
        float thickness = (isWater ? 0.06 : 0.11) + 1.32 * stepSpan + 0.015 * t;
        if (Q.z < sceneZ && sceneZ - Q.z < thickness && (!isWater || textureLod(sMainTex, uv, 0.0).a < 0.92)) {
            float lo = previous;
            float hi = t;
            for (int j = 0; j < REFINE; ++j) {
                float mid = 0.5 * (lo + hi);
                vec3 M = P + R * mid;
                vec2 muv = projectToUV(M);
                if (M.z < viewPosAt(muv).z && (!isWater || textureLod(sMainTex, muv, 0.0).a < 0.92)) {
                    hi = mid;
                } else {
                    lo = mid;
                }
            }
            vec2 huv = projectToUV(P + R * hi);
            vec2 edge = smoothstep(vec2(0.0), vec2(0.07), huv) * (1.0 - smoothstep(vec2(0.93), vec2(1.0), huv));
            hitDist = hi;
            hitWeight = edge.x * edge.y * (1.0 - smoothstep(0.65 * maxDistance, maxDistance, hi));
            hitColor = textureLod(sMainTex, huv, 0.0).rgb;
            vec2 blurStep = uScreenResolutionRcp * clamp(hi * 0.14, 0.0, 2.0) * (isWater ? 0.55 : (1.0 - reflectivity * 0.65));
            if (max(blurStep.x, blurStep.y) > max(uScreenResolutionRcp.x, uScreenResolutionRcp.y) * 0.35) {
                vec3 bSum = hitColor * 0.40;
                float bW = 0.40;
                const vec2 bOff[4] = vec2[](vec2(1.0, 0.0), vec2(-1.0, 0.0), vec2(0.0, 1.0), vec2(0.0, -1.0));
                for (int k = 0; k < 4; ++k) {
                    vec2 nuv = clamp(huv + bOff[k] * blurStep, vec2(0.001), vec2(0.999));
                    if (viewPosAt(nuv).z <= (P + R * hi).z + 0.65) {
                        bSum += textureLod(sMainTex, nuv, 0.0).rgb * 0.15;
                        bW += 0.15;
                    }
                }
                hitColor = bSum / max(bW, 1e-4);
            }
            break;
        }
        previous = t;
    }
    if (isWater) {
        hitColor = min(hitColor, vec3(1.55));
        float cosTheta = clamp(dot(-V, N), 0.0, 1.0);
        float waterFresnel = clamp(0.18 + 0.82 * pow(1.0 - cosTheta, 4.0), 0.18, 0.96);
        float amount = clamp(hitWeight * waterFresnel * 0.88, 0.0, 0.90);
        fragColor = vec4(mix(color.rgb, hitColor, amount), 1.0);
        return;
    }
    vec3 reflection = hitColor;
    if (uSSRParams.z > 0.5) {
        vec3 worldR = normalize((uSSRViewInv * vec4(R, 0.0)).xyz);
        reflection = mix(sampleProbe(worldR), hitColor, hitWeight);
        hitWeight = 1.0;
    }
    float metalness = smoothstep(0.18, 0.65, reflectivity);
    float surfLum = max(dot(color.rgb, vec3(0.2126, 0.7152, 0.0722)), 1e-3);
    vec3 surfChroma = clamp(color.rgb / surfLum, vec3(0.45), vec3(1.65));
    vec3 conductorTint = mix(vec3(1.0), surfChroma, metalness * 0.55);
    reflection = min(reflection, vec3(1.65)) * conductorTint;
    float cosTheta = clamp(dot(-V, N), 0.0, 1.0);
    float f0 = mix(0.08, 0.68, metalness);
    float fresnel = f0 + (1.0 - f0) * pow(1.0 - cosTheta, 4.0);
    float amount = clamp(min(1.0, mix(1.45, 2.15, metalness) * reflectivity) * fresnel * uSSRParams.x * hitWeight, 0.0, 0.92);
    fragColor = vec4(mix(color.rgb, reflection, amount), 1.0);
}
