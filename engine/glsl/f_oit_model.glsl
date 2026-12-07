#include "u_globals.glsl"
#include "u_locals.glsl"

#include "i_forcesight.glsl"
#include "i_luma.glsl"
#include "i_math.glsl"
#include "i_lighting.glsl"
#include "i_normalmap.glsl"
#include "i_oit.glsl"

#include "i_envmap.glsl"
#include "i_water.glsl"

uniform sampler2D sMainTex;
uniform sampler2D sLightmap;
uniform sampler2D sEnvMap;
uniform sampler2D sNormalMap;
uniform sampler2DArray sBumpMapArray;
uniform samplerCube sEnvMapCube;
uniform sampler2D sGBufDepth;
uniform sampler2D sSSR;

in vec4 fragPosWorld;
in vec3 fragNormalWorld;
in vec2 fragUV1;
in vec2 fragUV2;
in vec3 fragObjectAmbient;
in vec3 fragObjectDiffuse;
in mat3 fragTBN;

layout(location = 0) out vec4 fragColor1;
layout(location = 1) out vec4 fragColor2;

float waterLinearizeDepth(float depth) {
    float z = depth * 2.0 - 1.0;
    return (2.0 * uClipNear * uClipFar) / (uClipFar + uClipNear - z * (uClipFar - uClipNear));
}

vec3 oitViewPosAt(vec2 uv) {
    float d = textureLod(sGBufDepth, clamp(uv, vec2(0.001), vec2(0.999)), 0.0).r;
    vec4 clip = vec4(uv * 2.0 - 1.0, d * 2.0 - 1.0, 1.0);
    vec4 vp = uProjectionInv * clip;
    return vp.xyz / vp.w;
}

vec2 oitProjectToUV(vec3 vp) {
    vec4 clip = uProjection * vec4(vp, 1.0);
    return (clip.xy / clip.w) * 0.5 + 0.5;
}

vec3 getNormal(vec2 uv) {
    if (isFeatureEnabled(FEATURE_NORMALMAP)) {
        return normalFromNormalMap(sNormalMap, uv, fragTBN);
    } else if (isFeatureEnabled(FEATURE_BUMPMAP)) {
        return normalFromBumpMap(sBumpMapArray, uv, fragTBN);
    } else {
        return normalize(fragNormalWorld);
    }
}

// A programmed body overlay (design note v14_programmed_effects): the
// texture on the mesh UVs, unlit, a flipbook frame when it is an array,
// added to what is behind it when additive (as "Lighten" particles are not:
// it is a layer, weighted by its brightness), else alpha blended.
void shellMain(vec2 uv) {
    vec4 texel = uSurfaceParams.z > 0.5
                     ? texture(sBumpMapArray, vec3(uv, float(uBumpMapFrame)))
                     : texture(sMainTex, uv);
    vec3 color = texel.rgb * uColor.rgb;
    float alpha;
    if (uSurfaceParams.w > 0.5) {
        color *= texel.a * uColor.a;
        alpha = clamp(rgbToLuma(color), 0.0, 1.0);
        if (alpha < 0.002) {
            discard;
        }
        color /= alpha;
    } else {
        alpha = texel.a * uColor.a;
        if (alpha < 0.002) {
            discard;
        }
    }
    float w = OIT_weight(gl_FragCoord.z, alpha);
    fragColor1 = vec4(color * w, alpha);
    fragColor2 = vec4(w, 0.0, 0.0, 0.0);
}

