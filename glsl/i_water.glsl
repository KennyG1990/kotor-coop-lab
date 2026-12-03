// Shared animated water shading and wave perturbation (self-contained:
// Shaders::initShader does not deduplicate includes).

float waterHash(vec2 p) {
    p = fract(p * vec2(127.1, 311.7));
    p += dot(p, p + 34.23);
    return fract(p.x * p.y);
}

float waterNoise(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    float a = waterHash(i);
    float b = waterHash(i + vec2(1.0, 0.0));
    float c = waterHash(i + vec2(0.0, 1.0));
    float d = waterHash(i + vec2(1.0, 1.0));
    return mix(mix(a, b, f.x), mix(c, d, f.x), f.y);
}

float waterFbm3(vec2 p) {
    const mat2 rot = mat2(0.80, 0.60, -0.60, 0.80);
    float sum = 0.0;
    float amp = 0.54;
    for (int i = 0; i < 3; ++i) {
        sum += amp * waterNoise(p);
        p = rot * p * 2.04 + vec2(11.3, 5.7);
        amp *= 0.50;
    }
    return sum;
}

vec2 waterWaveTrainGrad(vec2 p, vec2 dir, float freq, float speed, float amp, float time) {
    float phase = dot(p, dir) * freq + time * speed;
    float s = sin(phase);
    float c = cos(phase);
    // Slightly sharpen wave crests via positive-half skew while staying smooth.
    float slope = c * (1.0 + 0.45 * s) * (amp * freq);
    return dir * slope;
}

vec2 waterWaveGradient(vec2 worldXY, float time, float dist) {
    vec2 grad = vec2(0.0);
    grad += waterWaveTrainGrad(worldXY, normalize(vec2(0.82, 0.57)), 0.52, 1.10, 0.085, time);
    grad += waterWaveTrainGrad(worldXY, normalize(vec2(-0.48, 0.88)), 0.90, 1.42, 0.060, time);
    grad += waterWaveTrainGrad(worldXY, normalize(vec2(0.31, -0.95)), 1.72, 2.00, 0.036, time);
    grad += waterWaveTrainGrad(worldXY, normalize(vec2(-0.89, -0.45)), 3.05, 2.60, 0.020, time);

    // Dual counter-scrolling capillary ripples via finite difference.
    const float eps = 0.12;
    vec2 p1 = worldXY * 1.15 + vec2(time * 0.42, time * 0.24);
    vec2 p2 = worldXY * 2.25 + vec2(-time * 0.50, time * 0.36);
    float n1c = waterNoise(p1);
    float n1x = waterNoise(p1 + vec2(eps, 0.0));
    float n1y = waterNoise(p1 + vec2(0.0, eps));
    float n2c = waterNoise(p2);
    float n2x = waterNoise(p2 + vec2(eps, 0.0));
    float n2y = waterNoise(p2 + vec2(0.0, eps));
    vec2 noiseGrad = ((vec2(n1x, n1y) - n1c) + (vec2(n2x, n2y) - n2c) * 0.65) / eps;
    grad += noiseGrad * 0.042;

    float atten = 1.0 / (1.0 + dist * 0.018);
    return grad * atten;
}

