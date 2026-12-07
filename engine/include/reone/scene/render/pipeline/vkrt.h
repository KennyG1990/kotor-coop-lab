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

#include "../pipeline.h"

namespace reone {

namespace scene {

class RetroRenderPipeline;
class VulkanRTContext;

/**
 * Hybrid Vulkan hardware ray-tracing + OpenGL 4 interop render pipeline.
 *
 * Rasterizes scene G-Buffer into shared Win32 Vulkan/GL textures, dispatches
 * Vulkan compute ray tracing (multi-light soft shadows, GGX glossy reflections,
 * 1-bounce colored GI) + SVGF temporal/A-Trous denoising, composites into linear
 * display-encoded HDR RGBA16F, and finishes with OIT, saber glow, Bloom, AgX
 * tone mapping, AA, and sharpening. Falls back seamlessly to Retro on GUI scenes
 * or non-RT systems.
 */
class VkrtRenderPipeline : public RenderPipelineBase {
public:
    VkrtRenderPipeline(glm::ivec2 targetSize,
                       graphics::GraphicsOptions &options,
                       graphics::Context &context,
                       graphics::MeshRegistry &meshRegistry,
                       graphics::ShaderRegistry &shaderRegistry,
                       graphics::IStatistic &statistic,
                       graphics::TextureRegistry &textureRegistry,
                       graphics::Uniforms &uniforms);

    ~VkrtRenderPipeline() override;

    void init() override;

    graphics::Texture &render() override;

    graphics::Texture *sceneDepth() override { return _targets.dbGBuffer.get(); }

    void setRayTraceScene(const RayTraceSceneData &scene) override { _sceneData = scene; }
    std::string rayTraceStatsJson() const override;

    void setFrameEffects(const FrameEffects &effects) override;
    void setCamera(const glm::mat4 &projection, const glm::mat4 &view) override;
    void setFrameTime(float dt) override;
    void setGuiScene(bool gui) override;
    void resetTemporal() override;

private:
    struct RenderTargets {
        std::shared_ptr<graphics::Texture> dbGBuffer;

        std::shared_ptr<graphics::Texture> opaqueColor;
        std::shared_ptr<graphics::Texture> opaqueHilights;
        std::shared_ptr<graphics::Renderbuffer> opaqueDepth;
        std::shared_ptr<graphics::Framebuffer> opaque;

        std::shared_ptr<graphics::Texture> transparentAccum;
        std::shared_ptr<graphics::Texture> transparentRevealage;
        std::shared_ptr<graphics::Renderbuffer> transparentDepth;
        std::shared_ptr<graphics::Framebuffer> transparent;

        std::shared_ptr<graphics::Texture> pingColor;
        std::shared_ptr<graphics::Texture> pongColor;
        std::shared_ptr<graphics::Renderbuffer> pingPongDepth;
        std::shared_ptr<graphics::Framebuffer> ping;
        std::shared_ptr<graphics::Framebuffer> pong;

        std::shared_ptr<graphics::Texture> outputColor;
        std::shared_ptr<graphics::Renderbuffer> outputDepth;
        std::shared_ptr<graphics::Framebuffer> output;
    };

    RenderTargets _targets;
    uint32_t _gbufFbo {0};

    std::unique_ptr<VulkanRTContext> _vkrt;
    std::unique_ptr<RetroRenderPipeline> _fallbackPipeline;
    RayTraceSceneData _sceneData {};
    bool _vkrtReady {false};

    void initRenderTargets();
    void initGbufFramebuffer();
    graphics::Texture &renderFallback();
};

} // namespace scene

} // namespace reone
