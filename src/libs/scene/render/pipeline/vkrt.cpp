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

#include "reone/scene/render/pipeline/vkrt.h"

#include "reone/graphics/context.h"
#include "reone/graphics/gputimer.h"
#include "reone/graphics/mesh.h"
#include "reone/graphics/meshregistry.h"
#include "reone/graphics/shaderregistry.h"
#include "reone/graphics/textureregistry.h"
#include "reone/graphics/textureutil.h"
#include "reone/graphics/uniforms.h"
#include "reone/scene/render/pass/retro.h"
#include "reone/scene/render/pipeline/retro.h"
#include "reone/scene/render/vkrt.h"
#include "reone/system/checkutil.h"
#include "reone/system/logutil.h"
#include "reone/system/threadutil.h"

using namespace reone::graphics;

namespace reone {

namespace scene {

static constexpr float kSoftParticleFade = 0.4f;

VkrtRenderPipeline::VkrtRenderPipeline(glm::ivec2 targetSize,
                                       GraphicsOptions &options,
                                       Context &context,
                                       MeshRegistry &meshRegistry,
                                       ShaderRegistry &shaderRegistry,
                                       IStatistic &statistic,
                                       TextureRegistry &textureRegistry,
                                       Uniforms &uniforms) :
    RenderPipelineBase(
        std::move(targetSize),
        options,
        context,
        meshRegistry,
        shaderRegistry,
        statistic,
        textureRegistry,
        uniforms) {
}

VkrtRenderPipeline::~VkrtRenderPipeline() {
    checkMainThread();
    if (_gbufFbo) {
        glDeleteFramebuffers(1, &_gbufFbo);
        _gbufFbo = 0;
    }
    _fallbackPipeline.reset();
    _vkrt.reset();
}

void VkrtRenderPipeline::init() {
    checkThat(!_inited, "Pipeline already initialized");
    checkMainThread();

    _fallbackPipeline = std::make_unique<RetroRenderPipeline>(
        _targetSize,
        _options,
        _context,
        _meshRegistry,
        _shaderRegistry,
        _statistic,
        _textureRegistry,
        _uniforms);
    _fallbackPipeline->init();

    initRenderTargets();
    initEnhancedTargets();

    _vkrt = std::make_unique<VulkanRTContext>();
    if (_vkrt->init(_targetSize, /*withGlInterop=*/true)) {
        initGbufFramebuffer();
    } else {
        warn("vkrt: falling back to Retro pipeline (" + _vkrt->lastError() + ")", LogChannel::Render);
        _vkrtReady = false;
    }

    _inited = true;
}

void VkrtRenderPipeline::initRenderTargets() {
    _targets.dbGBuffer = std::make_shared<Texture>(
        "vkrt_gbuf_depth",
        TextureType::TwoDim,
        getTextureProperties(TextureUsage::DepthBuffer));
    _targets.dbGBuffer->clear(_targetSize.x, _targetSize.y, PixelFormat::Depth32F);
    _targets.dbGBuffer->init();

    _targets.opaqueColor = std::make_shared<Texture>(
        "vkrt_opaque_color",
        TextureType::TwoDim,
        getTextureProperties(TextureUsage::ColorBuffer));
    _targets.opaqueColor->clear(_targetSize.x, _targetSize.y, PixelFormat::RGBA16F);
    _targets.opaqueColor->init();

    _targets.opaqueHilights = std::make_shared<Texture>(
        "vkrt_opaque_hilights",
        TextureType::TwoDim,
        getTextureProperties(TextureUsage::ColorBuffer));
    _targets.opaqueHilights->clear(_targetSize.x, _targetSize.y, PixelFormat::RGBA16F);
    _targets.opaqueHilights->init();

    _targets.opaqueDepth = std::make_shared<Renderbuffer>();
    _targets.opaqueDepth->configure(_targetSize.x, _targetSize.y, PixelFormat::Depth32F);
    _targets.opaqueDepth->init();

    _targets.opaque = std::make_shared<Framebuffer>();
    _targets.opaque->attachColorsDepth({_targets.opaqueColor, _targets.opaqueHilights}, _targets.opaqueDepth);
    _targets.opaque->init();

    _targets.transparentAccum = std::make_shared<Texture>(
        "vkrt_transparent_accum",
        TextureType::TwoDim,
        getTextureProperties(TextureUsage::ColorBuffer));
    _targets.transparentAccum->clear(_targetSize.x, _targetSize.y, PixelFormat::RGBA16F);
    _targets.transparentAccum->init();

    _targets.transparentRevealage = std::make_shared<Texture>(
        "vkrt_transparent_revealage",
        TextureType::TwoDim,
        getTextureProperties(TextureUsage::ColorBuffer));
    _targets.transparentRevealage->clear(_targetSize.x, _targetSize.y, PixelFormat::RGBA16F);
    _targets.transparentRevealage->init();

    _targets.transparentDepth = std::make_shared<Renderbuffer>();
    _targets.transparentDepth->configure(_targetSize.x, _targetSize.y, PixelFormat::Depth32F);
    _targets.transparentDepth->init();

    _targets.transparent = std::make_shared<Framebuffer>();
    _targets.transparent->attachColorsDepth({_targets.transparentAccum, _targets.transparentRevealage}, _targets.transparentDepth);
    _targets.transparent->init();

    _targets.pingColor = std::make_shared<Texture>(
        "vkrt_ping_color",
        TextureType::TwoDim,
        getTextureProperties(TextureUsage::ColorBuffer));
    _targets.pingColor->clear(_targetSize.x, _targetSize.y, PixelFormat::RGBA16F);
    _targets.pingColor->init();

    _targets.pongColor = std::make_shared<Texture>(
        "vkrt_pong_color",
        TextureType::TwoDim,
        getTextureProperties(TextureUsage::ColorBuffer));
    _targets.pongColor->clear(_targetSize.x, _targetSize.y, PixelFormat::RGBA16F);
    _targets.pongColor->init();

    _targets.pingPongDepth = std::make_shared<Renderbuffer>();
    _targets.pingPongDepth->configure(_targetSize.x, _targetSize.y, PixelFormat::Depth32F);
    _targets.pingPongDepth->init();

    _targets.ping = std::make_shared<Framebuffer>();
    _targets.ping->attachColorDepth(_targets.pingColor, _targets.pingPongDepth);
    _targets.ping->init();

    _targets.pong = std::make_shared<Framebuffer>();
    _targets.pong->attachColorDepth(_targets.pongColor, _targets.pingPongDepth);
    _targets.pong->init();

    _targets.outputColor = std::make_shared<Texture>(
        "vkrt_output_color",
        TextureType::TwoDim,
        getTextureProperties(TextureUsage::ColorBuffer));
    _targets.outputColor->clear(_targetSize.x, _targetSize.y, PixelFormat::RGBA16F);
    _targets.outputColor->init();

    _targets.outputDepth = std::make_shared<Renderbuffer>();
    _targets.outputDepth->configure(_targetSize.x, _targetSize.y, PixelFormat::Depth32F);
    _targets.outputDepth->init();

    _targets.output = std::make_shared<Framebuffer>();
    _targets.output->attachColorDepth(_targets.outputColor, _targets.outputDepth);
    _targets.output->init();
}

void VkrtRenderPipeline::initGbufFramebuffer() {
    auto shared = _vkrt->sharedGlTextures();
    if (!shared.gbufPosRough || !shared.gbufNormMetal ||
        !shared.gbufAlbedoLm || !shared.gbufEmisGeom || !shared.radianceOut) {
        _vkrtReady = false;
        return;
    }
    _context.resetDrawFramebuffer();
    _context.resetReadFramebuffer();
    while (glGetError() != GL_NO_ERROR) {}

    glGenFramebuffers(1, &_gbufFbo);
    glBindFramebuffer(GL_FRAMEBUFFER, _gbufFbo);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, shared.gbufPosRough, 0);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT1, GL_TEXTURE_2D, shared.gbufNormMetal, 0);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT2, GL_TEXTURE_2D, shared.gbufAlbedoLm, 0);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT3, GL_TEXTURE_2D, shared.gbufEmisGeom, 0);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_DEPTH_ATTACHMENT, GL_TEXTURE_2D, _targets.dbGBuffer->nameGL(), 0);

    GLenum status = glCheckFramebufferStatus(GL_FRAMEBUFFER);
    glBindFramebuffer(GL_FRAMEBUFFER, 0);
    if (status != GL_FRAMEBUFFER_COMPLETE || glGetError() != GL_NO_ERROR) {
        warn(str(boost::format("vkrt: G-Buffer FBO incomplete (status=0x%x), falling back to Retro") % status), LogChannel::Render);
        glDeleteFramebuffers(1, &_gbufFbo);
        _gbufFbo = 0;
        _vkrtReady = false;
        return;
    }
    _vkrtReady = true;
}

