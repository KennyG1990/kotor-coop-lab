#include "u_globals.glsl"
#include "u_grass.glsl"
#include "u_locals.glsl"

#include "i_forcesight.glsl"
#include "i_hash.glsl"
#include "i_hashedalpha.glsl"
#include "i_math.glsl"
#include "i_shadowmap.glsl"
#include "i_sky.glsl"

uniform sampler2D sMainTex;
uniform sampler2D sLightmap;
uniform sampler2DArray sShadowMap;
uniform samplerCube sShadowMapCube;

in vec4 fragPos;
in vec4 fragPosWorld;
in vec3 fragNormalWorld;
in vec2 fragUV1;
flat in int fragInstanceID;
in float fragWindGust;

layout(location = 0) out vec4 fragColor;
layout(location = 1) out vec4 fragHilights;

void main() {
    vec2 uv = vec2(0.5) * fragUV1;
    uv.y += 0.5 * (int(uGrassClusters[fragInstanceID].positionVariant[3]) / 2);
    uv.x += 0.5 * (int(uGrassClusters[fragInstanceID].positionVariant[3]) % 2);

    vec4 mainTexSample = texture(sMainTex, uv);
    hashedAlphaTest(mainTexSample.a, fragPos.xyz);

    vec3 color = mainTexSample.rgb;
    if (isFeatureEnabled(FEATURE_LIGHTMAP)) {
        vec4 lightmapSample = texture(sLightmap, uGrassClusters[fragInstanceID].lightmapUV);
        color *= lightmapSample.rgb;
    }
    float shadow = 0.0;
    if (uShadowStrength > 0.0 && (uAtmosParams.x > 0.5 || uShadowSoftness > 0.0) && uForceSight.x <= 0.5) {
        vec3 eyePos = (uView * fragPosWorld).xyz;
        shadow = getShadow(eyePos, fragPosWorld.xyz, vec3(0.0, 0.0, 1.0), sShadowMap, sShadowMapCube);
    }
    if (uAtmosParams.x > 0.5 && uForceSight.x <= 0.5) {
        vec3 viewVec = fragPosWorld.xyz - uCameraPosition.xyz;
        float dist = length(viewVec);
        vec3 viewDir = viewVec / max(dist, 1e-4);
        vec3 sunDir = normalize(uAtmosSunDir.xyz);
        float sunCloudTrans = 1.0 - clamp(uWeatherConfig.y, 0.0, 1.0) * 0.78;
        float tipMask = smoothstep(-0.1, 0.8, fragPos.y);
        float backLight = pow(max(dot(viewDir, sunDir), 0.0), 4.0) * tipMask;
        vec3 sunNorm = uAtmosSunColor.rgb / max(max(uAtmosSunColor.r, max(uAtmosSunColor.g, uAtmosSunColor.b)), 1.0);
        vec3 grassHemi = skyEvalHemisphereIrradiance(
            vec3(0.0, 0.0, 1.0),
            sunDir,
            uAtmosZenithColor.rgb,
            uAtmosHorizonColor.rgb,
            uAtmosSunColor.rgb,
            uAtmosShadowTint.rgb,
            uWeatherParams,
            uWeatherConfig);
        color *= mix(clamp(grassHemi * 0.92, vec3(0.52), vec3(1.12)), sunNorm * 1.14, 0.55 * sunCloudTrans);
        color += color * sunNorm * (0.62 * sunCloudTrans * backLight + 0.24 * fragWindGust * sunCloudTrans) * (1.0 - shadow);
        vec3 grassShade = mix(vec3(0.30), clamp(grassHemi * 0.52, vec3(0.20), vec3(0.56)), 0.65);
        color *= mix(vec3(1.0), grassShade, shadow);
        float grassWet = clamp(uWeatherParams.y, 0.0, 1.0) * (1.0 - shadow * 0.75);
        if (grassWet > 0.01) {
            color *= mix(1.0, 0.76, grassWet);
            vec3 wetBladeTint = mix(uAtmosHorizonColor.rgb, vec3(0.65, 0.76, 0.90), 0.55);
            color += wetBladeTint * (grassWet * tipMask * (0.08 + 0.10 * fragWindGust + 0.14 * uWeatherParams.w));
        }
        vec3 grassFogCol = uAtmosHorizonColor.rgb;
        float grassHaze = skyEvalWeatherFog(
            fragPosWorld.xyz,
            uCameraPosition.xyz,
            dist,
            sunDir,
            uAtmosZenithColor.rgb,
            uAtmosHorizonColor.rgb,
            uAtmosSunColor.rgb,
            uAtmosShadowTint.rgb,
            uAtmosParams.y,
            uWeatherParams,
            uWeatherConfig,
            grassFogCol);
        color = mix(color, grassFogCol, grassHaze);
    } else if (shadow > 0.0) {
        color *= (1.0 - 0.65 * shadow);
    }
    if (uForceSight.x > 0.5) {
        color = forceSightGrey(color);
    }
    fragColor = vec4(color, 1.0);
    fragHilights = vec4(0.0);
}