vec3 waterSampleSky(
    vec3 reflDir,
    vec3 sunDir,
    float time,
    vec3 zenithCol,
    vec3 horizonCol,
    vec3 sunCol,
    float twinSun,
    vec3 shadowTint,
    float cloudCov,
    float cloudDens) {
    float up = max(reflDir.z, 0.025);
    vec3 dir = normalize(vec3(reflDir.xy, up));
    float sunCos = dot(dir, sunDir);
    float sunDot = max(sunCos, 0.0);
    float sunSide = smoothstep(-0.45, 0.85, sunCos);
    vec3 sunNorm = sunCol / max(max(sunCol.r, max(sunCol.g, sunCol.b)), 1.0);

    // Match i_sky.glsl anti-magenta 3-band Rayleigh/Mie atmospheric transfer.
    float blueSky = smoothstep(1.15, 1.55, zenithCol.b / max(zenithCol.r, 0.02));
    vec3 clearMid = mix(zenithCol * vec3(1.15, 1.65, 1.48) + vec3(0.14, 0.25, 0.34), vec3(0.42, 0.62, 0.82), 0.32);
    vec3 alienMid = mix(zenithCol, horizonCol, 0.45) * 1.10;
    vec3 midCol = mix(alienMid, clearMid, blueSky);

    vec3 antiHorizon = mix(horizonCol * 0.72 + midCol * 0.34, horizonCol, 0.35);
    vec3 dirHorizon = mix(antiHorizon, horizonCol, sunSide);

    vec3 skyBase = mix(midCol, zenithCol, pow(clamp(up, 0.0, 1.0), 0.52));
    float horizonBand = exp(-up * 5.8);
    float lowerGlow = exp(-up * 2.1) * 0.42;
    vec3 sky = mix(skyBase, dirHorizon, clamp(horizonBand + lowerGlow * (0.45 + 0.55 * sunSide), 0.0, 1.0));

    float mieBand = pow(sunDot, 5.0) * (0.14 + 0.32 * exp(-up * 3.0)) * 0.34;
    sky += sunNorm * mieBand;

    if (cloudCov > 0.01) {
        vec2 wind = vec2(time * 0.042, time * 0.016);
        float shellT = (1.8 / (dir.z + 0.08));
        vec2 cloudUV = dir.xy * (shellT * 0.082) + wind;
        float n = waterFbm3(cloudUV * 1.6);
        float thresh = 0.70 - clamp(cloudCov, 0.04, 0.90) * 0.46;
        float cloudShape = smoothstep(thresh - 0.10, thresh + 0.18, n);
        float horizonFade = smoothstep(0.02, 0.14, dir.z);
        float cAlpha = cloudShape * horizonFade * clamp(cloudDens, 0.0, 1.0);
        vec3 cShadow = shadowTint * 0.78 + horizonCol * 0.16;
        vec3 cLit = mix(vec3(0.98, 0.96, 0.93), sunNorm * 1.08, 0.48);
        vec3 cloudCol = mix(cShadow, cLit, clamp(0.45 + 0.45 * sunDot, 0.0, 1.0));
        sky = mix(sky, cloudCol, cAlpha * 0.85);
    }

    float sunDisc = smoothstep(0.9985, 0.9996, sunDot);
    float sunCorona = pow(sunDot, 32.0) * 0.16 + pow(sunDot, 180.0) * 0.55;
    vec3 suns = sunCol * (sunCorona + sunDisc * 1.35);
    if (twinSun > 0.5) {
        vec3 sunUpRef = abs(sunDir.z) < 0.999 ? vec3(0.0, 0.0, 1.0) : vec3(1.0, 0.0, 0.0);
        vec3 sunRight = normalize(cross(sunDir, sunUpRef));
        vec3 sunUp = cross(sunRight, sunDir);
        vec3 sun2Dir = normalize(sunDir + sunRight * 0.115 - sunUp * 0.048);
        float s2Dot = max(dot(dir, sun2Dir), 0.0);
        float s2Disc = smoothstep(0.9989, 0.9997, s2Dot);
        float s2Corona = pow(s2Dot, 42.0) * 0.10 + pow(s2Dot, 220.0) * 0.42;
        suns += sunCol * vec3(1.0, 0.68, 0.38) * (s2Corona + s2Disc * 1.15);
    }
    return sky + suns;
}