void VkrtRenderPipeline::setFrameEffects(const FrameEffects &effects) {
    RenderPipelineBase::setFrameEffects(effects);
    if (_fallbackPipeline) {
        _fallbackPipeline->setFrameEffects(effects);
    }
}

void VkrtRenderPipeline::setCamera(const glm::mat4 &projection, const glm::mat4 &view) {
    RenderPipelineBase::setCamera(projection, view);
    if (_fallbackPipeline) {
        _fallbackPipeline->setCamera(projection, view);
    }
}

void VkrtRenderPipeline::setFrameTime(float dt) {
    RenderPipelineBase::setFrameTime(dt);
    if (_fallbackPipeline) {
        _fallbackPipeline->setFrameTime(dt);
    }
}

void VkrtRenderPipeline::setGuiScene(bool gui) {
    RenderPipelineBase::setGuiScene(gui);
    if (_fallbackPipeline) {
        _fallbackPipeline->setGuiScene(gui);
    }
}

void VkrtRenderPipeline::resetTemporal() {
    RenderPipelineBase::resetTemporal();
    if (_fallbackPipeline) {
        _fallbackPipeline->resetTemporal();
    }
}

std::string VkrtRenderPipeline::rayTraceStatsJson() const {
    return _vkrt ? _vkrt->statsJson() : "{}";
}

