#include "u_globals.glsl"
#include "u_grass.glsl"

layout(location = 0) in vec3 aPosition;
layout(location = 2) in vec2 aUV1;

out vec4 fragPos;
out vec4 fragPosWorld;
out vec3 fragNormalWorld;
out vec2 fragUV1;
flat out int fragInstanceID;
out float fragWindGust;

void main() {
    vec3 clusterToCamera = uGrassClusters[gl_InstanceID].positionVariant.xyz - uCameraPosition.xyz;
    float A = asin(smoothstep(0.5 * uGrassRadius, uGrassRadius, length(clusterToCamera)));
    mat4 pitch = mat4(
        1.0, 0.0, 0.0, 0.0,
        0.0, cos(A), sin(A), 0.0,
        0.0, -sin(A), cos(A), 0.0,
        0.0, 0.0, 0.0, 1.0);

    mat4 M = pitch * uView;
    vec3 right = vec3(M[0][0], M[1][0], M[2][0]);
    vec3 up = vec3(M[0][1], M[1][1], M[2][1]);

    fragPos = vec4(aPosition, 1.0);
    fragPosWorld = vec4(uGrassClusters[gl_InstanceID].positionVariant.xyz +
                            right * aPosition.x * uGrassQuadSize.x +
                            up * aPosition.y * uGrassQuadSize.y,
                        1.0);
    fragWindGust = 0.0;
    if (uAtmosParams.x > 0.5 || uAtmosParams.w > 0.5) {
        vec3 clusterPos = uGrassClusters[gl_InstanceID].positionVariant.xyz;
        float tip = clamp(aPosition.y, 0.0, 1.0);
        float bend = tip * tip;
        vec2 rawWindDir = uWeatherConfig.zw;
        vec2 windDir = (dot(rawWindDir, rawWindDir) > 0.01) ? normalize(rawWindDir) : normalize(vec2(0.76, -0.65));
        float windScale = max(uWeatherParams.z, 1.0);
        float time = uAtmosSunDir.w;
        float speedScale = mix(1.0, 1.55, clamp(windScale - 1.0, 0.0, 1.5));
        float gustField = 0.55 + 0.45 * sin(dot(clusterPos.xy, windDir * 0.16) - time * 0.95 * speedScale + sin(clusterPos.x * 0.07 + time * 0.40));
        float primaryWave = sin(dot(clusterPos.xy, windDir * 0.42) - time * 2.25 * speedScale);
        float flutter = sin(time * 4.4 * speedScale + clusterPos.x * 3.1 + clusterPos.y * 2.7) * 0.22;
        float sway = ((primaryWave * 0.55 + 0.45) * gustField + flutter) * (0.18 * windScale) * uGrassQuadSize.y * bend;
        fragPosWorld.xy += windDir * sway;
        fragPosWorld.z -= abs(primaryWave) * gustField * (0.04 * windScale) * uGrassQuadSize.y * bend;
        fragWindGust = clamp(gustField * (0.5 + 0.5 * primaryWave), 0.0, 1.0) * tip;
    }

    gl_Position = uProjection * uView * fragPosWorld;

    fragNormalWorld = cross(right, up);
    fragUV1 = aUV1;
    fragInstanceID = gl_InstanceID;
}
