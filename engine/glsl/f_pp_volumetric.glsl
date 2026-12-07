#include "u_globals.glsl"

#include "i_math.glsl"
#include "i_lighting.glsl"
#include "i_shadowmap.glsl"

// Volumetric light (design note graphics_preset), at half resolution: a
// ray march from the camera to the opaque surface (at most uVolumeParams.w
// metres) through a uniform medium lit by the scene lights and the sun.
// The shadow light's shadow map shadows the medium. Out: rgb in-scattered
// light, a transmittance.
//
// uVolumeParams: density (1/m), intensity, phase anisotropy g, max distance.
// uVolumeTint: medium colour (rgb), steps (w).
// uVolumeShadow: shadow type (0 none, 1 sun, 2 point), noise frame, ambient
// weight, unused.

uniform sampler2D sGBufDepth;
uniform sampler2DArray sShadowMap;
uniform samplerCube sShadowMapCube;

out vec4 fragColor;

const int MAX_VOLUME_LIGHTS = 8;

float phaseHG(float cosTheta, float g) {
    float g2 = g * g;
    return (1.0 - g2) / (4.0 * PI * pow(max(1.0 + g2 - 2.0 * g * cosTheta, 1e-4), 1.5));
}

float volJitter(vec2 p, float frame) {
    vec2 q = p + vec2(fract(frame * 0.75487766) * 64.0, fract(frame * 0.56984029) * 64.0);
    return fract(sin(dot(q, vec2(127.1, 311.7))) * 43758.5453123);
}

float dualPhaseHG(float cosTheta, float g) {
    return (0.72 * phaseHG(cosTheta, g) + 0.28 * phaseHG(cosTheta, 0.25)) * 4.0 * PI;
}

float shadowAt(vec3 worldPos, vec3 viewPos) {
    if (uVolumeShadow.x > 1.5) {
        vec3 fragToLight = worldPos - uShadowLightPosition.xyz;
        float closest = 2500.0 * texture(sShadowMapCube, fragToLight).r;
        return length(fragToLight) - 0.05 > closest ? 1.0 : 0.0;
    }
    if (uVolumeShadow.x > 0.5) {
        int cascade = NUM_SHADOW_CASCADES - 1;
        for (int i = 0; i < NUM_SHADOW_CASCADES; ++i) {
            if (abs(viewPos.z) < uShadowCascadeFarPlanes[i]) {
                cascade = i;
                break;
            }
        }
        vec4 ls = uShadowLightSpace[cascade] * vec4(worldPos, 1.0);
        vec3 p = 0.5 * (ls.xyz / ls.w) + 0.5;
        if (p.z > 1.0) {
            return 0.0;
        }
        return p.z - 0.001 > texture(sShadowMap, vec3(p.xy, cascade)).r ? 1.0 : 0.0;
    }
    return 0.0;
}

