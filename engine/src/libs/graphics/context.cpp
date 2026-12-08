/*
 * Copyright (c) 2020-2023 The reone project contributors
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

#include "reone/graphics/context.h"

#include <atomic>

#include "SDL3/SDL_video.h"

#include "reone/graphics/framebuffer.h"
#include "reone/graphics/shaderprogram.h"
#include "reone/graphics/texture.h"
#include "reone/graphics/uniformbuffer.h"
#include "reone/system/logutil.h"
#include "reone/system/renderdiag.h"
#include "reone/system/threadutil.h"

namespace reone {

namespace graphics {

static constexpr GLenum kColorAttachments[] {
    GL_COLOR_ATTACHMENT0,
    GL_COLOR_ATTACHMENT1,
    GL_COLOR_ATTACHMENT2,
    GL_COLOR_ATTACHMENT3,
    GL_COLOR_ATTACHMENT4,
    GL_COLOR_ATTACHMENT5,
    GL_COLOR_ATTACHMENT6,
    GL_COLOR_ATTACHMENT7};

// KHR_debug is loaded by hand: the bundled GL loader stops at 4.0 core.
namespace {

constexpr GLenum kGlDebugOutput = 0x92E0;
constexpr GLenum kGlDebugOutputSynchronous = 0x8242;
constexpr GLenum kGlDebugTypeError = 0x824C;
constexpr GLenum kGlDebugTypeUndefinedBehavior = 0x824E;
constexpr GLenum kGlDebugTypeDeprecated = 0x824D;
constexpr GLenum kGlDebugTypePortability = 0x824F;
constexpr GLenum kGlDebugTypePerformance = 0x8250;
constexpr GLenum kGlDebugSeverityHigh = 0x9146;
constexpr GLenum kGlDebugSeverityMedium = 0x9147;

constexpr GLenum kGlDebugSourceApplication = 0x824A;

using PushDebugGroupProc = void(GLAD_API_PTR *)(GLenum, GLuint, GLsizei, const GLchar *);
using PopDebugGroupProc = void(GLAD_API_PTR *)();
PushDebugGroupProc glPushDebugGroupPtr = nullptr;
PopDebugGroupProc glPopDebugGroupPtr = nullptr;

using DebugProc = void(GLAD_API_PTR *)(GLenum, GLenum, GLuint, GLenum, GLsizei, const GLchar *, const void *);
using DebugMessageCallbackProc = void(GLAD_API_PTR *)(DebugProc, const void *);

void GLAD_API_PTR onGlDebugMessage(GLenum source, GLenum type, GLuint id, GLenum severity,
                               GLsizei length, const GLchar *message, const void *) {
    // Errors and undefined behaviour always; other types only when severe.
    bool error = type == kGlDebugTypeError || type == kGlDebugTypeUndefinedBehavior;
    bool severe = severity == kGlDebugSeverityHigh || severity == kGlDebugSeverityMedium;
    if (!error && !(severe && (type == kGlDebugTypeDeprecated || type == kGlDebugTypePortability || type == kGlDebugTypePerformance))) {
        return;
    }
    std::string text = message ? std::string(message, length > 0 ? static_cast<size_t>(length) : std::strlen(message)) : std::string();
    renderdiag::report("gl", "debug:" + std::to_string(id),
                       "GL debug output (type 0x" + str(boost::format("%x") % type) + ", id " + std::to_string(id) + "): " + text);
}

} // namespace

void Context::installDebugOutput() {
    if (isNoGpuMode()) {
        return;
    }
    if (!SDL_GL_ExtensionSupported("GL_KHR_debug")) {
        info("GL_KHR_debug not available: render diagnostics use glGetError only", LogChannel::Render);
        return;
    }
    glPushDebugGroupPtr = reinterpret_cast<PushDebugGroupProc>(SDL_GL_GetProcAddress("glPushDebugGroup"));
    glPopDebugGroupPtr = reinterpret_cast<PopDebugGroupProc>(SDL_GL_GetProcAddress("glPopDebugGroup"));
    if (!glPushDebugGroupPtr || !glPopDebugGroupPtr) {
        glPushDebugGroupPtr = nullptr;
        glPopDebugGroupPtr = nullptr;
    }
    auto callback = reinterpret_cast<DebugMessageCallbackProc>(SDL_GL_GetProcAddress("glDebugMessageCallback"));
    if (!callback) {
        return;
    }
    glEnable(kGlDebugOutput);
    glEnable(kGlDebugOutputSynchronous);
    callback(&onGlDebugMessage, nullptr);
}

void Context::checkErrors(const char *where) {
    if (isNoGpuMode()) {
        return;
    }
    for (int i = 0; i < 8; ++i) {
        GLenum code = glGetError();
        if (code == GL_NO_ERROR) {
            return;
        }
        auto hex = str(boost::format("0x%04x") % code);
        renderdiag::report("gl", std::string(where) + ":" + hex,
                           "glGetError " + hex + " after " + where);
    }
}

void Context::init() {
    if (_inited) {
        return;
    }
    checkMainThread();
    if (_options.dedicatedNoGpu || isNoGpuMode()) {
        setNoGpuMode(true);
        _viewports.push(glm::ivec4(0, 0, _options.width, _options.height));
        _depthTestModes.push(DepthTestMode::LessOrEqual);
        _depthMasks.push(true);
        _polygonModes.push(PolygonMode::Fill);
        _faceCullModes.push(FaceCullMode::None);
        _blendModes.push(BlendMode::None);
        _inited = true;
        return;
    }
    if (!gladLoadGL(SDL_GL_GetProcAddress)) {
        // Attempt to retrieve basic version information manually for diagnosis
        // Use manual glGetString which might work even if GLAD failed to load everything
        const GLubyte *version = glGetString(GL_VERSION);
        const GLubyte *renderer = glGetString(GL_RENDERER);
        const GLubyte *vendor = glGetString(GL_VENDOR);

        std::string versionStr = version ? (const char *)version : "Unknown";
        std::string rendererStr = renderer ? (const char *)renderer : "Unknown";
        std::string vendorStr = vendor ? (const char *)vendor : "Unknown";

        throw std::runtime_error(str(boost::format(
                                         "gladLoadGLLoader failed to initialize OpenGL context.\n"
                                         "  GL_VERSION: %s\n"
                                         "  GL_RENDERER: %s\n"
                                         "  GL_VENDOR: %s\n"
                                         "  Ensure your graphics driver supports OpenGL 4.0 Core Profile.") %
                                     versionStr % rendererStr % vendorStr));
    }

    int maxBuffers;
    glGetIntegerv(GL_MAX_DRAW_BUFFERS, &maxBuffers);
    glEnable(GL_TEXTURE_CUBE_MAP_SEAMLESS);

    glm::ivec4 viewport(0.0f);
    glGetIntegerv(GL_VIEWPORT, &viewport[0]);
    _viewports.push(std::move(viewport));

    setDepthTestMode(DepthTestMode::LessOrEqual);
    _depthTestModes.push(DepthTestMode::LessOrEqual);

    setDepthMask(true);
    _depthMasks.push(true);

    setPolygonMode(PolygonMode::Fill);
    _polygonModes.push(PolygonMode::Fill);

    setFaceCullMode(FaceCullMode::None);
    _faceCullModes.push(FaceCullMode::None);

    setBlendMode(BlendMode::None);
    _blendModes.push(BlendMode::None);

    installDebugOutput();

    _inited = true;
}

void Context::clearColor(glm::vec4 color) {
    if (isNoGpuMode()) {
        return;
    }
    glClearColor(color.r, color.g, color.b, color.a);
    glClear(GL_COLOR_BUFFER_BIT);
}

void Context::clearDepth() {
    if (isNoGpuMode()) {
        return;
    }
    glClear(GL_DEPTH_BUFFER_BIT);
}

void Context::clearColorDepth(glm::vec4 color) {
    if (isNoGpuMode()) {
        return;
    }
    glClearColor(color.r, color.g, color.b, color.a);
    glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT);
}

void Context::resetProgram() {
    if (!_program) {
        return;
    }
    _program.reset();
    if (isNoGpuMode()) {
        return;
    }
    glUseProgram(0);
}

void Context::useProgram(ShaderProgram &program) {
    if (_program && &_program->get() == &program) {
        return;
    }
    if (!isNoGpuMode()) {
        program.use();
    }
    _program = program;
}

void Context::deinitPresentTarget() {
    if (!isNoGpuMode()) {
        if (_presentDepthRbo != 0) {
            glDeleteRenderbuffers(1, &_presentDepthRbo);
        }
        if (_presentColorTex != 0) {
            glDeleteTextures(1, &_presentColorTex);
        }
        if (_presentFbo != 0) {
            glDeleteFramebuffers(1, &_presentFbo);
        }
    }
    _presentDepthRbo = 0;
    _presentColorTex = 0;
    _presentFbo = 0;
    _presentSize = glm::ivec2(0);
    _usePresentTarget = false;
}

void Context::setDefaultViewport(const glm::ivec4 &viewport, const glm::ivec2 &windowDrawableSize) {
    _windowDrawableSize = windowDrawableSize;
    std::vector<glm::ivec4> stack;
    while (!_viewports.empty()) {
        stack.push_back(_viewports.top());
        _viewports.pop();
    }
    if (!stack.empty()) {
        stack.back() = viewport;
        for (auto it = stack.rbegin(); it != stack.rend(); ++it) {
            _viewports.push(*it);
        }
    } else {
        _viewports.push(viewport);
    }
    if (isNoGpuMode()) {
        return;
    }

    int rw = std::max(0, viewport[2]);
    int rh = std::max(0, viewport[3]);
    bool needOffscreen = rw > 0 && rh > 0 && windowDrawableSize.x > 0 && windowDrawableSize.y > 0 &&
                         (rw != windowDrawableSize.x || rh != windowDrawableSize.y);
    if (needOffscreen) {
        if (!_usePresentTarget || _presentFbo == 0 || _presentSize.x != rw || _presentSize.y != rh) {
            deinitPresentTarget();
            glGenFramebuffers(1, &_presentFbo);
            glBindFramebuffer(GL_FRAMEBUFFER, _presentFbo);

            glGenTextures(1, &_presentColorTex);
            glBindTexture(GL_TEXTURE_2D, _presentColorTex);
            glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, rw, rh, 0, GL_RGBA, GL_UNSIGNED_BYTE, nullptr);
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
            glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, _presentColorTex, 0);

            glGenRenderbuffers(1, &_presentDepthRbo);
            glBindRenderbuffer(GL_RENDERBUFFER, _presentDepthRbo);
            glRenderbufferStorage(GL_RENDERBUFFER, GL_DEPTH24_STENCIL8, rw, rh);
            glFramebufferRenderbuffer(GL_FRAMEBUFFER, GL_DEPTH_STENCIL_ATTACHMENT, GL_RENDERBUFFER, _presentDepthRbo);

            GLenum drawBuf = GL_COLOR_ATTACHMENT0;
            glDrawBuffers(1, &drawBuf);
            GLenum status = glCheckFramebufferStatus(GL_FRAMEBUFFER);
            glBindRenderbuffer(GL_RENDERBUFFER, 0);
            glBindTexture(GL_TEXTURE_2D, 0);
            if (status != GL_FRAMEBUFFER_COMPLETE) {
                deinitPresentTarget();
                glBindFramebuffer(GL_FRAMEBUFFER, 0);
            } else {
                _presentSize = glm::ivec2(rw, rh);
                _usePresentTarget = true;
            }
        }
    } else if (_usePresentTarget || _presentFbo != 0) {
        deinitPresentTarget();
    }

    if (!_drawFramebuffer) {
        glBindFramebuffer(GL_DRAW_FRAMEBUFFER, (_usePresentTarget && _presentFbo != 0) ? _presentFbo : 0);
    }
    if (!_readFramebuffer) {
        glBindFramebuffer(GL_READ_FRAMEBUFFER, (_usePresentTarget && _presentFbo != 0) ? _presentFbo : 0);
    }
    const auto &active = _viewports.top();
    glViewport(active[0], active[1], active[2], active[3]);
}

void Context::presentToWindow() {
    if (isNoGpuMode() || !_usePresentTarget || _presentFbo == 0 || _windowDrawableSize.x <= 0 || _windowDrawableSize.y <= 0) {
        return;
    }
    _drawFramebuffer.reset();
    _readFramebuffer.reset();
    glBindFramebuffer(GL_READ_FRAMEBUFFER, _presentFbo);
    glReadBuffer(GL_COLOR_ATTACHMENT0);
    glBindFramebuffer(GL_DRAW_FRAMEBUFFER, 0);
    glDrawBuffer(GL_BACK);
    glBlitFramebuffer(0, 0, _presentSize.x, _presentSize.y,
                      0, 0, _windowDrawableSize.x, _windowDrawableSize.y,
                      GL_COLOR_BUFFER_BIT, GL_LINEAR);
    glBindFramebuffer(GL_DRAW_FRAMEBUFFER, _presentFbo);
    glBindFramebuffer(GL_READ_FRAMEBUFFER, _presentFbo);
}

void Context::resetDrawFramebuffer() {
    _drawFramebuffer.reset();
    if (isNoGpuMode()) {
        return;
    }
    glBindFramebuffer(GL_DRAW_FRAMEBUFFER, (_usePresentTarget && _presentFbo != 0) ? _presentFbo : 0);
}

void Context::resetReadFramebuffer() {
    _readFramebuffer.reset();
    if (isNoGpuMode()) {
        return;
    }
    glBindFramebuffer(GL_READ_FRAMEBUFFER, (_usePresentTarget && _presentFbo != 0) ? _presentFbo : 0);
}

void Context::bindDrawFramebuffer(Framebuffer &buffer, std::vector<int> colorIndices) {
    if (isNoGpuMode()) {
        _drawFramebuffer = buffer;
        return;
    }
    if (!_drawFramebuffer || _drawFramebuffer->get().nameGL() != buffer.nameGL()) {
        glBindFramebuffer(GL_DRAW_FRAMEBUFFER, buffer.nameGL());
        _drawFramebuffer = buffer;
    }
    if (!colorIndices.empty()) {
        auto attachments = std::vector<GLenum>(colorIndices.size());
        for (size_t i = 0; i < colorIndices.size(); ++i) {
            attachments[i] = kColorAttachments[colorIndices[i]];
        }
        glDrawBuffers(attachments.size(), &attachments[0]);
    } else {
        glDrawBuffer(GL_NONE);
    }
}

void Context::bindReadFramebuffer(Framebuffer &buffer, std::optional<int> colorIdx) {
    if (isNoGpuMode()) {
        _readFramebuffer = buffer;
        return;
    }
    if (!_readFramebuffer || _readFramebuffer->get().nameGL() != buffer.nameGL()) {
        glBindFramebuffer(GL_READ_FRAMEBUFFER, buffer.nameGL());
        _readFramebuffer = buffer;
    }
    if (colorIdx) {
        glReadBuffer(kColorAttachments[*colorIdx]);
    } else {
        glReadBuffer(GL_NONE);
    }
}

void Context::blitFramebuffer(Framebuffer &source,
                              Framebuffer &destination,
                              const glm::ivec4 &srcRect,
                              const glm::ivec4 &dstRect,
                              int srcColorIdx,
                              int dstColorIdx,
                              int mask,
                              FramebufferBlitFilter filter) {
    if (isNoGpuMode()) {
        return;
    }
    bindReadFramebuffer(source, srcColorIdx);
    bindDrawFramebuffer(destination, {dstColorIdx});
    GLenum glMask = 0;
    if ((mask & FramebufferBlitFlags::color) != 0) {
        glMask |= GL_COLOR_BUFFER_BIT;
    }
    if ((mask & FramebufferBlitFlags::depth) != 0) {
        glMask |= GL_DEPTH_BUFFER_BIT;
    }
    if ((mask & FramebufferBlitFlags::stencil) != 0) {
        glMask |= GL_STENCIL_BUFFER_BIT;
    }
    GLenum glFilter = 0;
    switch (filter) {
    case FramebufferBlitFilter::Nearest:
        glFilter = GL_NEAREST;
        break;
    case FramebufferBlitFilter::Linear:
        glFilter = GL_LINEAR;
        break;
    default:
        throw std::invalid_argument("filter");
    }
    // GL only allows GL_NEAREST for depth and stencil: copy colour with the
    // requested filter and depth/stencil nearest, in two blits when both are asked for.
    GLenum depthStencil = glMask & (GL_DEPTH_BUFFER_BIT | GL_STENCIL_BUFFER_BIT);
    if (glFilter == GL_LINEAR && depthStencil != 0) {
        if ((glMask & GL_COLOR_BUFFER_BIT) != 0) {
            glBlitFramebuffer(srcRect[0], srcRect[1], srcRect[2], srcRect[3],
                              dstRect[0], dstRect[1], dstRect[2], dstRect[3],
                              GL_COLOR_BUFFER_BIT,
                              GL_LINEAR);
        }
        glMask = depthStencil;
        glFilter = GL_NEAREST;
    }
    glBlitFramebuffer(srcRect[0], srcRect[1], srcRect[2], srcRect[3],
                      dstRect[0], dstRect[1], dstRect[2], dstRect[3],
                      glMask,
                      glFilter);
}

std::shared_ptr<Texture> Context::captureScreen(int width, int height) {
    auto pixels = std::make_shared<ByteBuffer>();
    pixels->resize(static_cast<size_t>(3) * width * height, '\0');
    // GUI scene controls render through child framebuffers and may leave one
    // bound for reading. Read the offscreen present target when rendering above
    // physical window dimensions, otherwise the window back buffer.
    _readFramebuffer.reset();
    if (!isNoGpuMode()) {
        if (_usePresentTarget && _presentFbo != 0) {
            glBindFramebuffer(GL_READ_FRAMEBUFFER, _presentFbo);
            glReadBuffer(GL_COLOR_ATTACHMENT0);
        } else {
            glBindFramebuffer(GL_READ_FRAMEBUFFER, 0);
            glReadBuffer(GL_BACK);
        }
        glPixelStorei(GL_PACK_ALIGNMENT, 1);
        glReadPixels(0, 0, width, height, GL_RGB, GL_UNSIGNED_BYTE, pixels->data());
    }

    auto texture = std::make_shared<Texture>("screenshot", TextureType::TwoDim, Texture::Properties {});
    texture->setPixels(width, height, PixelFormat::RGB8, Texture::Layer {pixels});
    return texture;
}

std::vector<float> Context::captureScreenDepth(int width, int height) {
    if (isNoGpuMode()) {
        return {};
    }
    std::vector<float> depth(static_cast<size_t>(width) * height, 1.0f);
    _readFramebuffer.reset();
    glBindFramebuffer(GL_READ_FRAMEBUFFER, (_usePresentTarget && _presentFbo != 0) ? _presentFbo : 0);
    glPixelStorei(GL_PACK_ALIGNMENT, 4);
    while (glGetError() != GL_NO_ERROR) {
    }
    glReadPixels(0, 0, width, height, GL_DEPTH_COMPONENT, GL_FLOAT, depth.data());
    if (glGetError() != GL_NO_ERROR) {
        return {};
    }
    return depth;
}

void Context::pushDebugGroup(const std::string &name) {
    if (isNoGpuMode()) {
        return;
    }
    if (glPushDebugGroupPtr) {
        glPushDebugGroupPtr(kGlDebugSourceApplication, 0, static_cast<GLsizei>(name.size()), name.c_str());
    }
}

void Context::popDebugGroup() {
    if (isNoGpuMode()) {
        return;
    }
    if (glPopDebugGroupPtr) {
        glPopDebugGroupPtr();
    }
}

void Context::withColorWrites(bool enabled, const std::function<void()> &block) {
    if (isNoGpuMode()) {
        block();
        return;
    }
    GLboolean previous[4];
    glGetBooleanv(GL_COLOR_WRITEMASK, previous);
    glColorMask(enabled, enabled, enabled, enabled);
    block();
    glColorMask(previous[0], previous[1], previous[2], previous[3]);
}

void Context::bindUniformBuffer(UniformBuffer &buffer, int index) {
    buffer.bind(index);
}

void Context::bindTexture(Texture &texture, int unit) {
    if (isNoGpuMode()) {
        _activeTexUnit = unit;
        return;
    }
    if (_activeTexUnit != unit) {
        glActiveTexture(GL_TEXTURE0 + unit);
        _activeTexUnit = unit;
    }
    texture.bind();
}

void Context::pushViewport(glm::ivec4 viewport) {
    setViewport(viewport);
    _viewports.push(std::move(viewport));
}

void Context::pushDepthTestMode(DepthTestMode mode) {
    setDepthTestMode(mode);
    _depthTestModes.push(mode);
}

void Context::pushDepthMask(bool enabled) {
    setDepthMask(enabled);
    _depthMasks.push(enabled);
}

void Context::pushPolygonMode(PolygonMode mode) {
    setPolygonMode(mode);
    _polygonModes.push(mode);
}

void Context::pushFaceCullMode(FaceCullMode mode) {
    setFaceCullMode(mode);
    _faceCullModes.push(mode);
}

void Context::pushBlendMode(BlendMode mode) {
    setBlendMode(mode);
    _blendModes.push(mode);
}

void Context::popViewport() {
    _viewports.pop();
    setViewport(_viewports.top());
}

void Context::popDepthTestMode() {
    _depthTestModes.pop();
    setDepthTestMode(_depthTestModes.top());
}

void Context::popDepthMask() {
    _depthMasks.pop();
    setDepthMask(_depthMasks.top());
}

void Context::popPolygonMode() {
    _polygonModes.pop();
    setPolygonMode(_polygonModes.top());
}

void Context::popFaceCullMode() {
    _faceCullModes.pop();
    setFaceCullMode(_faceCullModes.top());
}

void Context::popBlendMode() {
    _blendModes.pop();
    setBlendMode(_blendModes.top());
}

void Context::withViewport(glm::ivec4 viewport, const std::function<void()> &block) {
    if (_viewports.top() == viewport) {
        block();
        return;
    }
    pushViewport(std::move(viewport));
    block();
    popViewport();
}

void Context::withScissorTest(const glm::ivec4 &bounds, const std::function<void()> &block) {
    if (isNoGpuMode()) {
        block();
        return;
    }
    glEnable(GL_SCISSOR_TEST);
    glScissor(bounds[0], bounds[1], bounds[2], bounds[3]);
    glClear(GL_COLOR_BUFFER_BIT);

    block();

    glDisable(GL_SCISSOR_TEST);
}

void Context::withScissorTestNoClear(const glm::ivec4 &bounds, const std::function<void()> &block) {
    if (isNoGpuMode()) {
        block();
        return;
    }
    glEnable(GL_SCISSOR_TEST);
    glScissor(bounds[0], bounds[1], bounds[2], bounds[3]);
    block();
    glDisable(GL_SCISSOR_TEST);
}

void Context::withDepthTestMode(DepthTestMode mode, const std::function<void()> &block) {
    if (_depthTestModes.top() == mode) {
        block();
        return;
    }
    setDepthTestMode(mode);
    _depthTestModes.push(mode);

    block();

    _depthTestModes.pop();
    setDepthTestMode(_depthTestModes.top());
}

void Context::withDepthMask(bool enabled, const std::function<void()> &block) {
    if (_depthMasks.top() == enabled) {
        block();
        return;
    }
    setDepthMask(enabled);
    _depthMasks.push(enabled);

    block();

    _depthMasks.pop();
    setDepthMask(_depthMasks.top());
}

void Context::withPolygonMode(PolygonMode mode, const std::function<void()> &block) {
    if (_polygonModes.top() == mode) {
        block();
        return;
    }
    pushPolygonMode(mode);
    block();
    popPolygonMode();
}

void Context::withFaceCullMode(FaceCullMode mode, const std::function<void()> &block) {
    if (_faceCullModes.top() == mode) {
        block();
        return;
    }
    pushFaceCullMode(mode);
    block();
    popFaceCullMode();
}

void Context::withBlendMode(BlendMode mode, const std::function<void()> &block) {
    if (_blendModes.top() == mode) {
        block();
        return;
    }
    pushBlendMode(mode);
    block();
    popBlendMode();
}

void Context::setViewport(glm::ivec4 viewport) {
    if (isNoGpuMode()) {
        return;
    }
    glViewport(viewport[0], viewport[1], viewport[2], viewport[3]);
}

void Context::setDepthTestMode(DepthTestMode mode) {
    if (isNoGpuMode()) {
        return;
    }
    if (mode == DepthTestMode::None) {
        glDisable(GL_DEPTH_TEST);
    } else {
        glEnable(GL_DEPTH_TEST);
        switch (mode) {
            break;
        case DepthTestMode::Equal:
            glDepthFunc(GL_EQUAL);
            break;
        case DepthTestMode::LessOrEqual:
            glDepthFunc(GL_LEQUAL);
            break;
        case DepthTestMode::Always:
            glDepthFunc(GL_ALWAYS);
            break;
        case DepthTestMode::Less:
        default:
            glDepthFunc(GL_LESS);
            break;
        }
    }
}

void Context::setDepthMask(bool enabled) {
    if (isNoGpuMode()) {
        return;
    }
    glDepthMask(enabled ? GL_TRUE : GL_FALSE);
}

void Context::setPolygonMode(PolygonMode mode) {
    if (isNoGpuMode()) {
        return;
    }
    if (mode == PolygonMode::Line) {
        glPolygonMode(GL_FRONT_AND_BACK, GL_LINE);
    } else {
        glPolygonMode(GL_FRONT_AND_BACK, GL_FILL);
    }
}

void Context::setFaceCullMode(FaceCullMode mode) {
    if (isNoGpuMode()) {
        return;
    }
    if (mode == FaceCullMode::None) {
        glDisable(GL_CULL_FACE);
    } else {
        glEnable(GL_CULL_FACE);
        if (mode == FaceCullMode::Front) {
            glCullFace(GL_FRONT);
        } else {
            glCullFace(GL_BACK);
        }
    }
}

void Context::setBlendMode(BlendMode mode) {
    if (isNoGpuMode()) {
        return;
    }
    if (mode == BlendMode::None) {
        glDisable(GL_BLEND);
    } else {
        glEnable(GL_BLEND);
        switch (mode) {
        case BlendMode::Additive:
            glBlendEquationSeparate(GL_FUNC_ADD, GL_FUNC_ADD);
            glBlendFuncSeparate(GL_SRC_ALPHA, GL_ONE, GL_ONE, GL_ONE);
            break;
        case BlendMode::Lighten:
            glBlendEquationSeparate(GL_MAX, GL_FUNC_ADD);
            glBlendFuncSeparate(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA, GL_ONE, GL_ONE);
            break;
        case BlendMode::OIT_Transparent:
            glBlendEquationSeparate(GL_FUNC_ADD, GL_FUNC_ADD);
            glBlendFuncSeparate(GL_ONE, GL_ONE, GL_ZERO, GL_ONE_MINUS_SRC_ALPHA);
            break;
        case BlendMode::PremultipliedAlpha:
            glBlendEquationSeparate(GL_FUNC_ADD, GL_FUNC_ADD);
            glBlendFuncSeparate(GL_ONE, GL_ONE_MINUS_SRC_ALPHA, GL_ONE, GL_ONE_MINUS_SRC_ALPHA);
            break;
        case BlendMode::Normal:
        default:
            glBlendEquationSeparate(GL_FUNC_ADD, GL_FUNC_ADD);
            glBlendFuncSeparate(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA, GL_ONE, GL_ONE);
            break;
        }
    }
}

namespace {
std::atomic<bool> g_noGpuMode {false};
} // namespace

bool isNoGpuMode() noexcept {
    return g_noGpuMode.load(std::memory_order_relaxed);
}

void setNoGpuMode(bool enabled) noexcept {
    g_noGpuMode.store(enabled, std::memory_order_relaxed);
}

} // namespace graphics

} // namespace reone