vec3 waterSampleSkyWeather(
    vec3 reflDir,
    vec3 sunDir,
    float time,
    vec3 zenithCol,
    vec3 horizonCol,
    vec3 sunCol,
    float twinSun,
    vec3 shadowTint,
    float cloudCov,
    float cloudDens,
    vec4 weatherConfig,
    float lightningFlash) {
    float overcast = clamp(weatherConfig.y, 0.0, 1.0);
    vec2 windDir = (dot(weatherConfig.zw, weatherConfig.zw) > 0.01) ? normalize(weatherConfig.zw) : normalize(vec2(0.76, -0.65));
    vec3 effZenith = mix(zenithCol, mix(zenithCol * 0.50, vec3(0.15, 0.19, 0.26), 0.65), overcast);
    vec3 effHorizon = mix(horizonCol, mix(horizonCol * 0.56, vec3(0.30, 0.35, 0.42), 0.60), overcast * 0.85);

    float up = max(reflDir.z, 0.025);
    vec3 dir = normalize(vec3(reflDir.xy, up));
    float sunCos = dot(dir, sunDir);
    float sunDot = max(sunCos, 0.0);
    float sunSide = smoothstep(-0.45, 0.85, sunCos);
    vec3 sunNorm = sunCol / max(max(sunCol.r, max(sunCol.g, sunCol.b)), 1.0);

    float blueSky = smoothstep(1.15, 1.55, effZenith.b / max(effZenith.r, 0.02));
    vec3 clearMid = mix(effZenith * vec3(1.15, 1.65, 1.48) + vec3(0.14, 0.25, 0.34), vec3(0.42, 0.62, 0.82), 0.32);
    vec3 alienMid = mix(effZenith, effHorizon, 0.45) * 1.10;
    vec3 midCol = mix(alienMid, clearMid, blueSky);

    vec3 antiHorizon = mix(effHorizon * 0.72 + midCol * 0.34, effHorizon, 0.35);
    vec3 dirHorizon = mix(antiHorizon, effHorizon, sunSide);

    vec3 skyBase = mix(midCol, effZenith, pow(clamp(up, 0.0, 1.0), 0.52));
    float horizonBand = exp(-up * 5.8);
    float lowerGlow = exp(-up * 2.1) * 0.42;
    vec3 sky = mix(skyBase, dirHorizon, clamp(horizonBand + lowerGlow * (0.45 + 0.55 * sunSide), 0.0, 1.0));

    float mieBand = pow(sunDot, 5.0) * (0.14 + 0.32 * exp(-up * 3.0)) * 0.34 * mix(1.0, 0.22, overcast);
    sky += sunNorm * mieBand;

    if (cloudCov > 0.01) {
        vec2 wind = windDir * (time * 0.048);
        float shellT = (1.8 / (dir.z + 0.08));
        vec2 cloudUV = dir.xy * (shellT * 0.082) - wind;
        float n = waterFbm3(cloudUV * 1.6);
        float thresh = 0.70 - clamp(cloudCov, 0.04, 0.90) * 0.46;
        float cloudShape = smoothstep(thresh - 0.10, thresh + 0.18, n);
        float horizonFade = smoothstep(0.02, 0.14, dir.z);
        float cAlpha = cloudShape * horizonFade * clamp(cloudDens, 0.0, 1.0);
        vec3 cShadow = mix(shadowTint * 0.78 + effHorizon * 0.16, vec3(0.14, 0.17, 0.23), overcast * 0.75);
        vec3 cLit = mix(mix(vec3(0.98, 0.96, 0.93), sunNorm * 1.08, 0.48), vec3(0.32, 0.37, 0.46), overcast * 0.70);
        vec3 cloudCol = mix(cShadow, cLit, clamp(0.45 + 0.45 * sunDot, 0.0, 1.0));
        sky = mix(sky, cloudCol, cAlpha * 0.88);
    }

    float sunDisc = smoothstep(0.9985, 0.9996, sunDot);
    float sunCorona = pow(sunDot, 32.0) * 0.16 + pow(sunDot, 180.0) * 0.55;
    vec3 suns = sunCol * (sunCorona + sunDisc * 1.35) * mix(1.0, 0.12, overcast);
    if (twinSun > 0.5) {
        vec3 sunUpRef = abs(sunDir.z) < 0.999 ? vec3(0.0, 0.0, 1.0) : vec3(1.0, 0.0, 0.0);
        vec3 sunRight = normalize(cross(sunDir, sunUpRef));
        vec3 sunUp = cross(sunRight, sunDir);
        vec3 sun2Dir = normalize(sunDir + sunRight * 0.115 - sunUp * 0.048);
        float s2Dot = max(dot(dir, sun2Dir), 0.0);
        float s2Disc = smoothstep(0.9989, 0.9997, s2Dot);
        float s2Corona = pow(s2Dot, 42.0) * 0.10 + pow(s2Dot, 220.0) * 0.42;
        suns += sunCol * vec3(1.0, 0.68, 0.38) * (s2Corona + s2Disc * 1.15) * mix(1.0, 0.12, overcast);
    }
    if (lightningFlash > 0.005) {
        sky += vec3(0.28, 0.38, 0.70) * (lightningFlash * 0.18 * smoothstep(0.0, 0.5, dir.z));
    }
    return sky + suns;
}