Texture &VkrtRenderPipeline::renderFallback() {
    _fallbackPipeline->reset();
    for (auto &[passName, cb] : _passCallbacks) {
        _fallbackPipeline->inRenderPass(passName, cb);
    }
    return _fallbackPipeline->render();
}

Texture &VkrtRenderPipeline::render() {
    if (_guiScene || !_vkrtReady || !_gbufFbo || _sceneData.isGuiScene) {
        return renderFallback();
    }

    auto gbufPass = RetroRenderPass {_options,
                                     _context,
                                     _shaderRegistry,
                                     _statistic,
                                     _meshRegistry,
                                     _textureRegistry,
                                     _uniforms,
                                     ShaderProgramId::vkrtOpaqueModel};

    auto retroPass = RetroRenderPass {_options,
                                      _context,
                                      _shaderRegistry,
                                      _statistic,
                                      _meshRegistry,
                                      _textureRegistry,
                                      _uniforms};

    gputimer::Scope pipelineTimer("vkrt_pipeline");
    glm::ivec4 screenRect {0, 0, _targetSize};

    _context.withViewport(screenRect, [this, &gbufPass, &retroPass, &screenRect]() {
        // 1. Rasterize G-Buffer directly into shared Win32 Vulkan/GL textures
        gputimer::begin("vkrt_gbuf");
        _context.resetDrawFramebuffer();
        _context.resetReadFramebuffer();
        glBindFramebuffer(GL_DRAW_FRAMEBUFFER, _gbufFbo);
        const GLenum gbufAttachments[4] {
            GL_COLOR_ATTACHMENT0, GL_COLOR_ATTACHMENT1, GL_COLOR_ATTACHMENT2, GL_COLOR_ATTACHMENT3};
        glDrawBuffers(4, gbufAttachments);
        const float clearPosRough[4] {0.0f, 0.0f, 0.0f, -1.0f};
        const float clearZero[4] {0.0f, 0.0f, 0.0f, 0.0f};
        glClearBufferfv(GL_COLOR, 0, clearPosRough);
        glClearBufferfv(GL_COLOR, 1, clearZero);
        glClearBufferfv(GL_COLOR, 2, clearZero);
        glClearBufferfv(GL_COLOR, 3, clearZero);
        glClear(GL_DEPTH_BUFFER_BIT);

        if (_passCallbacks.count(RenderPassName::OpaqueGeometry) > 0) {
            _passCallbacks.at(RenderPassName::OpaqueGeometry)(gbufPass);
        }

        const GLenum defaultBuf = GL_COLOR_ATTACHMENT0;
        glDrawBuffers(1, &defaultBuf);
        glBindFramebuffer(GL_DRAW_FRAMEBUFFER, 0);
        _context.checkErrors("vkrt gbuffer");
        gputimer::end("vkrt_gbuf");

        // Blit G-Buffer depth into opaque and transparent targets before Vulkan sync
        _context.resetReadFramebuffer();
        _context.resetDrawFramebuffer();
        glBindFramebuffer(GL_READ_FRAMEBUFFER, _gbufFbo);
        glBindFramebuffer(GL_DRAW_FRAMEBUFFER, _targets.opaque->nameGL());
        glBlitFramebuffer(0, 0, _targetSize.x, _targetSize.y,
                          0, 0, _targetSize.x, _targetSize.y,
                          GL_DEPTH_BUFFER_BIT, GL_NEAREST);
        glBindFramebuffer(GL_DRAW_FRAMEBUFFER, _targets.transparent->nameGL());
        glBlitFramebuffer(0, 0, _targetSize.x, _targetSize.y,
                          0, 0, _targetSize.x, _targetSize.y,
                          GL_DEPTH_BUFFER_BIT, GL_NEAREST);
        glBindFramebuffer(GL_READ_FRAMEBUFFER, 0);
        glBindFramebuffer(GL_DRAW_FRAMEBUFFER, 0);

        // 2. Vulkan Hardware Ray Tracing + Temporal + 3-Pass A-Trous SVGF Denoise
        gputimer::begin("vkrt_trace");
        _vkrt->signalGlDone();
        bool traced = _vkrt->traceAndDenoise(_sceneData);
        _vkrt->waitVkDone();
        gputimer::end("vkrt_trace");

        if (!traced) {
            warn("vkrt: trace failed: " + _vkrt->lastError(), LogChannel::Render);
        }

        // 3. Composite denoised Vulkan irradiance with full-res G-Buffer albedo + emissive into HDR RGBA16F
        gputimer::begin("vkrt_composite");
        auto shared = _vkrt->sharedGlTextures();
        _context.bindTexture(*_targets.opaqueColor, TextureUnits::gBufSelfIllum);
        glBindTexture(GL_TEXTURE_2D, shared.gbufPosRough);
        _context.bindTexture(*_targets.opaqueColor, TextureUnits::lightmap);
        glBindTexture(GL_TEXTURE_2D, shared.gbufAlbedoLm);
        _context.bindTexture(*_targets.opaqueColor, TextureUnits::normalMap);
        glBindTexture(GL_TEXTURE_2D, shared.gbufEmisGeom);
        _context.bindTexture(*_targets.opaqueColor, TextureUnits::mainTex);
        glBindTexture(GL_TEXTURE_2D, shared.radianceOut);

        _context.useProgram(_shaderRegistry.get(ShaderProgramId::vkrtComposite));
        _context.bindDrawFramebuffer(*_targets.opaque, {0, 1});
        _context.withDepthTestMode(DepthTestMode::None, [this]() {
            _context.clearColor();
            _meshRegistry.get(MeshName::quadNDC).draw(_statistic);
        });
        // Restore normal Texture bindings on all four units
        _context.bindTexture(*_targets.opaqueColor, TextureUnits::gBufSelfIllum);
        _context.bindTexture(*_targets.opaqueColor, TextureUnits::lightmap);
        _context.bindTexture(*_targets.opaqueColor, TextureUnits::normalMap);
        _context.bindTexture(*_targets.opaqueColor, TextureUnits::mainTex);
        _context.checkErrors("vkrt composite");
        gputimer::end("vkrt_composite");

        // 4. Glow blades (lightsaber core + halo) drawn with copied G-Buffer depth
        if (_passCallbacks.count(RenderPassName::GlowGeometry) > 0) {
            _context.bindDrawFramebuffer(*_targets.opaque, {1});
            _context.withBlendMode(BlendMode::OIT_Transparent, [this, &retroPass]() {
                _context.withDepthMask(false, [this, &retroPass]() {
                    _passCallbacks.at(RenderPassName::GlowGeometry)(retroPass);
                });
            });
            _context.checkErrors("vkrt glow pass");
        }

        // Blur hilights
        gputimer::begin("glow");
        GaussianBlurParams blurParams;
        blurParams.vertical = false;
        blurParams.strong = true;
        applyGaussianBlur(*_targets.opaqueHilights, *_targets.ping, _targetSize, blurParams);
        blurParams.vertical = true;
        applyGaussianBlur(*_targets.pingColor, *_targets.pong, _targetSize, blurParams);
        _context.blitFramebuffer(*_targets.pong, *_targets.opaque, screenRect, screenRect, 0, 1);
        gputimer::end("glow");

        // 5. Transparent geometry (particles, glass, OIT)
        if (_passCallbacks.count(RenderPassName::TransparentGeometry) > 0) {
            gputimer::Scope timer("transparent");
            _context.bindDrawFramebuffer(*_targets.transparent, {0, 1});
            _context.clearColor({0.0f, 0.0f, 0.0f, 1.0f});
            bool softParticles = _options.softParticles && _targets.dbGBuffer;
            if (softParticles) {
                _context.bindTexture(*_targets.dbGBuffer, TextureUnits::gBufDepth);
            }
            _uniforms.setGlobals([softParticles](auto &globals) {
                globals.particleParams = glm::vec4(softParticles ? kSoftParticleFade : 0.0f, 0.0f, 0.0f, 0.0f);
            });
            _context.withBlendMode(BlendMode::OIT_Transparent, [this, &retroPass]() {
                _context.withDepthMask(false, [this, &retroPass]() {
                    _passCallbacks.at(RenderPassName::TransparentGeometry)(retroPass);
                });
            });
            _context.checkErrors("vkrt transparent pass");
        }

        // 6. OIT composite into output HDR target
        gputimer::begin("composite");
        _context.bindDrawFramebuffer(*_targets.output, {0});
        _context.useProgram(_shaderRegistry.get(ShaderProgramId::oitBlend));
        _context.bindTexture(*_targets.opaqueColor, TextureUnits::mainTex);
        _context.bindTexture(*_targets.opaqueHilights, TextureUnits::hilights);
        _context.bindTexture(*_targets.transparentAccum, TextureUnits::oitAccum);
        _context.bindTexture(*_targets.transparentRevealage, TextureUnits::oitRevealage);
        _context.clearColorDepth();
        _meshRegistry.get(MeshName::quadNDC).draw(_statistic);
        gputimer::end("composite");

        // 7. HDR Bloom & Filmic Tone Mapping (AgX fallback when --tonemap is not explicitly enabled)
        if (_options.bloom && !_bloom.down.empty()) {
            gputimer::Scope timer("bloom");
            applyBloom(*_targets.outputColor, *_targets.opaqueHilights, *_targets.transparentRevealage, *_targets.ping);
            _context.blitFramebuffer(*_targets.ping, *_targets.output, screenRect, screenRect, 0, 0);
        }

        if (hdrSceneTargets(_options) && _tone.adapted[0].texture) {
            gputimer::Scope timer("tonemap");
            applyToneMapping(*_targets.outputColor, *_targets.ping);
            _context.blitFramebuffer(*_targets.ping, *_targets.output, screenRect, screenRect, 0, 0);
        } else {
            gputimer::Scope timer("tonemap");
            _uniforms.setScreenEffect([this](auto &se) {
                se.screenResolution = glm::vec2(_targetSize);
                se.screenResolutionRcp = 1.0f / se.screenResolution;
                se.toneParams = glm::vec4(2.0f, 0.0f, 0.0f, 0.10f); // AgX curve, fixed exposure
            });
            _context.bindTexture(*_targets.outputColor);
            drawFullscreen(ShaderProgramId::postToneMap, *_targets.ping, _targetSize);
            _context.blitFramebuffer(*_targets.ping, *_targets.output, screenRect, screenRect, 0, 0);
        }

        // 8. DoF, Grading, AA, Lens, Frame Effects, Debug
        if (_options.motionBlur && _targets.dbGBuffer) {
            gputimer::Scope timer("motionblur");
            applyMotionBlur(*_targets.outputColor, *_targets.dbGBuffer, *_targets.ping);
            _context.blitFramebuffer(*_targets.ping, *_targets.output, screenRect, screenRect, 0, 0);
        }
        if (_options.dof && _options.dofAmount > 0.001f && _targets.dbGBuffer) {
            gputimer::Scope timer("dof");
            applyDOF(*_targets.outputColor, *_targets.dbGBuffer, *_targets.ping);
            _context.blitFramebuffer(*_targets.ping, *_targets.output, screenRect, screenRect, 0, 0);
        }
        if (_options.grading) {
            gputimer::Scope timer("grading");
            if (applyGrading(*_targets.outputColor, *_targets.ping)) {
                _context.blitFramebuffer(*_targets.ping, *_targets.output, screenRect, screenRect, 0, 0);
            }
        }

        gputimer::begin("aa_sharpen");
        if (applyEnhancedAntiAliasing(_targets.dbGBuffer.get(),
                                      *_targets.outputColor, *_targets.output,
                                      *_targets.pingColor, *_targets.ping,
                                      *_targets.pongColor, *_targets.pong)) {
        } else if (_options.fxaa && _options.sharpen) {
            applyFXAA(*_targets.outputColor, *_targets.ping, _targetSize);
            applySharpen(*_targets.pingColor, *_targets.pong, _targetSize, _options.sharpenAmount);
            _context.blitFramebuffer(*_targets.pong, *_targets.output, screenRect, screenRect, 0, 0);
        } else if (_options.fxaa || _options.sharpen) {
            if (_options.fxaa) {
                applyFXAA(*_targets.outputColor, *_targets.ping, _targetSize);
            } else {
                applySharpen(*_targets.outputColor, *_targets.ping, _targetSize, _options.sharpenAmount);
            }
            _context.blitFramebuffer(*_targets.ping, *_targets.output, screenRect, screenRect, 0, 0);
        }
        gputimer::end("aa_sharpen");

        if (lensEffectsOn()) {
            gputimer::Scope timer("lens");
            applyLensEffects(*_targets.outputColor, *_targets.ping);
            _context.blitFramebuffer(*_targets.ping, *_targets.output, screenRect, screenRect, 0, 0);
        }

        applyFrameEffects(*_targets.output, *_targets.outputColor, *_targets.ping);

        if (_passCallbacks.count(RenderPassName::PostProcessing) > 0) {
            _passCallbacks.at(RenderPassName::PostProcessing)(retroPass);
        }
        _context.checkErrors("vkrt post-processing");

        _context.bindDrawFramebuffer(*_targets.output, {0});
        _context.clearDepth();
        if (_passCallbacks.count(RenderPassName::Debug) > 0) {
            _passCallbacks.at(RenderPassName::Debug)(retroPass);
        }

        _context.resetDrawFramebuffer();
        _context.checkErrors("vkrt debug pass");
    });

    return *_targets.outputColor;
}

} // namespace scene

} // namespace reone
