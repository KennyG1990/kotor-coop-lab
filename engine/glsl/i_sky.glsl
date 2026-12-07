// Self-contained physical atmospheric sky dome & 3D volumetric raymarched clouds
// (+Z up world space, units in km). Self-contained with zero nested includes so
// Shaders::initShader cleanly compiles every dependent fragment shader.

const float SKY_PI = 3.14159265;
const float SKY_PLANET_R = 6371.0;
const float SKY_CLOUD_BASE = 2.0;
const float SKY_CLOUD_TOP = 3.6;
const float SKY_CIRRUS_ALT = 10.5;

float skyShellDist(float dz, float altKm) {
    float b = SKY_PLANET_R * dz;
    float c = altKm * (2.0 * SKY_PLANET_R + altKm);
    return sqrt(max(b * b + c, 0.0)) - b;
}

float skyAltitudeAt(float dz, float t) {
    float num = t * t + 2.0 * SKY_PLANET_R * dz * t;
    return num / (sqrt(max(SKY_PLANET_R * SKY_PLANET_R + num, 1.0)) + SKY_PLANET_R);
}

float skyIGN(vec2 fragXY, float temporalFrame) {
    vec2 p = fragXY + vec2(fract(temporalFrame * 0.75487766) * 37.0, fract(temporalFrame * 0.56984029) * 37.0);
    return fract(52.9829189 * fract(dot(p, vec2(0.06711056, 0.00583715))));
}

float skyPhaseHG(float cosTheta, float g) {
    float g2 = g * g;
    return (1.0 - g2) / (4.0 * SKY_PI * pow(max(1.0 + g2 - 2.0 * g * cosTheta, 1e-4), 1.5));
}

float skyHash21(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * 0.1031);
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.x + p3.y) * p3.z);
}

float skyHash31(vec3 p) {
    p = fract(p * 0.1031);
    p += dot(p, p.zyx + 31.32);
    return fract((p.x + p.y) * p.z);
}

vec3 skyHash33(vec3 p) {
    p = fract(p * vec3(0.1031, 0.1030, 0.0973));
    p += dot(p, p.yxz + 33.33);
    return fract((p.xxy + p.yxx) * p.zyx);
}

float skyNoise2D(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    float a = skyHash21(i);
    float b = skyHash21(i + vec2(1.0, 0.0));
    float c = skyHash21(i + vec2(0.0, 1.0));
    float d = skyHash21(i + vec2(1.0, 1.0));
    return mix(mix(a, b, f.x), mix(c, d, f.x), f.y);
}

float skyFbm2D(vec2 p) {
    const mat2 rot = mat2(0.80, 0.60, -0.60, 0.80);
    float sum = 0.0;
    float amp = 0.54;
    for (int i = 0; i < 3; ++i) {
        sum += amp * skyNoise2D(p);
        p = rot * p * 2.04 + vec2(13.7, 7.3);
        amp *= 0.50;
    }
    return sum;
}

float skyNoise3D(vec3 p) {
    vec3 i = floor(p);
    vec3 f = fract(p);
    f = f * f * (3.0 - 2.0 * f);

    float n000 = skyHash31(i);
    float n100 = skyHash31(i + vec3(1.0, 0.0, 0.0));
    float n010 = skyHash31(i + vec3(0.0, 1.0, 0.0));
    float n110 = skyHash31(i + vec3(1.0, 1.0, 0.0));
    float n001 = skyHash31(i + vec3(0.0, 0.0, 1.0));
    float n101 = skyHash31(i + vec3(1.0, 0.0, 1.0));
    float n011 = skyHash31(i + vec3(0.0, 1.0, 1.0));
    float n111 = skyHash31(i + vec3(1.0, 1.0, 1.0));

    float nx00 = mix(n000, n100, f.x);
    float nx10 = mix(n010, n110, f.x);
    float nx01 = mix(n001, n101, f.x);
    float nx11 = mix(n011, n111, f.x);
    float nxy0 = mix(nx00, nx10, f.y);
    float nxy1 = mix(nx01, nx11, f.y);
    return mix(nxy0, nxy1, f.z);
}

float skyFbm3D(vec3 p) {
    float sum = 0.0;
    float amp = 0.54;
    for (int i = 0; i < 3; ++i) {
        sum += amp * skyNoise3D(p);
        p = p * 2.07 + vec3(17.1, 31.7, 11.3);
        amp *= 0.50;
    }
    return sum;
}

// 2x2x2 Worley billboard noise: jitter kept inside [0.24, 0.76] around floor(p - 0.5)
// guarantees continuity across lattice boundaries while forming rounded cumulus domes.
float skyWorley3D(vec3 p) {
    vec3 base = floor(p - 0.5);
    float minD2 = 4.0;
    for (int z = 0; z <= 1; ++z) {
        for (int y = 0; y <= 1; ++y) {
            for (int x = 0; x <= 1; ++x) {
                vec3 cell = base + vec3(float(x), float(y), float(z));
                vec3 pt = cell + mix(vec3(0.18), vec3(0.82), skyHash33(cell));
                vec3 d = pt - p;
                minD2 = min(minD2, dot(d, d));
            }
        }
    }
    return 1.0 - smoothstep(0.0, 1.05, sqrt(minD2));
}