vec3 waterSunSpecular(vec3 N, vec3 V, vec3 sunDir, vec3 sunCol, float twinSun, float dist) {
    vec3 H1 = normalize(sunDir + V);
    float ndh1 = max(dot(N, H1), 0.0);
    float glitter1 = pow(ndh1, 320.0) * 1.35 + pow(ndh1, 38.0) * 0.26;
    vec3 spec = sunCol * glitter1;

    if (twinSun > 0.5) {
        vec3 sunUpRef = abs(sunDir.z) < 0.999 ? vec3(0.0, 0.0, 1.0) : vec3(1.0, 0.0, 0.0);
        vec3 sunRight = normalize(cross(sunDir, sunUpRef));
        vec3 sunUp = cross(sunRight, sunDir);
        vec3 sun2Dir = normalize(sunDir + sunRight * 0.115 - sunUp * 0.048);
        vec3 H2 = normalize(sun2Dir + V);
        float ndh2 = max(dot(N, H2), 0.0);
        float glitter2 = pow(ndh2, 340.0) * 1.05 + pow(ndh2, 42.0) * 0.18;
        spec += sunCol * vec3(1.0, 0.68, 0.38) * glitter2;
    }

    float distFade = 1.0 / (1.0 + dist * 0.008);
    return min(spec * distFade, vec3(1.55));
}

vec2 waterRainRipples(vec2 worldXY, float time, float dist, float rainIntensity) {
    if (rainIntensity <= 0.01 || dist > 28.0) {
        return vec2(0.0);
    }
    float fade = rainIntensity * smoothstep(28.0, 4.0, dist);
    vec2 g = vec2(0.0);
    for (int layer = 0; layer < 2; ++layer) {
        float scale = (layer == 0) ? 3.2 : 4.7;
        vec2 uv = worldXY * scale + ((layer == 0) ? vec2(0.0) : vec2(11.3, 7.1));
        vec2 cell = floor(uv);
        vec2 f = fract(uv);
        float seed = waterHash(cell);
        float seed2 = waterHash(cell + vec2(3.1, 5.7));
        float phase = fract(time * (1.35 + seed * 0.5) + seed * 17.3);
        vec2 dropPos = vec2(0.25) + 0.5 * vec2(seed, seed2);
        vec2 d = f - dropPos;
        float r = length(d) + 1e-4;
        float ring = sin(r * 26.0 - phase * 18.0) * exp(-r * 5.5) * (1.0 - phase) * smoothstep(0.02, 0.14, phase);
        g += (d / r) * (ring * 0.42);
    }
    return g * fade;
}

float waterCausticPattern(vec2 worldXY, vec2 waveGrad, float time) {
    vec2 p1 = worldXY * 1.45 + waveGrad * 3.2 + vec2(time * 0.42, -time * 0.30);
    vec2 p2 = worldXY * 2.15 - waveGrad * 2.6 + vec2(-time * 0.34, time * 0.48);
    float c1 = 1.0 - abs(waterNoise(p1) * 2.0 - 1.0);
    float c2 = 1.0 - abs(waterNoise(p2) * 2.0 - 1.0);
    return pow(clamp(c1 * c2 * 1.65, 0.0, 1.0), 2.2);
}

