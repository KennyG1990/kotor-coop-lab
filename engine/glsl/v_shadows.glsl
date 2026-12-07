#include "u_bones.glsl"
#include "u_dangly.glsl"
#include "u_locals.glsl"

layout(location = 0) in vec3 aPosition;
layout(location = 7) in vec4 aBoneIndices;
layout(location = 8) in vec4 aBoneWeights;

void main() {
    vec4 P = vec4(aPosition, 1.0);
    if (isFeatureEnabled(FEATURE_SKIN)) {
        int i1 = clamp(int(aBoneIndices[0]), 0, MAX_BONES - 1);
        int i2 = clamp(int(aBoneIndices[1]), 0, MAX_BONES - 1);
        int i3 = clamp(int(aBoneIndices[2]), 0, MAX_BONES - 1);
        int i4 = clamp(int(aBoneIndices[3]), 0, MAX_BONES - 1);
        P =
            (uBones[i1] * P) * aBoneWeights[0] +
            (uBones[i2] * P) * aBoneWeights[1] +
            (uBones[i3] * P) * aBoneWeights[2] +
            (uBones[i4] * P) * aBoneWeights[3];
    } else if (isFeatureEnabled(FEATURE_DANGLY)) {
        P = uDanglyPositions[gl_VertexID];
    }
    gl_Position = uModel * P;
}