vec3 skyHighlightShoulder(vec3 c, float knee) {
    float peak = max(c.r, max(c.g, c.b));
    if (peak <= knee) {
        return c;
    }
    float excess = peak - knee;
    float compressed = knee + (excess / (1.0 + excess * 1.45)) * 0.56;
    return c * (compressed / max(peak, 1e-4));
}

vec3 skyEvalAtmosphere(
    vec3 skyDir,
    vec3 sunDir,
    vec3 zenithCol,
    vec3 horizonCol,
    vec3 sunCol,
    vec3 shadowTint) {
    float up = max(skyDir.z, 0.0);
    float sunCos = dot(skyDir, sunDir);
    float sunDot = max(sunCos, 0.0);
    float sunSide = smoothstep(-0.45, 0.85, sunCos);
    vec3 sunNorm = sunCol / max(max(sunCol.r, max(sunCol.g, sunCol.b)), 1.0);

    // Prevent raw blue->orange linear RGB interpolation from turning the mid-sky purple.
    float blueSky = smoothstep(1.15, 1.55, zenithCol.b / max(zenithCol.r, 0.02));
    vec3 clearMid = mix(zenithCol * vec3(1.15, 1.65, 1.48) + vec3(0.14, 0.25, 0.34), vec3(0.42, 0.62, 0.82), 0.32);
    vec3 alienMid = mix(zenithCol, horizonCol, 0.45) * 1.10;
    vec3 midCol = mix(alienMid, clearMid, blueSky);

    vec3 antiHorizon = mix(horizonCol * 0.72 + midCol * 0.34, horizonCol, 0.35);
    vec3 dirHorizon = mix(antiHorizon, horizonCol, sunSide);

    float zenithMix = pow(clamp(up, 0.0, 1.0), 0.52);
    vec3 skyBase = mix(midCol, zenithCol, zenithMix);

    float horizonBand = exp(-up * 5.8);
    float lowerGlow = exp(-up * 2.1) * 0.42;
    vec3 sky = mix(skyBase, dirHorizon, clamp(horizonBand + lowerGlow * (0.45 + 0.55 * sunSide), 0.0, 1.0));

    float mieBroad = skyPhaseHG(sunCos, 0.56) * (0.042 + 0.095 * horizonBand);
    float mieTight = min(skyPhaseHG(sunCos, 0.85), 1.35) * (0.030 + 0.072 * exp(-up * 3.5)) * 0.12;
    sky += sunNorm * (mieBroad + mieTight) * (0.36 + 0.44 * pow(sunDot, 1.8));
    sky = skyHighlightShoulder(sky, 0.84);

    if (skyDir.z < 0.0) {
        vec3 groundRim = shadowTint * 0.45 + dirHorizon * 0.45;
        sky = mix(sky, groundRim, smoothstep(0.0, -0.18, skyDir.z));
    }
    return sky;
}

vec2 skyWeather(vec2 advXY, float coverage) {
    vec2 p = advXY * 0.36;
    vec2 warp = vec2(
        skyNoise2D(p * 0.62 + vec2(3.7, 9.1)),
        skyNoise2D(p * 0.62 + vec2(11.4, 2.3))
    ) - 0.5;
    vec2 pw = p + warp * 0.72;
    float n1 = skyNoise2D(pw);
    float n2 = skyNoise2D(pw * 2.15 - vec2(4.2, 7.6));
    float n3 = skyNoise2D(pw * 4.60 + vec2(8.3, 1.9));
    float field = n1 * 0.54 + n2 * 0.30 + n3 * 0.16;

    float covShift = clamp(coverage, 0.04, 0.92);
    float thresh = 0.71 - covShift * 0.34;
    float localCov = smoothstep(thresh - 0.08, thresh + 0.16, field);
    float topFrac = mix(0.32, 1.0, smoothstep(thresh - 0.02, thresh + 0.26, field));
    return vec2(localCov, topFrac);
}

