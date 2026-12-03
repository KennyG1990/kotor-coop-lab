uniform sampler2D sMainTex;
uniform sampler2D sHilights;
uniform sampler2D sOITAccum;
uniform sampler2D sOITRevealage;

noperspective in vec2 fragUV1;

out vec4 fragColor;

vec3 sanitizeHDR(vec3 c) {
    return vec3(
        (isnan(c.r) || isinf(c.r)) ? 0.0 : clamp(c.r, 0.0, 60000.0),
        (isnan(c.g) || isinf(c.g)) ? 0.0 : clamp(c.g, 0.0, 60000.0),
        (isnan(c.b) || isinf(c.b)) ? 0.0 : clamp(c.b, 0.0, 60000.0));
}

void main() {
    vec4 mainTexSample = texture(sMainTex, fragUV1);
    vec4 hilightsSample = texture(sHilights, fragUV1);
    vec4 oitAccumSample = texture(sOITAccum, fragUV1);
    vec4 oitRevealageSample = texture(sOITRevealage, fragUV1);

    vec3 accumColor = sanitizeHDR(oitAccumSample.rgb);
    float accumWeight = (isnan(oitRevealageSample.r) || isinf(oitRevealageSample.r)) ? 0.0 : max(oitRevealageSample.r, 0.0);
    float revealage = (isnan(oitAccumSample.a) || isinf(oitAccumSample.a)) ? 1.0 : clamp(oitAccumSample.a, 0.0, 1.0);

    float alpha = 1.0 - revealage;
    vec3 baseColor = sanitizeHDR(mainTexSample.rgb) + sanitizeHDR(hilightsSample.rgb);
    vec3 color = alpha * (accumColor / max(0.0001, accumWeight)) + (1.0 - alpha) * baseColor;

    // Additive particle light (see f_oit_particles), over everything.
    vec2 glowGB = vec2(
        (isnan(oitRevealageSample.g) || isinf(oitRevealageSample.g)) ? 0.0 : clamp(oitRevealageSample.g, 0.0, 60000.0),
        (isnan(oitRevealageSample.b) || isinf(oitRevealageSample.b)) ? 0.0 : clamp(oitRevealageSample.b, 0.0, 60000.0));
    float revA = (isnan(oitRevealageSample.a) || isinf(oitRevealageSample.a)) ? 1.0 : clamp(oitRevealageSample.a, 1e-6, 1.0);
    vec3 glow4 = vec3(glowGB, -log(revA));
    color += pow(max(glow4, vec3(0.0)), vec3(0.25));
    color = sanitizeHDR(color);

    fragColor = vec4(color, alpha + mainTexSample.a);
}
