/*
 * Copyright (c) 2026 The reone project contributors
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 * GNU General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License
 * along with this program.  If not, see <https://www.gnu.org/licenses/>.
 */

#pragma once

#include <cstdint>
#include <memory>
#include <string>

#include <glm/glm.hpp>

namespace reone {

namespace graphics {
class Mesh;
}

namespace scene {

struct RayTraceSceneData;

/**
 * Hardware Vulkan ray-tracing + OpenGL 4 interop backend.
 *
 * Dynamically loads vulkan-1.dll and OpenGL external-memory/semaphore extensions
 * so non-RT GPUs or systems without Vulkan cleanly report unavailable without
 * failing startup. Owns 5 Win32-exported dedicated VkImages shared with OpenGL
 * (4 G-Buffer targets written by OpenGL + 1 denoised HDR output read by OpenGL),
 * static and dynamic BLAS, per-frame TLAS, bindless diffuse textures, and the
 * trace -> temporal -> A-Trous SVGF denoiser compute pipeline.
 */
class VulkanRTContext : boost::noncopyable {
public:
    struct SharedTextures {
        uint32_t gbufPosRough {0};  /**< GL_RGBA32F: xyz=worldPos, w=roughness (<0 sky/miss) */
        uint32_t gbufNormMetal {0}; /**< GL_RGBA16F: xyz=worldNormal, w=metallic */
        uint32_t gbufAlbedoLm {0};  /**< GL_RGBA16F: rgb=linearAlbedo, a=lightmapLuma */
        uint32_t gbufEmisGeom {0};  /**< GL_RGBA16F: rgb=linearEmissive, a=flags */
        uint32_t radianceOut {0};   /**< GL_RGBA16F: Vulkan denoised linear HDR output */
    };

    struct Stats {
        bool ready {false};
        std::string gpuName;
        uint32_t blasCount {0};
        uint32_t dynamicBlasCount {0};
        uint32_t tlasInstances {0};
        uint32_t triangles {0};
        uint32_t textures {0};
        uint32_t sceneLights {0};
        uint32_t saberLights {0};
        uint32_t emissiveLights {0};
        uint64_t frameIndex {0};
        double traceMs {0.0};
        std::string error;
    };

    VulkanRTContext();
    ~VulkanRTContext();

    bool init(const glm::ivec2 &size, bool withGlInterop = true, bool forceUnavailable = false);
    void deinit();

    bool isReady() const;
    const std::string &lastError() const;
    SharedTextures sharedGlTextures() const;

    /** Signals glDoneSem after OpenGL G-Buffer writes, transitioning interop textures. */
    void signalGlDone();
    /** Updates TLAS/lights/uniforms and executes trace -> temporal -> A-Trous denoise. */
    bool traceAndDenoise(const RayTraceSceneData &scene);
    /** Waits for vkDoneSem in OpenGL before reading radianceOut and recycling G-Buffer. */
    void waitVkDone();

    /** Self-contained hardware BLAS + TLAS sanity test (for unit tests without GL interop). */
    bool buildSyntheticSceneTest(const graphics::Mesh &mesh);

    Stats stats() const;
    std::string statsJson() const;

private:
    struct Impl;
    std::unique_ptr<Impl> _impl;
};

} // namespace scene

} // namespace reone