float skyCloudDensity(vec3 advP, float hFrac, vec2 weather, float churn, float distKm) {
    if (weather.x <= 0.01 || hFrac <= 0.001 || hFrac >= weather.y) {
        return 0.0;
    }
    float heightGrad = smoothstep(0.0, 0.16, hFrac) * smoothstep(weather.y, weather.y * 0.28, hFrac);

    // Fast 2D horizontal domain warp eliminates cubic Voronoi cobblestone patterns at half the cost.
    vec2 w2d = vec2(
        skyNoise2D(advP.xy * 0.90 + vec2(churn * 0.18, -churn * 0.12)),
        skyNoise2D(advP.xy * 0.90 + vec2(9.2, 2.8) - vec2(churn * 0.14, churn * 0.08))
    ) - 0.5;
    vec3 q = advP + vec3(w2d * 0.65, 0.0);

    float macroFbm = skyFbm3D(q * 1.18 + vec3(0.0, 0.0, churn * 0.22));
    float worleyGate = smoothstep(30.0, 13.0, distKm);
    float worleyBillow = (worleyGate > 0.02) ? skyWorley3D(q * 1.68 + vec3(0.0, 0.0, churn * 0.32)) : macroFbm;
    // Smooth condensation cloud bases; crisp billowing Worley+FBM turrets build higher up.
    float billowWeight = mix(0.20, 0.54, smoothstep(0.10, 0.55, hFrac)) * worleyGate;
    float baseShape = mix(macroFbm, worleyBillow, billowWeight);
    float baseCloud = clamp(weather.x * heightGrad * (0.44 + 0.84 * baseShape) - 0.14, 0.0, 1.0);
    if (baseCloud <= 0.005) {
        return 0.0;
    }

    float lodMid = smoothstep(48.0, 14.0, distKm);
    float lodNear = smoothstep(32.0, 6.0, distKm);
    float e1 = 1.0 - abs(skyNoise3D(q * 2.8 - vec3(churn * 0.25, -churn * 0.15, hFrac * 0.7)) * 2.0 - 1.0);
    float e2 = 0.5;
    if (lodMid > 0.05) {
        float r2 = 1.0 - abs(skyNoise3D(q * 6.2 + vec3(churn * 0.35, 0.4, hFrac * 0.3)) * 2.0 - 1.0);
        e2 = mix(0.5, r2, lodMid);
    }
    float e3 = 0.5;
    if (lodNear > 0.05) {
        float r3 = 1.0 - abs(skyNoise3D(q * 13.0 - vec3(churn * 0.45, 0.2, hFrac * 1.3)) * 2.0 - 1.0);
        e3 = mix(0.5, r3, lodNear);
    }
    // Stretch multi-octave ridged detail across [0..1] so cauliflower tufts carve crisply
    // while soft outer boundary extinction prevents concentric shell banding.
    float rawDetail = e1 * 0.48 + e2 * 0.32 + e3 * 0.20;
    float detail = smoothstep(0.20, 0.88, rawDetail);
    float edgeErode = mix(0.80, 0.22, smoothstep(0.0, 0.72, baseCloud)) * mix(0.80, 1.14, smoothstep(0.06, 0.52, hFrac));
    float erode = detail * edgeErode;
    float remapped = clamp((baseCloud - erode) / max(1.0 - erode, 0.20), 0.0, 1.0);
    if (remapped <= 0.001) {
        return 0.0;
    }
    return clamp(pow(remapped, 1.18) * 1.18, 0.0, 1.0);
}

float skyCloudDensityFast(vec3 advSp, float hFrac, vec2 weather, float churn) {
    if (weather.x <= 0.01 || hFrac <= 0.001 || hFrac >= weather.y) {
        return 0.0;
    }
    float heightGrad = smoothstep(0.0, 0.16, hFrac) * smoothstep(weather.y, weather.y * 0.28, hFrac);
    float macro2D = skyNoise2D(advSp.xy * 0.72);
    float detail3D = skyNoise3D(advSp * 1.95 - vec3(0.0, 0.0, 0.25 + churn * 0.20));
    float approxPuff = macro2D * 0.52 + detail3D * 0.48;
    return clamp(weather.x * heightGrad * (0.40 + 0.80 * approxPuff) - 0.15, 0.0, 1.0);
}