vec3 waterShadeSurface(
    vec3 worldPos,
    vec3 viewDir,
    float dist,
    vec3 baseColor,
    vec3 envSample,
    float time,
    bool outdoorAtmos,
    vec3 sunDir,
    vec3 sunCol,
    vec3 zenithCol,
    vec3 horizonCol,
    vec3 shadowTint,
    float cloudCov,
    float cloudDens,
    float twinSun,
    float rainIntensity,
    vec4 weatherConfig,
    float lightningFlash,
    out float outFresnel) {
    vec2 grad = waterWaveGradient(worldPos.xy, time, dist) * mix(1.0, 1.38, clamp(rainIntensity, 0.0, 1.0));
    grad += waterRainRipples(worldPos.xy, time, dist, rainIntensity);
    vec3 waterN = normalize(vec3(-grad.x, -grad.y, 1.0));
    float NdotV = max(dot(waterN, viewDir), 0.001);
    outFresnel = clamp(0.04 + 0.96 * pow(clamp(1.0 - NdotV, 0.0, 1.0), 4.0), 0.04, 0.96);

    if (!outdoorAtmos) {
        vec3 indoorBody = clamp(baseColor, 0.0, 1.0) * 0.75 + vec3(0.01, 0.03, 0.04);
        vec3 indoorRefl = envSample * (0.65 + 0.35 * outFresnel);
        return mix(indoorBody, indoorRefl, clamp(outFresnel * 0.65, 0.12, 0.72));
    }

    float overcast = clamp(weatherConfig.y, 0.0, 1.0);
    vec3 effHorizon = mix(horizonCol, mix(horizonCol * 0.56, vec3(0.30, 0.35, 0.42), 0.60), overcast * 0.85);
    float caustic = waterCausticPattern(worldPos.xy, grad, time);
    vec3 deepBody = mix(vec3(0.012, 0.088, 0.175), zenithCol * 0.40 + vec3(0.01, 0.08, 0.14), 0.50);
    deepBody = mix(deepBody, vec3(0.02, 0.055, 0.085), overcast * 0.50);
    vec3 clearTurquoise = mix(vec3(0.04, 0.36, 0.42), effHorizon * 0.40 + vec3(0.02, 0.28, 0.32), 0.32);
    vec3 stormShallow = mix(vec3(0.05, 0.14, 0.17), effHorizon * 0.35, 0.45);
    vec3 shallowTint = mix(clearTurquoise, stormShallow, overcast * 0.72);
    vec3 waterBody = mix(deepBody, clamp(baseColor, 0.0, 1.0) * 0.70 + shallowTint * (0.34 + 0.26 * caustic), 0.52);

    // Rich shallow turquoise absorption, refracted sunlight caustics, and two-band shoreline surf foam.
    float baseBright = max(baseColor.r, max(baseColor.g, baseColor.b));
    float shallowBand = smoothstep(0.18, 0.86, baseBright);
    float shallowSurf = smoothstep(0.28, 0.92, baseBright);
    vec3 sunNorm = sunCol / max(max(sunCol.r, max(sunCol.g, sunCol.b)), 1.0);
    vec3 refrCaustic = sunNorm * (caustic * shallowBand * 0.42 * (1.0 - overcast * 0.72));
    vec3 shallowTransmitted = mix(clamp(baseColor, 0.0, 1.0) * 0.82 + shallowTint * 0.24, shallowTint * 0.95 + clamp(baseColor, 0.0, 1.0) * 0.38, 0.46) + refrCaustic;
    waterBody = mix(waterBody, shallowTransmitted, shallowBand * 0.62);
    float surfNoise = waterNoise(worldPos.xy * 1.05 + grad * 3.0 + vec2(time * 0.45, -time * 0.35));
    float swellOuter = 0.5 + 0.5 * sin(baseBright * 18.0 - time * 2.1 + caustic * 3.8);
    float swellInner = 0.5 + 0.5 * sin(baseBright * 28.0 - time * 2.9 + surfNoise * 4.4);
    float foamOuter = smoothstep(0.56, 0.88, surfNoise * 0.62 + swellOuter * 0.42) * shallowSurf * 0.24;
    float foamSwash = smoothstep(0.62, 0.92, surfNoise * 0.52 + swellInner * 0.52) * smoothstep(0.55, 0.95, baseBright) * 0.34;
    float totalFoam = clamp(foamOuter + foamSwash, 0.0, 0.48);
    vec3 foamCol = mix(vec3(0.92, 0.97, 0.99), effHorizon * 0.65 + vec3(0.42), overcast * 0.55);
    waterBody = mix(waterBody, foamCol, totalFoam);
    outFresnel = mix(outFresnel, outFresnel * 0.66, shallowBand * 0.55);

    float sss = pow(max(dot(-viewDir, sunDir), 0.0), 3.0) * clamp(length(grad) * 2.6, 0.0, 1.0);
    waterBody += mix(vec3(0.05, 0.38, 0.38), sunCol * 0.24, 0.28) * (sss * 0.52 * mix(1.0, 0.26, overcast));

    vec3 R = reflect(-viewDir, waterN);
    vec3 skyRefl = waterSampleSkyWeather(R, sunDir, time, zenithCol, horizonCol, sunCol, twinSun, shadowTint, cloudCov, cloudDens, weatherConfig, lightningFlash);
    float envMag = max(envSample.r, max(envSample.g, envSample.b));
    if (envMag > 0.001) {
        skyRefl = mix(skyRefl, envSample, 0.14);
    }

    vec3 spec = waterSunSpecular(waterN, viewDir, sunDir, sunCol, twinSun, dist) * (1.0 - overcast * 0.84);
    vec3 col = mix(waterBody, skyRefl, clamp(outFresnel * 0.90, 0.08, 0.92)) + spec;

    float farMelt = smoothstep(75.0, 300.0, dist);
    col = mix(col, mix(effHorizon, skyRefl, 0.60), farMelt * 0.62);
    return col;
}

