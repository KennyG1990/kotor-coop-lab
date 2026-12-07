const int MAX_LIGHTS = 32;
const int NUM_SHADOW_LIGHT_SPACE = 6;
const int MAX_CONTACT_SHADOW_CAPSULES = 24;

struct Light {
    vec4 position;
    vec4 color;
    float multiplier;
    float radius;
    bool ambientOnly;
    int dynamicType;
};

struct ContactShadowCapsule {
    vec4 baseRadius;
    vec4 topStrength;
};

layout(std140) uniform Globals {
    mat4 uProjection;
    mat4 uProjectionInv;
    mat4 uView;
    mat4 uViewInv;
    vec4 uCameraPosition;
    vec4 uWorldAmbientColor;
    Light uLights[MAX_LIGHTS];
    vec4 uShadowLightPosition;
    vec4 uShadowCascadeFarPlanes;
    mat4 uShadowLightSpace[NUM_SHADOW_LIGHT_SPACE];
    vec4 uFogColor;
    float uClipNear;
    float uClipFar;
    int uNumLights;
    float uShadowStrength;
    float uShadowRadius;
    float uFogNear;
    float uFogFar;
    float uShadowSoftness;
    float uShadowNoiseFrame;
    float uLightClamp;
    vec4 uVolumeParams;
    vec4 uVolumeTint;
    vec4 uVolumeShadow;
    vec4 uParticleParams;
    vec4 uForceSight;
    vec4 uAtmosSunDir;
    vec4 uAtmosSunColor;
    vec4 uAtmosZenithColor;
    vec4 uAtmosHorizonColor;
    vec4 uAtmosShadowTint;
    vec4 uAtmosParams;
    vec4 uWeatherParams;
    vec4 uWeatherConfig;
    vec4 uContactShadowParams;
    ContactShadowCapsule uContactShadowCapsules[MAX_CONTACT_SHADOW_CAPSULES];
};