void skyAccumulateCloudStep(
    vec3 advP,
    vec3 pKm,
    float hFrac,
    float dens,
    float t,
    float dt,
    vec3 sunDir,
    vec3 sunCol,
    vec3 ambBot,
    vec3 ambTop,
    float cloudCov,
    float densityScale,
    float churn,
    float phaseGain,
    float overcast,
    float lightningFlash,
    vec2 boltXY0,
    vec2 boltXY1,
    vec2 boltXY2,
    inout vec3 accumLight,
    inout float transmittance,
    inout float weightedT) {
    vec3 sp1 = advP + sunDir * 0.24;
    float sAlt1 = clamp(hFrac + (sunDir.z * 0.24) / (SKY_CLOUD_TOP - SKY_CLOUD_BASE), 0.0, 1.0);
    float sd1 = skyCloudDensityFast(sp1, sAlt1, skyWeather(sp1.xy, cloudCov), churn) * densityScale;

    float sd2 = sd1;
    if (transmittance >= 0.28) {
        vec3 sp2 = advP + sunDir * 0.88;
        float sAlt2 = clamp(hFrac + (sunDir.z * 0.88) / (SKY_CLOUD_TOP - SKY_CLOUD_BASE), 0.0, 1.0);
        sd2 = skyCloudDensityFast(sp2, sAlt2, skyWeather(sp2.xy, cloudCov), churn) * densityScale;
    }

    float odSun = sd1 * 0.30 + sd2 * 0.68;
    float ms1 = exp(-odSun * 1.75);
    float ms2 = exp(-odSun * 0.48) * 0.52;
    float ms3 = exp(-odSun * 0.14) * 0.24;
    float scatter = max(ms1, max(ms2, ms3));
    float powder = 1.0 - exp(-odSun * 2.4);
    float sugar = mix(1.0, 0.58 + 0.65 * powder, 0.50);
    float ridgeLit = smoothstep(-0.26, 0.22, dens - sd1 * 0.82);
    vec3 direct = sunCol * (scatter * sugar * phaseGain * 0.78 * (0.76 + 0.54 * ridgeLit) * mix(1.0, 0.48, overcast));
    float ambOcc = 0.48 + 0.52 * smoothstep(0.0, 0.80, hFrac);
    vec3 ambient = mix(ambBot, ambTop, smoothstep(0.0, 0.85, hFrac)) * ambOcc * (0.55 + 0.45 * exp(-odSun * 0.45));

    vec3 lightningGlow = vec3(0.0);
    if (lightningFlash > 0.005) {
        float d0 = length(pKm.xy - boltXY0);
        float d1 = length(pKm.xy - boltXY1);
        float d2 = length(pKm.xy - boltXY2);
        float nearDist = min(d0, min(d1, d2));
        float cellGlow = exp(-nearDist * 0.34) * (0.35 + 0.65 * (1.0 - hFrac));
        lightningGlow = vec3(0.44, 0.58, 1.08) * (lightningFlash * 0.72 * cellGlow);
    }

    float distFade = mix(1.0, 0.38, smoothstep(7.0, 28.0, t));
    float sigma = dens * 2.75 * distFade;
    float stepTrans = exp(-sigma * dt);
    vec3 stepLight = (direct + ambient + lightningGlow) * sigma;
    accumLight += transmittance * ((stepLight - stepLight * stepTrans) / max(sigma, 1e-5));
    weightedT += transmittance * (1.0 - stepTrans) * t;
    transmittance *= stepTrans;
}