vec3 waterShadeSurface(
    vec3 worldPos,
    vec3 viewDir,
    float dist,
    vec3 baseColor,
    vec3 envSample,
    float time,
    bool outdoorAtmos,
    vec3 sunDir,
    vec3 sunCol,
    vec3 zenithCol,
    vec3 horizonCol,
    vec3 shadowTint,
    float cloudCov,
    float cloudDens,
    float twinSun,
    float rainIntensity,
    out float outFresnel) {
    return waterShadeSurface(
        worldPos, viewDir, dist, baseColor, envSample, time, outdoorAtmos,
        sunDir, sunCol, zenithCol, horizonCol, shadowTint, cloudCov, cloudDens, twinSun,
        rainIntensity, vec4(0.0, 0.0, 0.76, -0.65), 0.0, outFresnel);
}

vec3 waterShadeSurface(
    vec3 worldPos,
    vec3 viewDir,
    float dist,
    vec3 baseColor,
    vec3 envSample,
    float time,
    bool outdoorAtmos,
    vec3 sunDir,
    vec3 sunCol,
    vec3 zenithCol,
    vec3 horizonCol,
    vec3 shadowTint,
    float cloudCov,
    float cloudDens,
    float twinSun,
    out float outFresnel) {
    return waterShadeSurface(
        worldPos, viewDir, dist, baseColor, envSample, time, outdoorAtmos,
        sunDir, sunCol, zenithCol, horizonCol, shadowTint, cloudCov, cloudDens, twinSun, 0.0, outFresnel);
}

vec4 waterShoreFoam(vec2 worldXY, float waterDepth, float time, vec3 sunNorm, bool outdoorAtmos) {
    float band = (1.0 - smoothstep(0.05, 0.55, waterDepth)) * smoothstep(0.0, 0.05, waterDepth);
    float n1 = waterNoise(worldXY * 2.8 + vec2(time * 0.35, -time * 0.25));
    float n2 = waterNoise(worldXY * 6.4 - vec2(time * 0.48, time * 0.32));
    float ripple = 0.5 + 0.5 * sin(waterDepth * 14.0 - time * 2.4 + n1 * 4.5);
    float lacy = smoothstep(0.46, 0.84, n1 * 0.52 + n2 * 0.28 + ripple * 0.28);
    float alpha = band * lacy * 0.58;
    vec3 foamCol = outdoorAtmos ? mix(vec3(0.84, 0.90, 0.92), sunNorm * 1.02, 0.35) : vec3(0.52, 0.60, 0.66);
    return vec4(foamCol, alpha);
}

vec3 waterShadeWaterfall(vec3 worldPos, vec3 baseColor, vec3 sunNorm, bool outdoorAtmos, float time) {
    vec2 flowUV = vec2(worldPos.x * 2.2 + worldPos.y * 2.2, worldPos.z * 1.1 + time * 4.2);
    float streak1 = waterNoise(flowUV);
    float streak2 = waterNoise(flowUV * 2.4 + vec2(3.1, time * 3.1));
    float foam = smoothstep(0.42, 0.92, streak1 * 0.65 + streak2 * 0.35);
    vec3 foamCol = outdoorAtmos ? mix(vec3(0.74, 0.88, 0.94), sunNorm * 0.96, 0.25) : vec3(0.55, 0.66, 0.72);
    return mix(baseColor, foamCol, foam * 0.55);
}
