#include "u_globals.glsl"

#include "i_fog.glsl"
#include "i_forcesight.glsl"
#include "i_gamma.glsl"

uniform sampler2D sMainTex;
uniform sampler2D sLightmap;      // Bound to Vulkan shared gbufAlbedoLm
uniform sampler2D sNormalMap;     // Bound to Vulkan shared gbufEmisGeom
uniform sampler2D sGBufSelfIllum; // Bound to Vulkan shared gbufPosRough

noperspective in vec2 fragUV1;

layout(location = 0) out vec4 fragColor;
layout(location = 1) out vec4 fragHilights;

void main() {
    vec4 rtSample = texture(sMainTex, fragUV1);
    vec4 posRough = texture(sGBufSelfIllum, fragUV1);

    vec3 linearColor = max(rtSample.rgb, vec3(0.0));
    if (posRough.w < -1.5) {
        // Rendered skybox backdrop passed through from Vulkan
    } else if (posRough.w < 0.0) {
        // Unfilled sky / background: fill with linear fog color when present
        linearColor = (uFogFar > uFogNear) ? gammaToLinear(max(uFogColor.rgb, vec3(0.0))) : vec3(0.0);
    } else {
        // Re-modulate denoised irradiance by full-resolution unblurred G-Buffer albedo + crisp emissive
        vec3 albedo = max(texture(sLightmap, fragUV1).rgb, vec3(0.0));
        vec3 emissive = max(texture(sNormalMap, fragUV1).rgb, vec3(0.0));
        vec3 demod = max(albedo, vec3(0.06));
        linearColor = max(rtSample.rgb, vec3(0.0)) * demod + emissive * 1.25;
        if (uFogFar > uFogNear) {
            float fog = getFog(posRough.xyz);
            vec3 fogLin = gammaToLinear(max(uFogColor.rgb, vec3(0.0)));
            linearColor = mix(linearColor, fogLin, fog);
        }
    }

    // Encode linear HDR into reone's display-encoded RGBA16F space (unclamped > 1.0)
    // so oitBlend, postBloom, and postToneMap operate in their expected color space.
    vec3 encColor = linearToGamma(max(linearColor, vec3(0.0)));
    if (uForceSight.x > 0.5) {
        encColor = forceSightGrey(encColor);
    }
    vec3 hilights = max(encColor - vec3(0.95), vec3(0.0));
    fragColor = vec4(encColor, 1.0);
    fragHilights = vec4(hilights, 1.0);
}