vec4 skyMarchClouds(
    vec3 skyDir,
    vec3 sunDir,
    float time,
    vec3 physSky,
    vec3 zenithCol,
    vec3 horizonCol,
    vec3 sunCol,
    vec3 shadowTint,
    float cloudCov,
    float cloudDens,
    vec2 fragXY,
    float temporalFrame,
    vec4 weatherParams,
    vec4 weatherConfig,
    out float outTransmittance) {
    outTransmittance = 1.0;
    if (skyDir.z <= 0.004 || cloudCov <= 0.01 || cloudDens <= 0.01) {
        return vec4(0.0, 0.0, 0.0, 0.0);
    }

    float tStart = skyShellDist(skyDir.z, SKY_CLOUD_BASE);
    if (tStart > 65.0) {
        return vec4(0.0, 0.0, 0.0, 0.0);
    }
    float tEnd = min(skyShellDist(skyDir.z, SKY_CLOUD_TOP), tStart + 18.0);
    float span = max(tEnd - tStart, 0.05);

    // Longer slant paths near the horizon get 26 steps; steep overhead slabs need only 18.
    int steps = int(mix(26.0, 18.0, smoothstep(0.12, 0.68, skyDir.z)));
    float horizonStretch = (1.0 - smoothstep(0.04, 0.35, skyDir.z)) * 0.45;
    float jitter = skyIGN(fragXY, temporalFrame);

    float windScale = max(weatherParams.z, 0.4);
    float lightningFlash = clamp(weatherParams.w, 0.0, 1.0);
    float overcast = clamp(weatherConfig.y, 0.0, 1.0);
    vec2 windDir = (dot(weatherConfig.zw, weatherConfig.zw) > 0.01) ? normalize(weatherConfig.zw) : normalize(vec2(0.76, -0.65));
    vec2 driftKm = windDir * (time * 0.11 * windScale);
    float churn = time * 0.05 * windScale;

    vec3 camKm = vec3(0.0, 0.0, SKY_PLANET_R);
    float sunCos = dot(skyDir, sunDir);
    float densityScale = clamp(cloudDens, 0.0, 1.25) * 1.45;

    float phaseForward = skyPhaseHG(sunCos, 0.76);
    float phaseBack = skyPhaseHG(sunCos, -0.24);
    float phaseGain = 0.78 + min(0.62 * phaseForward + 0.32 * phaseBack, 1.12) * 0.72;

    float blueSky = smoothstep(1.15, 1.55, zenithCol.b / max(zenithCol.r, 0.02));
    vec3 dayTop = mix(zenithCol * 0.65 + vec3(0.36, 0.48, 0.64), horizonCol * 0.88, 0.32);
    vec3 dayBot = mix(shadowTint * 0.62 + horizonCol * 0.24, vec3(0.34, 0.44, 0.58), 0.42);
    vec3 alienTop = mix(zenithCol * 0.80 + horizonCol * 0.25, horizonCol * 0.78, 0.30);
    vec3 alienBot = shadowTint * 0.78 + horizonCol * 0.16;
    float isSand = step(1.5, weatherConfig.x) * step(weatherConfig.x, 2.5);
    vec3 stormTop = mix(vec3(0.26, 0.31, 0.40), vec3(0.84, 0.63, 0.36), isSand);
    vec3 stormBot = mix(vec3(0.13, 0.16, 0.22), vec3(0.52, 0.36, 0.20), isSand);
    vec3 ambTop = mix(mix(alienTop, dayTop, blueSky), stormTop, overcast * mix(0.58, 0.80, isSand));
    vec3 ambBot = mix(mix(alienBot, dayBot, blueSky), stormBot, overcast * mix(0.80, 0.84, isSand));

    float boltEpoch = floor(time * 0.25);
    vec2 b0Dir = normalize(sunDir.xy + vec2(sin(boltEpoch * 13.7), cos(boltEpoch * 21.3)) * 0.25 + vec2(0.001, 0.0));
    vec2 b1Dir = vec2(b0Dir.x * -0.81915 - b0Dir.y * 0.57358, b0Dir.x * 0.57358 - b0Dir.y * 0.81915);
    vec2 b2Dir = vec2(b0Dir.x * -0.81915 + b0Dir.y * 0.57358, -b0Dir.x * 0.57358 - b0Dir.y * 0.81915);
    vec2 boltXY0 = b0Dir * 6.0;
    vec2 boltXY1 = b1Dir * 7.2;
    vec2 boltXY2 = b2Dir * 7.6;

    vec3 accumLight = vec3(0.0);
    float transmittance = 1.0;
    float weightedT = 0.0;

    for (int i = 0; i < 26; ++i) {
        if (i >= steps) {
            break;
        }
        float u0 = float(i) / float(steps);
        float u1 = float(i + 1) / float(steps);
        float t0 = tStart + span * mix(u0, u0 * u0, horizonStretch);
        float t1 = tStart + span * mix(u1, u1 * u1, horizonStretch);
        float dt = max(t1 - t0, 0.01);
        float t = mix(t0, t1, jitter);

        vec3 pKm = vec3(skyDir.xy * t, camKm.z + skyDir.z * t);
        float alt = skyAltitudeAt(skyDir.z, t);
        float hFrac = clamp((alt - SKY_CLOUD_BASE) / (SKY_CLOUD_TOP - SKY_CLOUD_BASE), 0.0, 1.0);
        vec3 advP = vec3(pKm.xy - driftKm - windDir * (hFrac * 0.24), pKm.z);
        vec2 weather = skyWeather(advP.xy, cloudCov);
        if (weather.x > 0.01 && hFrac < weather.y) {
            float dens = skyCloudDensity(advP, hFrac, weather, churn, t) * densityScale;
            if (dens > 0.002) {
                skyAccumulateCloudStep(
                    advP, pKm, hFrac, dens, t, dt,
                    sunDir, sunCol, ambBot, ambTop, cloudCov, densityScale, churn, phaseGain,
                    overcast, lightningFlash, boltXY0, boltXY1, boltXY2,
                    accumLight, transmittance, weightedT);
                if (transmittance < 0.045) {
                    transmittance = 0.0;
                    break;
                }
            }
        }
    }

    float horizonFade = smoothstep(-0.012, 0.042, skyDir.z);
    float rawAlpha = 1.0 - transmittance;
    float alpha = clamp(rawAlpha * horizonFade, 0.0, 1.0);
    outTransmittance = 1.0 - alpha;

    if (rawAlpha <= 0.001) {
        return vec4(0.0, 0.0, 0.0, 0.0);
    }

    vec3 cloudCol = skyHighlightShoulder(accumLight / max(rawAlpha, 1e-4), 0.88);
    float avgT = weightedT / max(rawAlpha, 1e-4);
    float aerialFade = 1.0 - exp(-max(avgT - 4.5, 0.0) * 0.016);
    cloudCol = mix(cloudCol, physSky, aerialFade * 0.54);
    return vec4(cloudCol * alpha, alpha);
}

vec4 skyCirrusLayer(vec3 skyDir, vec3 sunDir, float time, vec3 zenithCol, vec3 horizonCol, vec3 sunCol, float cloudCov, vec4 weatherParams, vec4 weatherConfig) {
    if (skyDir.z <= 0.015 || cloudCov <= 0.01) {
        return vec4(0.0);
    }
    float windScale = max(weatherParams.z, 0.4);
    vec2 windDir = (dot(weatherConfig.zw, weatherConfig.zw) > 0.01) ? normalize(weatherConfig.zw) : normalize(vec2(0.76, -0.65));
    const mat2 jetShear = mat2(0.92, 0.39, -0.39, 0.92);
    float tC = skyShellDist(skyDir.z, SKY_CIRRUS_ALT);
    vec2 windC = jetShear * windDir * (time * 0.045 * windScale);
    vec2 pC = skyDir.xy * (tC * 0.095) - windC;
    float warp = skyFbm2D(pC * 0.75 + vec2(5.1, 2.7));
    float streaks = skyFbm2D(vec2(pC.x * 2.8 + warp * 1.5, pC.y * 0.65 - warp * 0.5));
    float detail = skyNoise2D(vec2(pC.x * 6.5 + streaks, pC.y * 1.9));
    float cShape = smoothstep(0.56, 0.86, streaks * 0.70 + detail * 0.30);
    float hFade = smoothstep(0.015, 0.14, skyDir.z);
    float alpha = cShape * hFade * clamp(0.14 + cloudCov * 0.22, 0.0, 0.34);
    float sunDot = max(dot(skyDir, sunDir), 0.0);
    vec3 sunNorm = sunCol / max(max(sunCol.r, max(sunCol.g, sunCol.b)), 1.0);
    vec3 litCirrus = mix(mix(zenithCol + vec3(0.45), vec3(0.95), 0.45), sunNorm * 1.08, 0.40 + 0.35 * sunDot);
    return vec4(litCirrus * alpha, alpha);
}