void main() {
    ivec2 fullCoord = ivec2(gl_FragCoord.xy) * 2;
    vec2 fullSize = vec2(textureSize(sGBufDepth, 0));
    vec2 uv = (vec2(fullCoord) + 1.0) / fullSize;
    float depth = texelFetch(sGBufDepth, min(fullCoord, ivec2(fullSize) - 1), 0).r;

    vec4 clip = vec4(uv * 2.0 - 1.0, depth * 2.0 - 1.0, 1.0);
    vec4 viewEnd = uProjectionInv * clip;
    viewEnd /= viewEnd.w;
    float surfaceDistance = length(viewEnd.xyz);
    vec3 viewDir = viewEnd.xyz / max(surfaceDistance, 1e-4);
    bool isSky = (depth >= 0.9995 || surfaceDistance > 160.0);
    float marchDistance = min(surfaceDistance, uVolumeParams.w);

    int steps = max(int(uVolumeTint.w), 1);
    float invSteps = 1.0 / float(steps);
    float jitter = volJitter(gl_FragCoord.xy, uVolumeShadow.y);
    vec3 cameraPos = uCameraPosition.xyz;
    vec3 worldDir = normalize((uViewInv * vec4(viewDir, 0.0)).xyz);

    int lightCount = min(uNumLights, MAX_VOLUME_LIGHTS);
    float density = uVolumeParams.x;
    bool outdoorAtmos = uAtmosParams.x > 0.5;
    vec3 sunDir = normalize(uAtmosSunDir.xyz);
    float sunCos = dot(worldDir, sunDir);
    float sunForward = smoothstep(0.10, 0.96, sunCos);
    float precipIntensity = clamp(uWeatherParams.x, 0.0, 1.0);
    float precipType = uWeatherConfig.x;
    float sunCloudTrans = 1.0 - clamp(uWeatherConfig.y, 0.0, 1.0) * 0.78;
    float lightningFlash = clamp(uWeatherParams.w, 0.0, 1.0);
    vec2 windDir = (dot(uWeatherConfig.zw, uWeatherConfig.zw) > 0.01) ? normalize(uWeatherConfig.zw) : normalize(vec2(0.76, -0.65));

    vec3 inscatter = vec3(0.0);
    float transmittance = 1.0;

    for (int s = 0; s < steps; ++s) {
        float u0 = (float(s) + jitter) * invSteps;
        float u1 = min(1.0, (float(s) + 1.0 + jitter) * invSteps);
        float t0 = u0 * u0 * marchDistance;
        float t1 = u1 * u1 * marchDistance;
        float dt = max(t1 - t0, 1e-4);
        float t = 0.5 * (t0 + t1);

        vec3 worldPos = cameraPos + worldDir * t;
        vec3 viewPos = viewDir * t;
        float heightFade = outdoorAtmos ? exp(-max(worldPos.z - cameraPos.z, 0.0) * 0.032) : 1.0;
        float dustWave = 1.0;
        if (outdoorAtmos && precipIntensity > 0.01 && precipType > 1.5 && precipType < 2.5) {
            vec2 flow = worldPos.xy * 0.14 - windDir * (uAtmosSunDir.w * 1.35);
            dustWave = 0.65 + 0.70 * (0.5 + 0.5 * sin(flow.x + sin(flow.y * 1.4)));
        }
        float localDensity = density * heightFade * dustWave * (isSky && outdoorAtmos ? 0.55 : 1.0);
        float stepTransmittance = exp(-localDensity * dt);

        if (outdoorAtmos) {
            float sunVis = 1.0;
            if (uVolumeShadow.x > 0.5 && uVolumeShadow.x < 1.5) {
                sunVis = 1.0 - shadowAt(worldPos, viewPos) * uShadowStrength;
            }
            float shaftPhase = min(dualPhaseHG(sunCos, uVolumeParams.z), 4.5);
            float shaftWeight = mix(0.24, 1.25, sunVis) * sunCloudTrans;
            vec3 sunShaft = uAtmosSunColor.rgb * (shaftWeight * shaftPhase * (isSky ? 0.18 : 0.24) * uAtmosParams.z * (isSky ? sunForward : (0.28 + 0.72 * sunForward)));

            vec3 aerial = vec3(0.0);
            if (!isSky) {
                float distFade = smoothstep(6.0, 28.0, t);
                float mieWarm = pow(max(sunCos, 0.0), 4.0);
                aerial = mix(uAtmosHorizonColor.rgb * 0.58, uAtmosSunColor.rgb * 0.52, mieWarm) * (0.42 * uAtmosParams.y * distFade);
            }
            if (precipIntensity > 0.01) {
                if (precipType > 1.5 && precipType < 2.5) {
                    aerial += vec3(0.88, 0.64, 0.36) * (0.28 * precipIntensity * dustWave * smoothstep(3.0, 22.0, t));
                } else if (precipType > 0.5 && precipType < 1.5) {
                    aerial += (vec3(0.32, 0.40, 0.54) * 0.10 + vec3(0.48, 0.64, 1.05) * (lightningFlash * 0.14)) * (precipIntensity * smoothstep(4.0, 26.0, t));
                }
            }

            vec3 scattered = (sunShaft + aerial) * uVolumeTint.rgb;
            inscatter += transmittance * scattered * (1.0 - stepTransmittance);
            if (!isSky) {
                transmittance *= mix(1.0, stepTransmittance, 0.28);
            }
        } else {
            vec3 light = uWorldAmbientColor.rgb * uVolumeShadow.z;
            for (int i = 0; i < lightCount; ++i) {
                if (uLights[i].ambientOnly) {
                    continue;
                }
                vec3 toLight;
                float attenuation;
                if (uLights[i].position.w == 0.0) {
                    toLight = normalize(uLights[i].position.xyz - worldPos);
                    attenuation = 1.0;
                } else {
                    vec3 d = uLights[i].position.xyz - worldPos;
                    float dist = length(d);
                    if (dist > uLights[i].radius) {
                        continue;
                    }
                    toLight = d / max(dist, 1e-4);
                    attenuation = lightAttenuationQuadratic(uLights[i], dist) * (1.0 - smoothstep(0.6 * uLights[i].radius, uLights[i].radius, dist));
                }
                float visibility = 1.0;
                bool isShadowLight = uVolumeShadow.x > 1.5
                                         ? distance(uLights[i].position.xyz, uShadowLightPosition.xyz) < 0.05
                                         : (uVolumeShadow.x > 0.5 && uLights[i].position.w == 0.0);
                if (isShadowLight) {
                    visibility = 1.0 - shadowAt(worldPos, viewPos) * uShadowStrength;
                }
                float phase = dualPhaseHG(dot(worldDir, toLight), uVolumeParams.z);
                light += uLights[i].color.rgb * uLights[i].multiplier * attenuation * visibility * phase;
            }
            vec3 scattered = light * uVolumeTint.rgb;
            inscatter += transmittance * scattered * (1.0 - stepTransmittance);
            transmittance *= stepTransmittance;
        }
    }

    vec3 outScatter = min(inscatter * uVolumeParams.y, vec3(outdoorAtmos && isSky ? 0.28 : 0.42));
    float outTrans = (outdoorAtmos && isSky) ? 1.0 : clamp(transmittance, 0.55, 1.0);
    fragColor = vec4(outScatter, outTrans);
}