void main() {
    vec2 uv = vec2(uUV * vec3(fragUV1, 1.0));
    if (isFeatureEnabled(FEATURE_SHELL)) {
        shellMain(uv);
        return;
    }

    vec4 mainTexSample = texture(sMainTex, uv);
    vec3 diffuseColor = mainTexSample.rgb;
    float diffuseAlpha = mainTexSample.a;
    if (isFeatureEnabled(FEATURE_SABER) && uParticleParams.z > 0.5) {
        // Lightsaber glow: the bright middle of the blade texture goes
        // towards white (the core); the edges keep the blade colour (the halo).
        float core = smoothstep(0.45, 0.9, rgbToLuma(diffuseColor));
        diffuseColor = mix(diffuseColor, vec3(1.0), 0.55 * core);
    }

    vec3 normal = getNormal(uv);

    float objectAlpha = uColor.a;
    if (!isFeatureEnabled(FEATURE_ENVMAP)) {
        objectAlpha *= diffuseAlpha;
    } else if (!isFeatureEnabled(FEATURE_STATIC) && uColor.a < 0.99 && diffuseAlpha < 0.02 && max(diffuseColor.r, max(diffuseColor.g, diffuseColor.b)) < 0.02) {
        discard;
    }
    if (objectAlpha == 0.0) {
        discard;
    }

    vec3 ambient = vec3(0.0);
    vec3 diffuse = uSelfIllumColor.rgb;
    if (isFeatureEnabled(FEATURE_LIGHTMAP)) {
        vec4 lightmapSample = texture(sLightmap, fragUV2);
        diffuse += lightmapSample.rgb;
        if (isFeatureEnabled(FEATURE_WATER)) {
            diffuse = mix(vec3(1.0), diffuse, 0.2);
        }
    } else if (!isFeatureEnabled(FEATURE_STATIC) && !isFeatureEnabled(FEATURE_OBJECTLIGHTS)) {
        ambient += uAmbientColor.rgb * uWorldAmbientColor.rgb;
    }
    if (isFeatureEnabled(FEATURE_OBJECTLIGHTS)) {
        // Lit per vertex in v_model (fixed-function look).
        ambient += fragObjectAmbient;
        diffuse += fragObjectDiffuse;
    }
    for (int i = 0; i < uNumLights; ++i) {
        if (isFeatureEnabled(FEATURE_OBJECTLIGHTS)) {
            break;
        }
        if (isFeatureEnabled(FEATURE_STATIC) && uLights[i].dynamicType != LIGHT_DYNAMIC_TYPE_ALL) {
            continue;
        }
        vec3 lightPos = uLights[i].position.xyz - fragPosWorld.xyz;
        float lightDist = length(lightPos);
        if (lightDist > uLights[i].radius) { // reach ends at the radius (was compared with radius squared)
            continue;
        }
        vec3 lightDir = lightPos / max(1e-4, lightDist);
        float diff = max(0.0, dot(normal, lightDir));
        float attenuation = lightAttenuationQuadratic(uLights[i], lightDist);
        vec3 lightColor = uLights[i].color.rgb;
        if (uLights[i].ambientOnly) {
            ambient += uLights[i].multiplier * attenuation * uAmbientColor.rgb * lightColor;
        } else {
            diffuse += uLights[i].multiplier * diff * attenuation * uDiffuseColor.rgb * lightColor;
        }
    }
    vec3 lighting = min(vec3(1.0), ambient + max(vec3(0.0), diffuse));

    vec3 objectColor = lighting * uColor.rgb * diffuseColor;
    if (uForceSight.x > 0.5 && isFeatureEnabled(FEATURE_FORCEGLOW)) {
        // Force Sight glow (upstream #356), added over the scene: its own
        // colour weighted by the texture's coverage.
        objectAlpha = diffuseAlpha * FORCE_SIGHT_GLOW_ALPHA;
        if (objectAlpha == 0.0) {
            discard;
        }
        objectColor = forceSightGlow(diffuseColor, uForceSightColor) / objectAlpha;
        float glowWeight = OIT_weight(gl_FragCoord.z, objectAlpha);
        fragColor1 = vec4(objectColor * glowWeight, objectAlpha);
        fragColor2 = vec4(glowWeight, 0.0, 0.0, 0.0);
        return;
    }
    if (uForceSight.x > 0.5) {
        objectColor = forceSightGrey(objectColor);
        objectAlpha *= uForceSightColor.a;
    } else {
        bool atmosWater = isFeatureEnabled(FEATURE_WATER) && (uAtmosParams.x > 0.5 || uAtmosParams.w > 0.5);
        vec3 envSample = vec3(0.0);
        if (isFeatureEnabled(FEATURE_ENVMAP)) {
            vec3 I = normalize(fragPosWorld.xyz - uCameraPosition.xyz);
            vec3 R = reflect(I, normal);
            vec4 envmapSample = sampleEnvMap(sEnvMap, sEnvMapCube, R);
            envSample = envmapSample.rgb;
            if (!atmosWater) {
                objectColor += envSample * (1.0 - diffuseAlpha);
            }
        }
        if (atmosWater) {
            vec3 viewVec = uCameraPosition.xyz - fragPosWorld.xyz;
            float dist = length(viewVec);
            vec3 viewDir = viewVec / max(dist, 1e-4);
            vec3 geomN = normalize(fragNormalWorld);
            bool outdoorAtmos = (uAtmosParams.x > 0.5) && (max(lighting.r, max(lighting.g, lighting.b)) > 0.08);
            vec3 sunDir = normalize(uAtmosSunDir.xyz);
            vec3 sunNorm = uAtmosSunColor.rgb / max(max(uAtmosSunColor.r, max(uAtmosSunColor.g, uAtmosSunColor.b)), 1.0);
            if (abs(geomN.z) < 0.45) {
                objectColor = waterShadeWaterfall(fragPosWorld.xyz, objectColor, sunNorm, outdoorAtmos, uAtmosSunDir.w);
                if (uParticleParams.w > 0.5 && uParticleParams.y > 0.5) {
                    vec2 screenUV = gl_FragCoord.xy / max(vec2(textureSize(sGBufDepth, 0)), vec2(1.0));
                    vec2 wfOff = vec2(sin(fragPosWorld.z * 7.0 + uAtmosSunDir.w * 9.0), cos(fragPosWorld.z * 5.0 - uAtmosSunDir.w * 7.0)) * 0.012;
                    vec3 wfBg = textureLod(sSSR, clamp(screenUV + wfOff, vec2(0.001), vec2(0.999)), 0.0).rgb;
                    objectColor = mix(wfBg * 0.85, objectColor, 0.62);
                    objectAlpha = 0.90;
                } else {
                    objectAlpha = clamp(max(objectAlpha, 0.48), 0.48, 0.90);
                }
            } else {
                float waterFresnel = 0.5;
                vec3 skyReflWater = waterShadeSurface(
                    fragPosWorld.xyz,
                    viewDir,
                    dist,
                    objectColor,
                    envSample,
                    uAtmosSunDir.w,
                    outdoorAtmos,
                    sunDir,
                    uAtmosSunColor.rgb,
                    uAtmosZenithColor.rgb,
                    uAtmosHorizonColor.rgb,
                    uAtmosShadowTint.rgb,
                    uAtmosZenithColor.w,
                    uAtmosHorizonColor.w,
                    uAtmosSunColor.w,
                    (uWeatherConfig.x > 0.5 && uWeatherConfig.x < 1.5) ? uWeatherParams.x : 0.0,
                    uWeatherConfig,
                    uWeatherParams.w,
                    waterFresnel);
                objectColor = skyReflWater;
                objectAlpha = clamp(mix(clamp(uWaterAlpha * 0.55, 0.22, 0.55), 0.92, waterFresnel), 0.24, 0.94);
                if (uParticleParams.y > 0.5) {
                    vec2 fullSize = max(vec2(textureSize(sGBufDepth, 0)), vec2(1.0));
                    vec2 screenUV = gl_FragCoord.xy / fullSize;
                    float sceneDepth = texelFetch(sGBufDepth, ivec2(gl_FragCoord.xy), 0).r;
                    float surfLinDepth = waterLinearizeDepth(gl_FragCoord.z);
                    float waterDepth = max(waterLinearizeDepth(sceneDepth) - surfLinDepth, 0.0);
                    float shoreFade = smoothstep(0.0, 0.46, waterDepth);
                    if (shoreFade < 0.004) {
                        discard;
                    }
                    if (uParticleParams.w > 0.5) {
                        float rainAmt = (uWeatherConfig.x > 0.5 && uWeatherConfig.x < 1.5) ? uWeatherParams.x : 0.0;
                        vec2 wGrad = waterWaveGradient(fragPosWorld.xy, uAtmosSunDir.w, dist) * mix(1.0, 1.38, clamp(rainAmt, 0.0, 1.0))
                                     + waterRainRipples(fragPosWorld.xy, uAtmosSunDir.w, dist, rainAmt);
                        vec3 waterN = normalize(vec3(-wGrad.x, -wGrad.y, 1.0));

                        // Depth-guarded Snell light refraction + chromatic dispersion + underwater caustics.
                        vec2 refrOff = waterN.xy * clamp(waterDepth * 0.085, 0.003, 0.045) / max(1.0 + dist * 0.06, 1.0) * shoreFade;
                        float refrLinD = waterLinearizeDepth(textureLod(sGBufDepth, clamp(screenUV + refrOff, vec2(0.001), vec2(0.999)), 0.0).r);
                        if (refrLinD < surfLinDepth - 0.02) {
                            refrOff = vec2(0.0);
                        }
                        vec3 refrBed = vec3(
                            textureLod(sSSR, clamp(screenUV + refrOff * 0.88, vec2(0.001), vec2(0.999)), 0.0).r,
                            textureLod(sSSR, clamp(screenUV + refrOff * 1.00, vec2(0.001), vec2(0.999)), 0.0).g,
                            textureLod(sSSR, clamp(screenUV + refrOff * 1.12, vec2(0.001), vec2(0.999)), 0.0).b);
                        float caustic = waterCausticPattern(fragPosWorld.xy + refrOff * 8.0, wGrad, uAtmosSunDir.w);
                        float overcast = clamp(uWeatherConfig.y, 0.0, 1.0);
                        refrBed += refrBed * sunNorm * (caustic * 0.65 * (outdoorAtmos ? (1.0 - overcast * 0.75) : 0.35) * exp(-waterDepth * 0.65));
                        vec3 absorb = exp(-waterDepth * vec3(0.85, 0.28, 0.18));
                        vec3 waterScatter = outdoorAtmos ? mix(vec3(0.03, 0.24, 0.30), skyReflWater * 0.45, 0.35) : vec3(0.02, 0.10, 0.14);
                        vec3 refractedBody = mix(waterScatter, refrBed * absorb, clamp(absorb.g * 0.88 + 0.12, 0.08, 0.96));

                        // Live screen-space NPC & world reflections on transparent water.
                        vec3 P = (uView * vec4(fragPosWorld.xyz, 1.0)).xyz;
                        vec3 V = normalize(P);
                        vec3 viewWaterN = normalize((uView * vec4(normalize(vec3(-wGrad.x * 0.42, -wGrad.y * 0.42, 1.0)), 0.0)).xyz);
                        vec3 R = normalize(reflect(V, viewWaterN));
                        vec3 ssrHit = vec3(0.0);
                        float ssrW = 0.0;
                        float prevT = 0.0;
                        const int W_STEPS = 20;
                        const float W_MAX_D = 45.0;
                        for (int s = 1; s <= W_STEPS; ++s) {
                            float f = float(s) / float(W_STEPS);
                            float t = W_MAX_D * mix(f, f * f, 0.70) + 0.06;
                            vec3 Q = P + R * t;
                            if (Q.z > -0.05) {
                                break;
                            }
                            vec2 ruv = oitProjectToUV(Q);
                            if (any(lessThan(ruv, vec2(0.0))) || any(greaterThan(ruv, vec2(1.0)))) {
                                break;
                            }
                            float sz = oitViewPosAt(ruv).z;
                            float thick = 0.07 + 1.15 * max(t - prevT, 0.04) + 0.015 * t;
                            if (Q.z < sz && sz - Q.z < thick) {
                                vec2 edge = smoothstep(vec2(0.0), vec2(0.07), ruv) * (1.0 - smoothstep(vec2(0.93), vec2(1.0), ruv));
                                ssrW = edge.x * edge.y * (1.0 - smoothstep(0.65 * W_MAX_D, W_MAX_D, t));
                                ssrHit = min(textureLod(sSSR, ruv, 0.0).rgb, vec3(1.45));
                                break;
                            }
                            prevT = t;
                        }
                        vec3 reflTerm = mix(skyReflWater, ssrHit, ssrW);
                        objectColor = mix(refractedBody, reflTerm, clamp(waterFresnel * 0.92, 0.12, 0.94));
                        objectAlpha = clamp(shoreFade * 0.98, 0.0, 0.98);
                    } else {
                        float depthDensity = smoothstep(0.08, 1.85, waterDepth);
                        objectAlpha = clamp(mix(0.18, objectAlpha, mix(0.42, 1.0, depthDensity)), 0.16, 0.94) * shoreFade;
                    }
                    vec4 shoreFoam = waterShoreFoam(fragPosWorld.xy, waterDepth, uAtmosSunDir.w, sunNorm, outdoorAtmos);
                    objectColor = mix(objectColor, shoreFoam.rgb, shoreFoam.a);
                    objectAlpha = clamp(objectAlpha + shoreFoam.a * 0.45 * smoothstep(0.0, 0.06, waterDepth), 0.0, 0.98);
                    if (objectAlpha < 0.004) {
                        discard;
                    }
                }
            }
        } else if (isFeatureEnabled(FEATURE_WATER)) {
            objectColor *= uWaterAlpha;
        } else if (uParticleParams.w > 0.5 && uParticleParams.y > 0.5 && isFeatureEnabled(FEATURE_ENVMAP) && !isFeatureEnabled(FEATURE_PREMULALPHA) && objectAlpha < 0.92 && diffuseAlpha > 0.05 && (isFeatureEnabled(FEATURE_STATIC) || uColor.a > 0.95)) {
            // Refractive glass, shields, visors, and kolto panels bend background light via Snell displacement.
            vec2 fullSize = max(vec2(textureSize(sGBufDepth, 0)), vec2(1.0));
            vec2 screenUV = gl_FragCoord.xy / fullSize;
            vec3 viewN = normalize((uView * vec4(normal, 0.0)).xyz);
            vec2 refrOff = viewN.xy * (1.0 - 1.0 / 1.49) * 0.032 * (1.0 - 0.18 * objectAlpha);
            float surfLinDepth = waterLinearizeDepth(gl_FragCoord.z);
            float refrLinD = waterLinearizeDepth(textureLod(sGBufDepth, clamp(screenUV + refrOff, vec2(0.001), vec2(0.999)), 0.0).r);
            if (refrLinD < surfLinDepth - 0.02) {
                refrOff = vec2(0.0);
            }
            vec3 glassBg = vec3(
                textureLod(sSSR, clamp(screenUV + refrOff * 0.90, vec2(0.001), vec2(0.999)), 0.0).r,
                textureLod(sSSR, clamp(screenUV + refrOff * 1.00, vec2(0.001), vec2(0.999)), 0.0).g,
                textureLod(sSSR, clamp(screenUV + refrOff * 1.10, vec2(0.001), vec2(0.999)), 0.0).b);
            vec3 viewDirGlass = normalize(uCameraPosition.xyz - fragPosWorld.xyz);
            float glassFresnel = clamp(0.06 + 0.94 * pow(clamp(1.0 - dot(normal, viewDirGlass), 0.0, 1.0), 4.0), 0.06, 0.95);
            vec3 glassTint = mix(vec3(1.0), clamp(diffuseColor * 1.25, vec3(0.45), vec3(1.15)), clamp(objectAlpha * 0.65, 0.0, 0.65));
            objectColor = glassBg * glassTint * (1.0 - glassFresnel * 0.35) + objectColor * (0.25 + 0.45 * objectAlpha) + envSample * glassFresnel * 0.85;
            objectAlpha = clamp(mix(0.68, 0.96, objectAlpha), 0.55, 0.96);
        }
    }

    if (isFeatureEnabled(FEATURE_PREMULALPHA)) {
        // Convert the lit SRC_ALPHA contribution, not unlit texture RGB.
        // Zero-light additive surfaces must contribute neither color nor opacity.
        objectColor *= objectAlpha;
        objectAlpha = clamp(rgbToLuma(objectColor), 0.0, 1.0);
        if (objectAlpha == 0.0) {
            discard;
        }
        objectColor /= objectAlpha;
    }

    objectColor = vec3(
        (isnan(objectColor.r) || isinf(objectColor.r)) ? 0.0 : clamp(objectColor.r, 0.0, 60000.0),
        (isnan(objectColor.g) || isinf(objectColor.g)) ? 0.0 : clamp(objectColor.g, 0.0, 60000.0),
        (isnan(objectColor.b) || isinf(objectColor.b)) ? 0.0 : clamp(objectColor.b, 0.0, 60000.0));
    float w = OIT_weight(gl_FragCoord.z, objectAlpha);
    fragColor1 = vec4(objectColor * w, objectAlpha);
    fragColor2 = vec4(w, 0.0, 0.0, 0.0);
}