float skyEvalWeatherFog(
    vec3 worldPos,
    vec3 camPos,
    float viewDist,
    vec3 sunDir,
    vec3 zenithCol,
    vec3 horizonCol,
    vec3 sunCol,
    vec3 shadowTint,
    float hazeStrength,
    vec4 weatherParams,
    vec4 weatherConfig,
    out vec3 outFogColor) {
    float precipIntensity = clamp(weatherParams.x, 0.0, 1.0);
    float lightningFlash = clamp(weatherParams.w, 0.0, 1.0);
    float overcast = clamp(weatherConfig.y, 0.0, 1.0);
    float isSand = step(1.5, weatherConfig.x) * step(weatherConfig.x, 2.5);

    vec3 stormZenith = mix(mix(zenithCol * 0.48, vec3(0.15, 0.19, 0.26), 0.65), mix(zenithCol * 0.52, vec3(0.72, 0.52, 0.28), 0.72), isSand);
    vec3 stormHorizon = mix(mix(horizonCol * 0.55, vec3(0.30, 0.35, 0.42), 0.60), mix(horizonCol * 0.60, vec3(0.86, 0.64, 0.36), 0.78), isSand);
    vec3 effZenith = mix(zenithCol, stormZenith, overcast);
    vec3 effHorizon = mix(horizonCol, stormHorizon, overcast * 0.85);

    vec3 rayVec = worldPos - camPos;
    vec3 rayDir = rayVec / max(viewDist, 1e-4);
    vec3 sampleDir = normalize(vec3(rayDir.xy, clamp(rayDir.z * 0.35 + 0.045, 0.02, 0.32)));
    outFogColor = skyEvalAtmosphere(sampleDir, sunDir, effZenith, effHorizon, sunCol, shadowTint);
    if (lightningFlash > 0.005) {
        outFogColor += vec3(0.22, 0.30, 0.56) * (lightningFlash * 0.14);
    }
    if (isSand > 0.5 && precipIntensity > 0.01) {
        vec3 sandWall = mix(effHorizon, vec3(0.86, 0.63, 0.35), 0.62);
        outFogColor = mix(outFogColor, sandWall, clamp(precipIntensity * 0.78, 0.0, 0.85));
    }

    float effHaze = clamp(hazeStrength, 0.15, 1.0);
    float dRadial = max(viewDist - 12.0, 0.0) * 0.0052 * effHaze * (1.0 + overcast * 0.35 + precipIntensity * 0.55);
    float zRel = worldPos.z - (camPos.z - 1.6);
    float valleyDensity = exp(-clamp(zRel, -8.0, 22.0) * 0.15);
    float dHeight = max(viewDist - 4.5, 0.0) * 0.0048 * valleyDensity * effHaze * (0.85 + precipIntensity * 1.05 + isSand * 0.65);
    float rawFog = 1.0 - exp(-(dRadial + dHeight));
    float maxCap = mix(0.64, 0.90, clamp(overcast * 0.45 + precipIntensity * 0.65 + isSand * 0.35, 0.0, 1.0));
    return clamp(rawFog * maxCap, 0.0, maxCap);
}

