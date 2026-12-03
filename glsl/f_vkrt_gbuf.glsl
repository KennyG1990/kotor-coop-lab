#include "u_globals.glsl"
#include "u_locals.glsl"

#include "i_gamma.glsl"
#include "i_hash.glsl"
#include "i_hashedalpha.glsl"
#include "i_luma.glsl"
#include "i_math.glsl"
#include "i_normalmap.glsl"

uniform sampler2D sMainTex;
uniform sampler2D sNormalMap;
uniform sampler2D sMaterialMap;
uniform sampler2D sLightmap;
uniform sampler2DArray sBumpMapArray;

in vec4 fragPos;
in vec4 fragPosWorld;
in vec3 fragNormalWorld;
in mat3 fragTBN;
in vec2 fragUV1;
in vec2 fragUV2;

layout(location = 0) out vec4 fragPosRough;
layout(location = 1) out vec4 fragNormMetal;
layout(location = 2) out vec4 fragAlbedoLm;
layout(location = 3) out vec4 fragEmisGeom;

vec3 safeNormalize(vec3 v, vec3 fallback) {
    float len2 = dot(v, v);
    if (len2 <= 1e-10 || any(isnan(v)) || any(isinf(v))) {
        return fallback;
    }
    return v * inversesqrt(len2);
}

void main() {
    vec2 uv = vec2(uUV * vec3(fragUV1, 1.0));
    vec4 mainTexSample = texture(sMainTex, uv);

    if (!isFeatureEnabled(FEATURE_ENVMAP)) {
        if (isFeatureEnabled(FEATURE_HASHEDALPHATEST)) {
            hashedAlphaTest(mainTexSample.a, fragPosWorld.xyz);
        } else if (mainTexSample.a == 0.0) {
            discard;
        }
    }

    vec3 albedoLinear = gammaToLinear(max(mainTexSample.rgb * uColor.rgb, vec3(0.0)));
    if (any(isnan(albedoLinear)) || any(isinf(albedoLinear))) {
        albedoLinear = vec3(0.0);
    }

    if (isFeatureEnabled(FEATURE_BACKGROUND)) {
        // Skybox backdrop: mark roughness = -2.0 so Vulkan passes emissive sky through unlit
        fragPosRough = vec4(fragPosWorld.xyz, -2.0);
        fragNormMetal = vec4(0.0, 0.0, 1.0, 0.0);
        fragAlbedoLm = vec4(albedoLinear, 1.0);
        fragEmisGeom = vec4(albedoLinear * 1.15, 0.0);
        return;
    }

    vec3 geomNormal = safeNormalize(fragNormalWorld, vec3(0.0, 0.0, 1.0));
    vec3 normal = geomNormal;
    if (isFeatureEnabled(FEATURE_NORMALMAP)) {
        vec3 mapped = safeNormalize(normalFromNormalMap(sNormalMap, uv, fragTBN), geomNormal);
        if (isFeatureEnabled(FEATURE_SURFACEDETAIL)) {
            normal = safeNormalize(mix(geomNormal, mapped, uSurfaceParams.x), geomNormal);
        } else {
            normal = mapped;
        }
    } else if (isFeatureEnabled(FEATURE_BUMPMAP)) {
        vec3 mapped = safeNormalize(normalFromBumpMap(sBumpMapArray, uv, fragTBN), geomNormal);
        normal = mapped;
    }

    float isCharacter = isFeatureEnabled(FEATURE_LIGHTMAP) ? 0.0 : 1.0;

    float roughness = 0.85;
    float metallic = 0.0;
    if (isFeatureEnabled(FEATURE_SURFACEDETAIL) && isFeatureEnabled(FEATURE_MATERIALMAP)) {
        vec4 matSample = texture(sMaterialMap, uv);
        roughness = clamp(matSample.r, 0.06, 0.98);
        metallic = clamp(matSample.g, 0.0, 1.0);
    } else if (isFeatureEnabled(FEATURE_ENVMAP)) {
        float refl = clamp(1.0 - mainTexSample.a, 0.0, 1.0);
        metallic = mix(0.28, 0.88, smoothstep(0.08, 0.55, refl));
        roughness = mix(0.46, 0.12, sqrt(refl));
    } else {
        float luma = rgbToLuma(mainTexSample.rgb);
        if (isCharacter > 0.5) {
            roughness = clamp(mix(0.96, 0.86, smoothstep(0.25, 0.85, luma)), 0.85, 0.97);
        } else {
            roughness = clamp(mix(0.94, 0.76, smoothstep(0.25, 0.85, luma)), 0.74, 0.95);
        }
        metallic = 0.0;
    }

    float lmLuma = 0.85;
    if (isFeatureEnabled(FEATURE_LIGHTMAP)) {
        lmLuma = clamp(rgbToLuma(texture(sLightmap, fragUV2).rgb), 0.10, 1.4);
    }

    vec3 emissiveLinear = gammaToLinear(max(uSelfIllumColor.rgb, vec3(0.0))) * albedoLinear;
    if (any(isnan(emissiveLinear)) || any(isinf(emissiveLinear))) {
        emissiveLinear = vec3(0.0);
    }

    fragPosRough = vec4(fragPosWorld.xyz, roughness);
    fragNormMetal = vec4(normal, metallic);
    fragAlbedoLm = vec4(albedoLinear, lmLuma);
    fragEmisGeom = vec4(emissiveLinear, isCharacter);
}