vec3 skyEvalHemisphereIrradiance(
    vec3 N,
    vec3 sunDir,
    vec3 zenithCol,
    vec3 horizonCol,
    vec3 sunCol,
    vec3 shadowTint,
    vec4 weatherParams,
    vec4 weatherConfig) {
    float overcast = clamp(weatherConfig.y, 0.0, 1.0);
    float lightningFlash = clamp(weatherParams.w, 0.0, 1.0);
    float isSand = step(1.5, weatherConfig.x) * step(weatherConfig.x, 2.5);

    vec3 stormZenith = mix(mix(zenithCol * 0.48, vec3(0.15, 0.19, 0.26), 0.65), mix(zenithCol * 0.52, vec3(0.72, 0.52, 0.28), 0.72), isSand);
    vec3 stormHorizon = mix(mix(horizonCol * 0.55, vec3(0.30, 0.35, 0.42), 0.60), mix(horizonCol * 0.60, vec3(0.86, 0.64, 0.36), 0.78), isSand);
    vec3 effZenith = mix(zenithCol, stormZenith, overcast);
    vec3 effHorizon = mix(horizonCol, stormHorizon, overcast * 0.85);
    vec3 sunNorm = sunCol / max(max(sunCol.r, max(sunCol.g, sunCol.b)), 1.0);

    vec2 sunHoriz = normalize(sunDir.xy + vec2(1e-4, 0.0));
    float sunWrap = smoothstep(-0.65, 0.90, dot(N.xy, sunHoriz));
    vec3 skyDome = mix(effHorizon, effZenith, smoothstep(0.05, 0.85, max(N.z, 0.0)));
    vec3 dirHorizon = mix(effHorizon * 0.82 + effZenith * 0.18, mix(effHorizon, sunNorm, 0.28 * (1.0 - overcast * 0.75)), sunWrap);
    vec3 skyFill = mix(dirHorizon, skyDome, smoothstep(-0.15, 0.75, N.z));
    vec3 groundBounce = mix(shadowTint * 0.75 + effHorizon * 0.28, vec3(0.56, 0.40, 0.22), isSand * overcast * 0.60);

    float upWeight = smoothstep(-0.35, 0.85, N.z);
    float downWeight = smoothstep(0.25, -0.75, N.z);
    vec3 hemi = mix(dirHorizon, skyFill, upWeight);
    hemi = mix(hemi, groundBounce, downWeight * 0.68);
    if (lightningFlash > 0.005) {
        hemi += vec3(0.32, 0.44, 0.82) * (lightningFlash * 0.30 * (0.35 + 0.65 * max(N.z, 0.0)));
    }
    return clamp(hemi, vec3(0.08), vec3(1.45));
}

vec3 skyRenderFull(
    vec3 skyDir,
    vec3 sunDir,
    float time,
    vec3 vanillaSky,
    vec3 zenithCol,
    vec3 horizonCol,
    vec3 sunCol,
    float twinSun,
    vec3 shadowTint,
    float skyBlend,
    float cloudCov,
    float cloudDens,
    vec2 fragXY,
    float temporalFrame,
    vec4 weatherParams,
    vec4 weatherConfig) {
    float overcast = clamp(weatherConfig.y, 0.0, 1.0);
    float lightningFlash = clamp(weatherParams.w, 0.0, 1.0);
    float isSand = step(1.5, weatherConfig.x) * step(weatherConfig.x, 2.5);
    vec3 stormZenith = mix(mix(zenithCol * 0.48, vec3(0.15, 0.19, 0.26), 0.65), mix(zenithCol * 0.52, vec3(0.72, 0.52, 0.28), 0.72), isSand);
    vec3 stormHorizon = mix(mix(horizonCol * 0.55, vec3(0.30, 0.35, 0.42), 0.60), mix(horizonCol * 0.60, vec3(0.86, 0.64, 0.36), 0.78), isSand);
    vec3 effZenith = mix(zenithCol, stormZenith, overcast);
    vec3 effHorizon = mix(horizonCol, stormHorizon, overcast * 0.85);
    vec3 physSky = skyEvalAtmosphere(skyDir, sunDir, effZenith, effHorizon, sunCol, shadowTint);
    if (lightningFlash > 0.005) {
        physSky += vec3(0.22, 0.30, 0.56) * (lightningFlash * 0.11 * smoothstep(0.0, 0.55, skyDir.z));
    }

    // Subtle crisp dusk/night stars only on genuinely dark zenith palettes.
    float zenithBright = max(zenithCol.r, max(zenithCol.g, zenithCol.b));
    if (zenithBright < 0.24 && skyDir.z > 0.22 && overcast < 0.75) {
        vec2 starGrid = skyDir.xy / (skyDir.z + 0.35) * 185.0;
        vec2 sid = floor(starGrid);
        vec2 sf = fract(starGrid) - 0.5;
        float sh = skyHash21(sid);
        if (sh > 0.992) {
            float starGlow = smoothstep(0.32, 0.0, length(sf));
            float duskGate = smoothstep(0.24, 0.06, zenithBright) * smoothstep(0.22, 0.45, skyDir.z);
            float twinkle = 0.74 + 0.26 * sin(time * 3.1 + sh * 113.0);
            physSky += vec3(0.85, 0.90, 1.0) * (starGlow * duskGate * twinkle * (1.0 - overcast) * 0.75);
        }
    }

    float sunDot = max(dot(skyDir, sunDir), 0.0);
    float sunDisc = smoothstep(0.99940, 0.99978, sunDot);
    float sunCorona = pow(sunDot, 76.0) * 0.028 + pow(sunDot, 480.0) * 0.16;
    vec3 suns = sunCol * (sunCorona + sunDisc * 1.38) * mix(1.0, 0.12, overcast);
    if (twinSun > 0.5) {
        vec3 sunUpRef = abs(sunDir.z) < 0.999 ? vec3(0.0, 0.0, 1.0) : vec3(1.0, 0.0, 0.0);
        vec3 sunRight = normalize(cross(sunDir, sunUpRef));
        vec3 sunUp = cross(sunRight, sunDir);
        vec3 sun2Dir = normalize(sunDir + sunRight * 0.115 - sunUp * 0.048);
        float s2Dot = max(dot(skyDir, sun2Dir), 0.0);
        float s2Disc = smoothstep(0.99950, 0.99982, s2Dot);
        float s2Corona = pow(s2Dot, 68.0) * 0.034 + pow(s2Dot, 440.0) * 0.19;
        suns += sunCol * vec3(1.0, 0.68, 0.38) * (s2Corona + s2Disc * 1.22) * mix(1.0, 0.12, overcast);
    }

    vec4 cirrus = skyCirrusLayer(skyDir, sunDir, time, effZenith, effHorizon, sunCol, cloudCov, weatherParams, weatherConfig);
    float cumulusTrans = 1.0;
    vec4 cumulus = skyMarchClouds(
        skyDir, sunDir, time, physSky, effZenith, effHorizon, sunCol, shadowTint,
        cloudCov, cloudDens, fragXY, temporalFrame, weatherParams, weatherConfig, cumulusTrans);

    vec3 skyWithCirrus = skyHighlightShoulder(physSky * (1.0 - cirrus.a) + cirrus.rgb, 0.82);
    vec3 skyAndClouds = skyHighlightShoulder(skyWithCirrus * cumulusTrans + cumulus.rgb, 0.92);
    vec3 skyLit = skyAndClouds + suns * (cumulusTrans * cumulusTrans);

    if (lightningFlash > 0.02 && skyDir.z > 0.005 && skyDir.z < 0.34) {
        float boltEpoch = floor(time * 0.25);
        vec2 bDirs[3];
        bDirs[0] = normalize(sunDir.xy + vec2(sin(boltEpoch * 13.7), cos(boltEpoch * 21.3)) * 0.25 + vec2(0.001, 0.0));
        bDirs[1] = vec2(bDirs[0].x * -0.81915 - bDirs[0].y * 0.57358, bDirs[0].x * 0.57358 - bDirs[0].y * 0.81915);
        bDirs[2] = vec2(bDirs[0].x * -0.81915 + bDirs[0].y * 0.57358, -bDirs[0].x * 0.57358 - bDirs[0].y * 0.81915);
        vec2 hDir = normalize(skyDir.xy + vec2(1e-5, 0.0));
        for (int bi = 0; bi < 3; ++bi) {
            if (dot(hDir, bDirs[bi]) > 0.88) {
                float dAz = hDir.x * bDirs[bi].y - hDir.y * bDirs[bi].x;
                float jag = (skyNoise2D(vec2(skyDir.z * 30.0, boltEpoch * 7.3 + float(bi) * 19.1)) - 0.5) * 0.024;
                float boltDist = abs(dAz + jag);
                float vertGate = smoothstep(0.008, 0.042, skyDir.z) * smoothstep(0.32, 0.16, skyDir.z);
                float boltCore = smoothstep(0.0030, 0.00035, boltDist) * vertGate;
                float boltHalo = smoothstep(0.020, 0.0, boltDist) * 0.20 * vertGate;
                skyLit += vec3(0.74, 0.86, 1.38) * (lightningFlash * (boltCore * 2.8 + boltHalo) * mix(0.45, 1.0, cumulusTrans));
            }
        }
    }

    if (weatherConfig.x > 1.5 && weatherConfig.x < 2.5 && weatherParams.x > 0.01) {
        vec3 sandWall = mix(horizonCol, vec3(0.88, 0.64, 0.36), 0.55);
        float wallMix = smoothstep(0.36, -0.02, skyDir.z) * clamp(weatherParams.x, 0.0, 1.0) * 0.72;
        skyLit = mix(skyLit, sandWall, wallMix);
    }

    // City & forest canopy skyboxes keep their painted lower silhouettes while
    // open-sky worlds (and third-person sightlines) reveal full physical atmosphere + volumetric clouds.
    float blendW = (skyBlend >= 0.82)
                       ? clamp(skyBlend + 0.06, 0.90, 0.99) * smoothstep(-0.08, -0.01, skyDir.z)
                       : clamp(skyBlend * smoothstep(-0.02, 0.14, skyDir.z), 0.0, 0.94);
    return mix(vanillaSky, skyLit, blendW);
}

vec3 skyRenderFull(
    vec3 skyDir,
    vec3 sunDir,
    float time,
    vec3 vanillaSky,
    vec3 zenithCol,
    vec3 horizonCol,
    vec3 sunCol,
    float twinSun,
    vec3 shadowTint,
    float skyBlend,
    float cloudCov,
    float cloudDens,
    vec2 fragXY,
    float temporalFrame) {
    return skyRenderFull(
        skyDir, sunDir, time, vanillaSky, zenithCol, horizonCol, sunCol, twinSun, shadowTint,
        skyBlend, cloudCov, cloudDens, fragXY, temporalFrame,
        vec4(0.0, 0.0, 1.0, 0.0), vec4(0.0, 0.0, 0.76, -0.65));
}
