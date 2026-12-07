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

#include "reone/scene/render/vkrt.h"

#if defined(_WIN32) && defined(REONE_HAVE_VULKAN_RT)

#ifndef NOMINMAX
#define NOMINMAX
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#define VK_NO_PROTOTYPES
#define VK_USE_PLATFORM_WIN32_KHR
#include <windows.h>
#ifdef near
#undef near
#endif
#ifdef far
#undef far
#endif
#include <vulkan/vulkan.h>

#include "SDL3/SDL_video.h"

#include "reone/graphics/dxtutil.h"
#include "reone/graphics/mesh.h"
#include "reone/graphics/model.h"
#include "reone/graphics/modelnode.h"
#include "reone/graphics/texture.h"
#include "reone/scene/node/light.h"
#include "reone/scene/node/mesh.h"
#include "reone/scene/node/model.h"
#include "reone/scene/render/pipeline.h"
#include "reone/system/logutil.h"

#include "vkrt_shaders_spv.h"

#include <chrono>
#include <cmath>
#include <sstream>

namespace reone {

namespace scene {

namespace {

constexpr uint32_t kMaxTextures = 2048;
constexpr uint32_t kMaxLights = 64;
constexpr uint32_t kMaxInstances = 4096;

constexpr GLenum kGlHandleTypeOpaqueWin32 = 0x9587;
constexpr GLenum kGlDedicatedMemoryObject = 0x9581;
constexpr GLenum kGlDeviceUuidExt = 0x9597;
constexpr GLenum kGlLayoutGeneralExt = 0x958D;
constexpr GLenum kGlLayoutColorAttachmentExt = 0x958E;
constexpr GLenum kGlLayoutShaderReadOnlyExt = 0x958F;
constexpr GLenum kGlRgba32f = 0x8814;
constexpr GLenum kGlRgba16f = 0x881A;

struct alignas(16) RtVertexGpu {
    glm::vec4 pos_u {0.0f};
    glm::vec4 norm_v {0.0f};
};
static_assert(sizeof(RtVertexGpu) == 32, "RtVertexGpu size must match vkrt_trace.comp");

struct alignas(16) RtLightGpu {
    glm::vec4 pos_isDir {0.0f};
    glm::vec4 color_mult {0.0f};
    glm::vec4 params {0.0f};
};
static_assert(sizeof(RtLightGpu) == 48, "RtLightGpu size must match vkrt_trace.comp");

struct alignas(16) RtInstanceGpu {
    uint64_t vertexAddr {0};
    uint64_t indexAddr {0};
    uint32_t texIndex {0};
    uint32_t flags {0};
    float roughness {0.65f};
    float metallic {0.0f};
    glm::vec4 emissiveColor {0.0f};
    glm::vec4 uvOffset {0.0f};
    glm::mat4 normalMat {1.0f};
};
static_assert(sizeof(RtInstanceGpu) == 128, "RtInstanceGpu size must match vkrt_trace.comp");

struct alignas(16) SceneUboGpu {
    glm::mat4 viewProj {1.0f};
    glm::mat4 prevViewProj {1.0f};
    glm::vec4 cameraPos_frame {0.0f};
    glm::vec4 ambientColor_numLights {0.0f};
    glm::vec4 fogColor_enabled {0.0f};
    glm::vec4 fogParams_res {0.0f};
    glm::vec4 skyColor_flags {0.0f};
};
static_assert(sizeof(SceneUboGpu) == 208, "SceneUboGpu size must match vkrt_trace.comp");

struct AtrousPushGpu {
    int32_t width {0};
    int32_t height {0};
    int32_t stepSize {1};
    int32_t passIndex {0};
};
static_assert(sizeof(AtrousPushGpu) == 16, "AtrousPushGpu size must match vkrt_atrous.comp");

glm::vec3 srgbToLinear(const glm::vec3 &c) {
    return glm::pow(glm::max(c, glm::vec3(0.0f)), glm::vec3(2.2f));
}

float srgbLuma(const glm::vec3 &c) {
    return glm::dot(c, glm::vec3(0.2126f, 0.7152f, 0.0722f));
}

using GlGetUnsignedByteiVProc = void(APIENTRY *)(GLenum, GLuint, GLubyte *);
using GlCreateMemoryObjectsProc = void(APIENTRY *)(GLsizei, GLuint *);
using GlDeleteMemoryObjectsProc = void(APIENTRY *)(GLsizei, const GLuint *);
using GlMemoryObjectParameterivProc = void(APIENTRY *)(GLuint, GLenum, const GLint *);
using GlImportMemoryWin32HandleProc = void(APIENTRY *)(GLuint, uint64_t, GLenum, void *);
using GlTexStorageMem2DProc = void(APIENTRY *)(GLenum, GLsizei, GLenum, GLsizei, GLsizei, GLuint, uint64_t);
using GlGenSemaphoresProc = void(APIENTRY *)(GLsizei, GLuint *);
using GlDeleteSemaphoresProc = void(APIENTRY *)(GLsizei, const GLuint *);
using GlImportSemaphoreWin32HandleProc = void(APIENTRY *)(GLuint, GLenum, void *);
using GlSignalSemaphoreProc = void(APIENTRY *)(GLuint, GLuint, const GLuint *, GLuint, const GLuint *, const GLenum *);
using GlWaitSemaphoreProc = void(APIENTRY *)(GLuint, GLuint, const GLuint *, GLuint, const GLuint *, const GLenum *);

struct GlInteropProcs {
    GlGetUnsignedByteiVProc getUnsignedBytei_v {nullptr};
    GlCreateMemoryObjectsProc createMemoryObjects {nullptr};
    GlDeleteMemoryObjectsProc deleteMemoryObjects {nullptr};
    GlMemoryObjectParameterivProc memoryObjectParameteriv {nullptr};
    GlImportMemoryWin32HandleProc importMemoryWin32Handle {nullptr};
    GlTexStorageMem2DProc texStorageMem2D {nullptr};
    GlGenSemaphoresProc genSemaphores {nullptr};
    GlDeleteSemaphoresProc deleteSemaphores {nullptr};
    GlImportSemaphoreWin32HandleProc importSemaphoreWin32Handle {nullptr};
    GlSignalSemaphoreProc signalSemaphore {nullptr};
    GlWaitSemaphoreProc waitSemaphore {nullptr};

    bool load() {
        if (!SDL_GL_ExtensionSupported("GL_EXT_memory_object") ||
            !SDL_GL_ExtensionSupported("GL_EXT_memory_object_win32") ||
            !SDL_GL_ExtensionSupported("GL_EXT_semaphore") ||
            !SDL_GL_ExtensionSupported("GL_EXT_semaphore_win32")) {
            return false;
        }
        getUnsignedBytei_v = reinterpret_cast<GlGetUnsignedByteiVProc>(SDL_GL_GetProcAddress("glGetUnsignedBytei_vEXT"));
        createMemoryObjects = reinterpret_cast<GlCreateMemoryObjectsProc>(SDL_GL_GetProcAddress("glCreateMemoryObjectsEXT"));
        deleteMemoryObjects = reinterpret_cast<GlDeleteMemoryObjectsProc>(SDL_GL_GetProcAddress("glDeleteMemoryObjectsEXT"));
        memoryObjectParameteriv = reinterpret_cast<GlMemoryObjectParameterivProc>(SDL_GL_GetProcAddress("glMemoryObjectParameterivEXT"));
        importMemoryWin32Handle = reinterpret_cast<GlImportMemoryWin32HandleProc>(SDL_GL_GetProcAddress("glImportMemoryWin32HandleEXT"));
        texStorageMem2D = reinterpret_cast<GlTexStorageMem2DProc>(SDL_GL_GetProcAddress("glTexStorageMem2DEXT"));
        genSemaphores = reinterpret_cast<GlGenSemaphoresProc>(SDL_GL_GetProcAddress("glGenSemaphoresEXT"));
        deleteSemaphores = reinterpret_cast<GlDeleteSemaphoresProc>(SDL_GL_GetProcAddress("glDeleteSemaphoresEXT"));
        importSemaphoreWin32Handle = reinterpret_cast<GlImportSemaphoreWin32HandleProc>(SDL_GL_GetProcAddress("glImportSemaphoreWin32HandleEXT"));
        signalSemaphore = reinterpret_cast<GlSignalSemaphoreProc>(SDL_GL_GetProcAddress("glSignalSemaphoreEXT"));
        waitSemaphore = reinterpret_cast<GlWaitSemaphoreProc>(SDL_GL_GetProcAddress("glWaitSemaphoreEXT"));
        return getUnsignedBytei_v && createMemoryObjects && deleteMemoryObjects &&
               memoryObjectParameteriv && importMemoryWin32Handle && texStorageMem2D &&
               genSemaphores && deleteSemaphores && importSemaphoreWin32Handle &&
               signalSemaphore && waitSemaphore;
    }
};

struct VkApi {
    HMODULE dll {nullptr};
    PFN_vkGetInstanceProcAddr getInstanceProcAddr {nullptr};
    PFN_vkCreateInstance createInstance {nullptr};

    PFN_vkDestroyInstance destroyInstance {nullptr};
    PFN_vkEnumeratePhysicalDevices enumeratePhysicalDevices {nullptr};
    PFN_vkGetPhysicalDeviceProperties getPhysicalDeviceProperties {nullptr};
    PFN_vkGetPhysicalDeviceProperties2 getPhysicalDeviceProperties2 {nullptr};
    PFN_vkGetPhysicalDeviceFeatures2 getPhysicalDeviceFeatures2 {nullptr};
    PFN_vkGetPhysicalDeviceMemoryProperties getPhysicalDeviceMemoryProperties {nullptr};
    PFN_vkGetPhysicalDeviceQueueFamilyProperties getPhysicalDeviceQueueFamilyProperties {nullptr};
    PFN_vkEnumerateDeviceExtensionProperties enumerateDeviceExtensionProperties {nullptr};
    PFN_vkCreateDevice createDevice {nullptr};
    PFN_vkGetDeviceProcAddr getDeviceProcAddr {nullptr};

    PFN_vkDestroyDevice destroyDevice {nullptr};
    PFN_vkDeviceWaitIdle deviceWaitIdle {nullptr};
    PFN_vkGetDeviceQueue getDeviceQueue {nullptr};
    PFN_vkQueueSubmit queueSubmit {nullptr};
    PFN_vkQueueWaitIdle queueWaitIdle {nullptr};

    PFN_vkCreateCommandPool createCommandPool {nullptr};
    PFN_vkDestroyCommandPool destroyCommandPool {nullptr};
    PFN_vkAllocateCommandBuffers allocateCommandBuffers {nullptr};
    PFN_vkFreeCommandBuffers freeCommandBuffers {nullptr};
    PFN_vkBeginCommandBuffer beginCommandBuffer {nullptr};
    PFN_vkEndCommandBuffer endCommandBuffer {nullptr};
    PFN_vkResetCommandBuffer resetCommandBuffer {nullptr};

    PFN_vkCreateFence createFence {nullptr};
    PFN_vkDestroyFence destroyFence {nullptr};
    PFN_vkWaitForFences waitForFences {nullptr};
    PFN_vkResetFences resetFences {nullptr};

    PFN_vkCreateSemaphore createSemaphore {nullptr};
    PFN_vkDestroySemaphore destroySemaphore {nullptr};
    PFN_vkGetSemaphoreWin32HandleKHR getSemaphoreWin32HandleKHR {nullptr};

    PFN_vkCreateBuffer createBuffer {nullptr};
    PFN_vkDestroyBuffer destroyBuffer {nullptr};
    PFN_vkGetBufferMemoryRequirements getBufferMemoryRequirements {nullptr};
    PFN_vkBindBufferMemory bindBufferMemory {nullptr};
    PFN_vkGetBufferDeviceAddress getBufferDeviceAddress {nullptr};

    PFN_vkAllocateMemory allocateMemory {nullptr};
    PFN_vkFreeMemory freeMemory {nullptr};
    PFN_vkMapMemory mapMemory {nullptr};
    PFN_vkUnmapMemory unmapMemory {nullptr};

    PFN_vkCreateImage createImage {nullptr};
    PFN_vkDestroyImage destroyImage {nullptr};
    PFN_vkGetImageMemoryRequirements getImageMemoryRequirements {nullptr};
    PFN_vkBindImageMemory bindImageMemory {nullptr};
    PFN_vkGetMemoryWin32HandleKHR getMemoryWin32HandleKHR {nullptr};
    PFN_vkCreateImageView createImageView {nullptr};
    PFN_vkDestroyImageView destroyImageView {nullptr};
    PFN_vkCreateSampler createSampler {nullptr};
    PFN_vkDestroySampler destroySampler {nullptr};

    PFN_vkCreateShaderModule createShaderModule {nullptr};
    PFN_vkDestroyShaderModule destroyShaderModule {nullptr};
    PFN_vkCreateDescriptorSetLayout createDescriptorSetLayout {nullptr};
    PFN_vkDestroyDescriptorSetLayout destroyDescriptorSetLayout {nullptr};
    PFN_vkCreateDescriptorPool createDescriptorPool {nullptr};
    PFN_vkDestroyDescriptorPool destroyDescriptorPool {nullptr};
    PFN_vkAllocateDescriptorSets allocateDescriptorSets {nullptr};
    PFN_vkUpdateDescriptorSets updateDescriptorSets {nullptr};
    PFN_vkCreatePipelineLayout createPipelineLayout {nullptr};
    PFN_vkDestroyPipelineLayout destroyPipelineLayout {nullptr};
    PFN_vkCreateComputePipelines createComputePipelines {nullptr};
    PFN_vkDestroyPipeline destroyPipeline {nullptr};

    PFN_vkCmdBindPipeline cmdBindPipeline {nullptr};
    PFN_vkCmdBindDescriptorSets cmdBindDescriptorSets {nullptr};
    PFN_vkCmdPushConstants cmdPushConstants {nullptr};
    PFN_vkCmdDispatch cmdDispatch {nullptr};
    PFN_vkCmdPipelineBarrier cmdPipelineBarrier {nullptr};
    PFN_vkCmdCopyBufferToImage cmdCopyBufferToImage {nullptr};
    PFN_vkCmdClearColorImage cmdClearColorImage {nullptr};

    PFN_vkGetAccelerationStructureBuildSizesKHR getAccelerationStructureBuildSizesKHR {nullptr};
    PFN_vkCreateAccelerationStructureKHR createAccelerationStructureKHR {nullptr};
    PFN_vkDestroyAccelerationStructureKHR destroyAccelerationStructureKHR {nullptr};
    PFN_vkGetAccelerationStructureDeviceAddressKHR getAccelerationStructureDeviceAddressKHR {nullptr};
    PFN_vkCmdBuildAccelerationStructuresKHR cmdBuildAccelerationStructuresKHR {nullptr};

    bool loadGlobal() {
        dll = LoadLibraryA("vulkan-1.dll");
        if (!dll) {
            return false;
        }
        getInstanceProcAddr = reinterpret_cast<PFN_vkGetInstanceProcAddr>(GetProcAddress(dll, "vkGetInstanceProcAddr"));
        if (!getInstanceProcAddr) {
            return false;
        }
        createInstance = reinterpret_cast<PFN_vkCreateInstance>(getInstanceProcAddr(nullptr, "vkCreateInstance"));
        return createInstance != nullptr;
    }

    bool loadInstance(VkInstance instance) {
#define VK_INST_FN(field, name) \
    field = reinterpret_cast<decltype(field)>(getInstanceProcAddr(instance, name)); \
    if (!field) return false
        VK_INST_FN(destroyInstance, "vkDestroyInstance");
        VK_INST_FN(enumeratePhysicalDevices, "vkEnumeratePhysicalDevices");
        VK_INST_FN(getPhysicalDeviceProperties, "vkGetPhysicalDeviceProperties");
        VK_INST_FN(getPhysicalDeviceProperties2, "vkGetPhysicalDeviceProperties2");
        VK_INST_FN(getPhysicalDeviceFeatures2, "vkGetPhysicalDeviceFeatures2");
        VK_INST_FN(getPhysicalDeviceMemoryProperties, "vkGetPhysicalDeviceMemoryProperties");
        VK_INST_FN(getPhysicalDeviceQueueFamilyProperties, "vkGetPhysicalDeviceQueueFamilyProperties");
        VK_INST_FN(enumerateDeviceExtensionProperties, "vkEnumerateDeviceExtensionProperties");
        VK_INST_FN(createDevice, "vkCreateDevice");
        VK_INST_FN(getDeviceProcAddr, "vkGetDeviceProcAddr");
#undef VK_INST_FN
        return true;
    }

    bool loadDevice(VkDevice device, bool withGlInterop, std::string &missingFn) {
#define VK_DEV_FN(field, name) \
    field = reinterpret_cast<decltype(field)>(getDeviceProcAddr(device, name)); \
    if (!field) { \
        missingFn = name; \
        return false; \
    }
        VK_DEV_FN(destroyDevice, "vkDestroyDevice");
        VK_DEV_FN(deviceWaitIdle, "vkDeviceWaitIdle");
        VK_DEV_FN(getDeviceQueue, "vkGetDeviceQueue");
        VK_DEV_FN(queueSubmit, "vkQueueSubmit");
        VK_DEV_FN(queueWaitIdle, "vkQueueWaitIdle");
        VK_DEV_FN(createCommandPool, "vkCreateCommandPool");
        VK_DEV_FN(destroyCommandPool, "vkDestroyCommandPool");
        VK_DEV_FN(allocateCommandBuffers, "vkAllocateCommandBuffers");
        VK_DEV_FN(freeCommandBuffers, "vkFreeCommandBuffers");
        VK_DEV_FN(beginCommandBuffer, "vkBeginCommandBuffer");
        VK_DEV_FN(endCommandBuffer, "vkEndCommandBuffer");
        VK_DEV_FN(resetCommandBuffer, "vkResetCommandBuffer");
        VK_DEV_FN(createFence, "vkCreateFence");
        VK_DEV_FN(destroyFence, "vkDestroyFence");
        VK_DEV_FN(waitForFences, "vkWaitForFences");
        VK_DEV_FN(resetFences, "vkResetFences");
        VK_DEV_FN(createSemaphore, "vkCreateSemaphore");
        VK_DEV_FN(destroySemaphore, "vkDestroySemaphore");
        if (withGlInterop) {
            VK_DEV_FN(getSemaphoreWin32HandleKHR, "vkGetSemaphoreWin32HandleKHR");
        }
        VK_DEV_FN(createBuffer, "vkCreateBuffer");
        VK_DEV_FN(destroyBuffer, "vkDestroyBuffer");
        VK_DEV_FN(getBufferMemoryRequirements, "vkGetBufferMemoryRequirements");
        VK_DEV_FN(bindBufferMemory, "vkBindBufferMemory");
        getBufferDeviceAddress = reinterpret_cast<decltype(getBufferDeviceAddress)>(
            getDeviceProcAddr(device, "vkGetBufferDeviceAddress"));
        if (!getBufferDeviceAddress) {
            VK_DEV_FN(getBufferDeviceAddress, "vkGetBufferDeviceAddressKHR");
        }
        VK_DEV_FN(allocateMemory, "vkAllocateMemory");
        VK_DEV_FN(freeMemory, "vkFreeMemory");
        VK_DEV_FN(mapMemory, "vkMapMemory");
        VK_DEV_FN(unmapMemory, "vkUnmapMemory");
        VK_DEV_FN(createImage, "vkCreateImage");
        VK_DEV_FN(destroyImage, "vkDestroyImage");
        VK_DEV_FN(getImageMemoryRequirements, "vkGetImageMemoryRequirements");
        VK_DEV_FN(bindImageMemory, "vkBindImageMemory");
        if (withGlInterop) {
            VK_DEV_FN(getMemoryWin32HandleKHR, "vkGetMemoryWin32HandleKHR");
        }
        VK_DEV_FN(createImageView, "vkCreateImageView");
        VK_DEV_FN(destroyImageView, "vkDestroyImageView");
        VK_DEV_FN(createSampler, "vkCreateSampler");
        VK_DEV_FN(destroySampler, "vkDestroySampler");
        VK_DEV_FN(createShaderModule, "vkCreateShaderModule");
        VK_DEV_FN(destroyShaderModule, "vkDestroyShaderModule");
        VK_DEV_FN(createDescriptorSetLayout, "vkCreateDescriptorSetLayout");
        VK_DEV_FN(destroyDescriptorSetLayout, "vkDestroyDescriptorSetLayout");
        VK_DEV_FN(createDescriptorPool, "vkCreateDescriptorPool");
        VK_DEV_FN(destroyDescriptorPool, "vkDestroyDescriptorPool");
        VK_DEV_FN(allocateDescriptorSets, "vkAllocateDescriptorSets");
        VK_DEV_FN(updateDescriptorSets, "vkUpdateDescriptorSets");
        VK_DEV_FN(createPipelineLayout, "vkCreatePipelineLayout");
        VK_DEV_FN(destroyPipelineLayout, "vkDestroyPipelineLayout");
        VK_DEV_FN(createComputePipelines, "vkCreateComputePipelines");
        VK_DEV_FN(destroyPipeline, "vkDestroyPipeline");
        VK_DEV_FN(cmdBindPipeline, "vkCmdBindPipeline");
        VK_DEV_FN(cmdBindDescriptorSets, "vkCmdBindDescriptorSets");
        VK_DEV_FN(cmdPushConstants, "vkCmdPushConstants");
        VK_DEV_FN(cmdDispatch, "vkCmdDispatch");
        VK_DEV_FN(cmdPipelineBarrier, "vkCmdPipelineBarrier");
        VK_DEV_FN(cmdCopyBufferToImage, "vkCmdCopyBufferToImage");
        VK_DEV_FN(cmdClearColorImage, "vkCmdClearColorImage");
        VK_DEV_FN(getAccelerationStructureBuildSizesKHR, "vkGetAccelerationStructureBuildSizesKHR");
        VK_DEV_FN(createAccelerationStructureKHR, "vkCreateAccelerationStructureKHR");
        VK_DEV_FN(destroyAccelerationStructureKHR, "vkDestroyAccelerationStructureKHR");
        VK_DEV_FN(getAccelerationStructureDeviceAddressKHR, "vkGetAccelerationStructureDeviceAddressKHR");
        VK_DEV_FN(cmdBuildAccelerationStructuresKHR, "vkCmdBuildAccelerationStructuresKHR");
#undef VK_DEV_FN
        return true;
    }

    void unload() {
        if (dll) {
            FreeLibrary(dll);
            dll = nullptr;
        }
    }
};

struct GpuBuffer {
    VkBuffer buffer {VK_NULL_HANDLE};
    VkDeviceMemory memory {VK_NULL_HANDLE};
    VkDeviceAddress address {0};
    VkDeviceSize size {0};
    void *mapped {nullptr};
};

struct GpuImage {
    VkImage image {VK_NULL_HANDLE};
    VkDeviceMemory memory {VK_NULL_HANDLE};
    VkImageView view {VK_NULL_HANDLE};
    GLuint glMemory {0};
    GLuint glTexture {0};
    int width {0};
    int height {0};
    VkFormat format {VK_FORMAT_UNDEFINED};
};

struct BlasEntry {
    GpuBuffer vertexBuf;
    GpuBuffer indexBuf;
    GpuBuffer asBuf;
    VkAccelerationStructureKHR as {VK_NULL_HANDLE};
    VkDeviceAddress asAddr {0};
    uint32_t triangleCount {0};
};

struct TexEntry {
    GpuImage image;
    uint32_t slot {0};
    glm::vec3 avgSrgb {1.0f};
};

bool convertTextureToRgba8(const graphics::Texture &tex, std::vector<uint8_t> &outRgba, int &outW, int &outH, glm::vec3 &outAvgSrgb) {
    outW = tex.width();
    outH = tex.height();
    outAvgSrgb = glm::vec3(1.0f);
    if (outW <= 0 || outH <= 0 || tex.layers().empty() || !tex.layers().front().pixels) {
        return false;
    }
    const auto &pixels = *tex.layers().front().pixels;
    const size_t pixelCount = static_cast<size_t>(outW) * static_cast<size_t>(outH);
    outRgba.assign(pixelCount * 4, 255);

    auto fmt = tex.pixelFormat();
    if (fmt == graphics::PixelFormat::DXT1 || fmt == graphics::PixelFormat::DXT5) {
        bool isDxt5 = (fmt == graphics::PixelFormat::DXT5);
        size_t bw = static_cast<size_t>((outW + 3) / 4);
        size_t bh = static_cast<size_t>((outH + 3) / 4);
        size_t needBytes = bw * bh * (isDxt5 ? 16u : 8u);
        if (pixels.size() < needBytes) {
            return false;
        }
        std::vector<uint32_t> tmp(pixelCount, 0xffffffffu);
        if (isDxt5) {
            graphics::decompressDXT5(static_cast<uint32_t>(outW), static_cast<uint32_t>(outH),
                                     reinterpret_cast<const uint8_t *>(pixels.data()), tmp.data());
        } else {
            graphics::decompressDXT1(static_cast<uint32_t>(outW), static_cast<uint32_t>(outH),
                                     reinterpret_cast<const uint8_t *>(pixels.data()), tmp.data());
        }
        for (size_t i = 0; i < pixelCount; ++i) {
            uint32_t c = tmp[i];
            outRgba[4 * i + 0] = static_cast<uint8_t>((c >> 24) & 0xffu);
            outRgba[4 * i + 1] = static_cast<uint8_t>((c >> 16) & 0xffu);
            outRgba[4 * i + 2] = static_cast<uint8_t>((c >> 8) & 0xffu);
            outRgba[4 * i + 3] = static_cast<uint8_t>(c & 0xffu);
        }
    } else if (fmt == graphics::PixelFormat::RGBA8) {
        if (pixels.size() < pixelCount * 4) return false;
        std::memcpy(outRgba.data(), pixels.data(), pixelCount * 4);
    } else if (fmt == graphics::PixelFormat::BGRA8) {
        if (pixels.size() < pixelCount * 4) return false;
        const auto *src = reinterpret_cast<const uint8_t *>(pixels.data());
        for (size_t i = 0; i < pixelCount; ++i) {
            outRgba[4 * i + 0] = src[4 * i + 2];
            outRgba[4 * i + 1] = src[4 * i + 1];
            outRgba[4 * i + 2] = src[4 * i + 0];
            outRgba[4 * i + 3] = src[4 * i + 3];
        }
    } else if (fmt == graphics::PixelFormat::RGB8) {
        if (pixels.size() < pixelCount * 3) return false;
        const auto *src = reinterpret_cast<const uint8_t *>(pixels.data());
        for (size_t i = 0; i < pixelCount; ++i) {
            outRgba[4 * i + 0] = src[3 * i + 0];
            outRgba[4 * i + 1] = src[3 * i + 1];
            outRgba[4 * i + 2] = src[3 * i + 2];
            outRgba[4 * i + 3] = 255;
        }
    } else if (fmt == graphics::PixelFormat::BGR8) {
        if (pixels.size() < pixelCount * 3) return false;
        const auto *src = reinterpret_cast<const uint8_t *>(pixels.data());
        for (size_t i = 0; i < pixelCount; ++i) {
            outRgba[4 * i + 0] = src[3 * i + 2];
            outRgba[4 * i + 1] = src[3 * i + 1];
            outRgba[4 * i + 2] = src[3 * i + 0];
            outRgba[4 * i + 3] = 255;
        }
    } else if (fmt == graphics::PixelFormat::R8) {
        if (pixels.size() < pixelCount) return false;
        const auto *src = reinterpret_cast<const uint8_t *>(pixels.data());
        for (size_t i = 0; i < pixelCount; ++i) {
            outRgba[4 * i + 0] = src[i];
            outRgba[4 * i + 1] = src[i];
            outRgba[4 * i + 2] = src[i];
            outRgba[4 * i + 3] = 255;
        }
    } else {
        return false;
    }

    // Compute average saturated color (useful for lightsaber blade & fixture light estimation)
    glm::vec3 sum(0.0f);
    double wSum = 0.0;
    size_t step = std::max<size_t>(1, pixelCount / 1024);
    for (size_t i = 0; i < pixelCount; i += step) {
        float r = outRgba[4 * i + 0] / 255.0f;
        float g = outRgba[4 * i + 1] / 255.0f;
        float b = outRgba[4 * i + 2] / 255.0f;
        float mx = std::max({r, g, b});
        float mn = std::min({r, g, b});
        float sat = mx > 1e-3f ? (mx - mn) / mx : 0.0f;
        float w = 0.05f + sat * 2.0f * mx;
        sum += glm::vec3(r, g, b) * w;
        wSum += w;
    }
    if (wSum > 1e-4) {
        outAvgSrgb = sum / static_cast<float>(wSum);
    }
    return true;
}

} // namespace

struct VulkanRTContext::Impl {
    VkApi vk;
    GlInteropProcs gl;
    bool withGlInterop {false};
    bool ready {false};
    glm::ivec2 size {0};
    std::string gpuName;
    std::string error;

    VkInstance instance {VK_NULL_HANDLE};
    VkPhysicalDevice physDev {VK_NULL_HANDLE};
    VkPhysicalDeviceMemoryProperties memProps {};
    VkDeviceSize minScratchAlign {256};
    uint32_t queueFamily {0};
    VkDevice device {VK_NULL_HANDLE};
    VkQueue queue {VK_NULL_HANDLE};
    VkCommandPool cmdPool {VK_NULL_HANDLE};
    VkCommandBuffer cmdBuf {VK_NULL_HANDLE};
    VkCommandBuffer uploadCmdBuf {VK_NULL_HANDLE};
    VkFence renderFence {VK_NULL_HANDLE};
    VkFence uploadFence {VK_NULL_HANDLE};
    bool renderFenceSubmitted {false};

    VkSemaphore glDoneSem {VK_NULL_HANDLE};
    VkSemaphore vkDoneSem {VK_NULL_HANDLE};
    GLuint glDoneGlSem {0};
    GLuint vkDoneGlSem {0};

    // 5 interop images shared between GL and Vulkan
    GpuImage gbufPosRough;
    GpuImage gbufNormMetal;
    GpuImage gbufAlbedoLm;
    GpuImage gbufEmisGeom;
    GpuImage rtOutRadiance;

    // Internal denoiser images
    GpuImage rawTrace;
    GpuImage histRadiance[2];
    GpuImage histPosRough[2];
    GpuImage histNormAge[2];
    GpuImage atrousPing;
    GpuImage atrousPong;
    int histCur {0};

    // Descriptors & compute pipelines
    VkSampler texSampler {VK_NULL_HANDLE};
    VkDescriptorPool descPool {VK_NULL_HANDLE};

    VkDescriptorSetLayout traceSetLayout {VK_NULL_HANDLE};
    VkDescriptorSet traceSet {VK_NULL_HANDLE};
    VkPipelineLayout tracePipeLayout {VK_NULL_HANDLE};
    VkPipeline tracePipeline {VK_NULL_HANDLE};

    VkDescriptorSetLayout temporalSetLayout {VK_NULL_HANDLE};
    VkDescriptorSet temporalSets[2] {VK_NULL_HANDLE, VK_NULL_HANDLE};
    VkPipelineLayout temporalPipeLayout {VK_NULL_HANDLE};
    VkPipeline temporalPipeline {VK_NULL_HANDLE};

    VkDescriptorSetLayout atrousSetLayout {VK_NULL_HANDLE};
    VkDescriptorSet atrousSets[3] {VK_NULL_HANDLE, VK_NULL_HANDLE, VK_NULL_HANDLE};
    VkPipelineLayout atrousPipeLayout {VK_NULL_HANDLE};
    VkPipeline atrousPipeline {VK_NULL_HANDLE};

    // Host-mapped / device buffers
    GpuBuffer sceneUbo;
    GpuBuffer lightsBuf;
    GpuBuffer instancesBuf;
    GpuBuffer tlasInstancesBuf;
    GpuBuffer tlasScratchBuf;
    GpuBuffer tlasBuf;
    VkAccelerationStructureKHR tlas {VK_NULL_HANDLE};

    GpuBuffer blasScratchBuf;
    GpuBuffer stagingBuf;
    std::vector<BlasEntry> dynBlasPool;
    uint32_t dynBlasUsed {0};

    std::unordered_map<const graphics::Mesh *, BlasEntry> staticBlasCache;
    std::unordered_map<const graphics::Texture *, TexEntry> texCache;
    GpuImage defaultWhiteTex;
    uint32_t nextTexSlot {1};

    // Previous-frame temporal state & stats
    glm::mat4 prevViewProj {1.0f};
    uint64_t frameIndex {0};
    double lastTraceMs {0.0};
    uint32_t lastTlasInstances {0};
    uint32_t lastTriangles {0};
    uint32_t lastSceneLights {0};
    uint32_t lastSaberLights {0};
    uint32_t lastEmissiveLights {0};

    uint32_t findMemType(uint32_t typeBits, VkMemoryPropertyFlags desired) const {
        for (uint32_t i = 0; i < memProps.memoryTypeCount; ++i) {
            if ((typeBits & (1u << i)) && (memProps.memoryTypes[i].propertyFlags & desired) == desired) {
                return i;
            }
        }
        return UINT32_MAX;
    }

    bool createBuffer(VkDeviceSize sz, VkBufferUsageFlags usage, VkMemoryPropertyFlags memFlags,
                      bool deviceAddr, GpuBuffer &out, std::string &err) {
        destroyBuffer(out);
        if (sz == 0) sz = 16;
        VkBufferCreateInfo bci {VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO};
        bci.size = sz;
        bci.usage = usage | (deviceAddr ? VK_BUFFER_USAGE_SHADER_DEVICE_ADDRESS_BIT : 0);
        bci.sharingMode = VK_SHARING_MODE_EXCLUSIVE;
        if (vk.createBuffer(device, &bci, nullptr, &out.buffer) != VK_SUCCESS) {
            err = "vkCreateBuffer failed";
            return false;
        }
        VkMemoryRequirements req {};
        vk.getBufferMemoryRequirements(device, out.buffer, &req);
        uint32_t memType = findMemType(req.memoryTypeBits, memFlags);
        if (memType == UINT32_MAX) {
            err = "No suitable memory type for buffer";
            destroyBuffer(out);
            return false;
        }
        VkMemoryAllocateFlagsInfo flagsInfo {VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_FLAGS_INFO};
        flagsInfo.flags = VK_MEMORY_ALLOCATE_DEVICE_ADDRESS_BIT;
        VkMemoryAllocateInfo mai {VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO};
        mai.pNext = deviceAddr ? &flagsInfo : nullptr;
        mai.allocationSize = req.size;
        mai.memoryTypeIndex = memType;
        if (vk.allocateMemory(device, &mai, nullptr, &out.memory) != VK_SUCCESS) {
            err = "vkAllocateMemory failed for buffer";
            destroyBuffer(out);
            return false;
        }
        if (vk.bindBufferMemory(device, out.buffer, out.memory, 0) != VK_SUCCESS) {
            err = "vkBindBufferMemory failed";
            destroyBuffer(out);
            return false;
        }
        out.size = sz;
        if (memFlags & VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT) {
            if (vk.mapMemory(device, out.memory, 0, sz, 0, &out.mapped) != VK_SUCCESS) {
                err = "vkMapMemory failed";
                destroyBuffer(out);
                return false;
            }
        }
        if (deviceAddr) {
            VkBufferDeviceAddressInfo bdai {VK_STRUCTURE_TYPE_BUFFER_DEVICE_ADDRESS_INFO};
            bdai.buffer = out.buffer;
            out.address = vk.getBufferDeviceAddress(device, &bdai);
        }
        return true;
    }

    void destroyBuffer(GpuBuffer &buf) {
        if (buf.mapped && buf.memory != VK_NULL_HANDLE) {
            vk.unmapMemory(device, buf.memory);
            buf.mapped = nullptr;
        }
        if (buf.buffer != VK_NULL_HANDLE) {
            vk.destroyBuffer(device, buf.buffer, nullptr);
            buf.buffer = VK_NULL_HANDLE;
        }
        if (buf.memory != VK_NULL_HANDLE) {
            vk.freeMemory(device, buf.memory, nullptr);
            buf.memory = VK_NULL_HANDLE;
        }
        buf.address = 0;
        buf.size = 0;
    }

    bool ensureScratch(GpuBuffer &buf, VkDeviceSize needed, std::string &err) {
        VkDeviceSize aligned = ((needed + 255) / 256) * 256;
        if (buf.buffer != VK_NULL_HANDLE && buf.size >= aligned) {
            return true;
        }
        return createBuffer(
            std::max<VkDeviceSize>(aligned, 4 * 1024 * 1024),
            VK_BUFFER_USAGE_STORAGE_BUFFER_BIT | VK_BUFFER_USAGE_SHADER_DEVICE_ADDRESS_BIT,
            VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT,
            true,
            buf,
            err);
    }

    bool createImage(int w, int h, VkFormat fmt, VkImageUsageFlags usage,
                     bool sharedWithGl, GLenum glInternalFmt, GLenum glFilter,
                     GpuImage &out, std::string &err) {
        destroyImage(out);
        VkExternalMemoryImageCreateInfo extImg {VK_STRUCTURE_TYPE_EXTERNAL_MEMORY_IMAGE_CREATE_INFO};
        extImg.handleTypes = VK_EXTERNAL_MEMORY_HANDLE_TYPE_OPAQUE_WIN32_BIT;

        VkImageCreateInfo ici {VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO};
        ici.pNext = sharedWithGl ? &extImg : nullptr;
        ici.imageType = VK_IMAGE_TYPE_2D;
        ici.format = fmt;
        ici.extent = {static_cast<uint32_t>(w), static_cast<uint32_t>(h), 1};
        ici.mipLevels = 1;
        ici.arrayLayers = 1;
        ici.samples = VK_SAMPLE_COUNT_1_BIT;
        ici.tiling = VK_IMAGE_TILING_OPTIMAL;
        ici.usage = usage;
        ici.sharingMode = VK_SHARING_MODE_EXCLUSIVE;
        ici.initialLayout = VK_IMAGE_LAYOUT_UNDEFINED;
        if (vk.createImage(device, &ici, nullptr, &out.image) != VK_SUCCESS) {
            err = "vkCreateImage failed";
            return false;
        }
        VkMemoryRequirements req {};
        vk.getImageMemoryRequirements(device, out.image, &req);
        uint32_t memType = findMemType(req.memoryTypeBits, VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT);
        if (memType == UINT32_MAX) {
            err = "No device-local memory type for image";
            destroyImage(out);
            return false;
        }

        VkExportMemoryAllocateInfo exportAlloc {VK_STRUCTURE_TYPE_EXPORT_MEMORY_ALLOCATE_INFO};
        exportAlloc.handleTypes = VK_EXTERNAL_MEMORY_HANDLE_TYPE_OPAQUE_WIN32_BIT;

        VkMemoryDedicatedAllocateInfo dedAlloc {VK_STRUCTURE_TYPE_MEMORY_DEDICATED_ALLOCATE_INFO};
        dedAlloc.pNext = sharedWithGl ? &exportAlloc : nullptr;
        dedAlloc.image = out.image;

        VkMemoryAllocateInfo mai {VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO};
        mai.pNext = &dedAlloc;
        mai.allocationSize = req.size;
        mai.memoryTypeIndex = memType;
        if (vk.allocateMemory(device, &mai, nullptr, &out.memory) != VK_SUCCESS) {
            err = "vkAllocateMemory failed for image";
            destroyImage(out);
            return false;
        }
        if (vk.bindImageMemory(device, out.image, out.memory, 0) != VK_SUCCESS) {
            err = "vkBindImageMemory failed";
            destroyImage(out);
            return false;
        }

        VkImageViewCreateInfo ivci {VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO};
        ivci.image = out.image;
        ivci.viewType = VK_IMAGE_VIEW_TYPE_2D;
        ivci.format = fmt;
        ivci.subresourceRange.aspectMask = VK_IMAGE_ASPECT_COLOR_BIT;
        ivci.subresourceRange.levelCount = 1;
        ivci.subresourceRange.layerCount = 1;
        if (vk.createImageView(device, &ivci, nullptr, &out.view) != VK_SUCCESS) {
            err = "vkCreateImageView failed";
            destroyImage(out);
            return false;
        }
        out.width = w;
        out.height = h;
        out.format = fmt;

        if (sharedWithGl) {
            VkMemoryGetWin32HandleInfoKHR hinfo {VK_STRUCTURE_TYPE_MEMORY_GET_WIN32_HANDLE_INFO_KHR};
            hinfo.memory = out.memory;
            hinfo.handleType = VK_EXTERNAL_MEMORY_HANDLE_TYPE_OPAQUE_WIN32_BIT;
            HANDLE handle = nullptr;
            if (vk.getMemoryWin32HandleKHR(device, &hinfo, &handle) != VK_SUCCESS || !handle) {
                err = "vkGetMemoryWin32HandleKHR failed";
                destroyImage(out);
                return false;
            }
            while (glGetError() != GL_NO_ERROR) {}
            gl.createMemoryObjects(1, &out.glMemory);
            GLint dedicated = GL_TRUE;
            gl.memoryObjectParameteriv(out.glMemory, kGlDedicatedMemoryObject, &dedicated);
            gl.importMemoryWin32Handle(out.glMemory, req.size, kGlHandleTypeOpaqueWin32, handle);
            GLenum glErr = glGetError();
            if (glErr != GL_NO_ERROR) {
                CloseHandle(handle);
                err = str(boost::format("glImportMemoryWin32HandleEXT failed: 0x%x") % glErr);
                destroyImage(out);
                return false;
            }
            // Note: GL owns handle after successful glImportMemoryWin32HandleEXT; do not CloseHandle.
            glGenTextures(1, &out.glTexture);
            glBindTexture(GL_TEXTURE_2D, out.glTexture);
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, static_cast<GLint>(glFilter));
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, static_cast<GLint>(glFilter));
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_BASE_LEVEL, 0);
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAX_LEVEL, 0);
            gl.texStorageMem2D(GL_TEXTURE_2D, 1, glInternalFmt, w, h, out.glMemory, 0);
            glBindTexture(GL_TEXTURE_2D, 0);
            glErr = glGetError();
            if (glErr != GL_NO_ERROR) {
                err = str(boost::format("glTexStorageMem2DEXT failed: 0x%x") % glErr);
                destroyImage(out);
                return false;
            }
        }
        return true;
    }

    void destroyImage(GpuImage &img) {
        if (img.glTexture) {
            glDeleteTextures(1, &img.glTexture);
            img.glTexture = 0;
        }
        if (img.glMemory && gl.deleteMemoryObjects) {
            gl.deleteMemoryObjects(1, &img.glMemory);
            img.glMemory = 0;
        }
        if (img.view != VK_NULL_HANDLE) {
            vk.destroyImageView(device, img.view, nullptr);
            img.view = VK_NULL_HANDLE;
        }
        if (img.image != VK_NULL_HANDLE) {
            vk.destroyImage(device, img.image, nullptr);
            img.image = VK_NULL_HANDLE;
        }
        if (img.memory != VK_NULL_HANDLE) {
            vk.freeMemory(device, img.memory, nullptr);
            img.memory = VK_NULL_HANDLE;
        }
        img.width = 0;
        img.height = 0;
    }

    void destroyBlas(BlasEntry &b) {
        if (b.as != VK_NULL_HANDLE) {
            vk.destroyAccelerationStructureKHR(device, b.as, nullptr);
            b.as = VK_NULL_HANDLE;
        }
        destroyBuffer(b.asBuf);
        destroyBuffer(b.vertexBuf);
        destroyBuffer(b.indexBuf);
        b.asAddr = 0;
        b.triangleCount = 0;
    }

    void cmdImageBarrier(VkCommandBuffer cb, VkImage img, VkImageLayout oldLayout, VkImageLayout newLayout,
                         VkAccessFlags srcAccess, VkAccessFlags dstAccess,
                         VkPipelineStageFlags srcStage, VkPipelineStageFlags dstStage) {
        VkImageMemoryBarrier b {VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER};
        b.oldLayout = oldLayout;
        b.newLayout = newLayout;
        b.srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
        b.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
        b.image = img;
        b.subresourceRange.aspectMask = VK_IMAGE_ASPECT_COLOR_BIT;
        b.subresourceRange.levelCount = 1;
        b.subresourceRange.layerCount = 1;
        b.srcAccessMask = srcAccess;
        b.dstAccessMask = dstAccess;
        vk.cmdPipelineBarrier(cb, srcStage, dstStage, 0, 0, nullptr, 0, nullptr, 1, &b);
    }

    void cmdMemoryBarrier(VkCommandBuffer cb, VkAccessFlags srcAccess, VkAccessFlags dstAccess,
                          VkPipelineStageFlags srcStage, VkPipelineStageFlags dstStage) {
        VkMemoryBarrier mb {VK_STRUCTURE_TYPE_MEMORY_BARRIER};
        mb.srcAccessMask = srcAccess;
        mb.dstAccessMask = dstAccess;
        vk.cmdPipelineBarrier(cb, srcStage, dstStage, 0, 1, &mb, 0, nullptr, 0, nullptr);
    }

    bool submitAndWaitUpload(VkCommandBuffer cb) {
        vk.resetFences(device, 1, &uploadFence);
        VkSubmitInfo si {VK_STRUCTURE_TYPE_SUBMIT_INFO};
        si.commandBufferCount = 1;
        si.pCommandBuffers = &cb;
        if (vk.queueSubmit(queue, 1, &si, uploadFence) != VK_SUCCESS) {
            return false;
        }
        return vk.waitForFences(device, 1, &uploadFence, VK_TRUE, 5000000000ULL) == VK_SUCCESS;
    }

    bool createShaderAndPipeline(const uint32_t *code, size_t codeBytes, VkDescriptorSetLayout setLayout,
                                 const VkPushConstantRange *pushRange, VkPipelineLayout &outPipeLayout,
                                 VkPipeline &outPipe, std::string &err) {
        VkShaderModuleCreateInfo smci {VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO};
        smci.codeSize = codeBytes;
        smci.pCode = code;
        VkShaderModule mod = VK_NULL_HANDLE;
        if (vk.createShaderModule(device, &smci, nullptr, &mod) != VK_SUCCESS) {
            err = "vkCreateShaderModule failed";
            return false;
        }

        VkPipelineLayoutCreateInfo plci {VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
        plci.setLayoutCount = 1;
        plci.pSetLayouts = &setLayout;
        plci.pushConstantRangeCount = pushRange ? 1u : 0u;
        plci.pPushConstantRanges = pushRange;
        if (vk.createPipelineLayout(device, &plci, nullptr, &outPipeLayout) != VK_SUCCESS) {
            vk.destroyShaderModule(device, mod, nullptr);
            err = "vkCreatePipelineLayout failed";
            return false;
        }

        VkComputePipelineCreateInfo cpci {VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO};
        cpci.stage.sType = VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO;
        cpci.stage.stage = VK_SHADER_STAGE_COMPUTE_BIT;
        cpci.stage.module = mod;
        cpci.stage.pName = "main";
        cpci.layout = outPipeLayout;
        VkResult res = vk.createComputePipelines(device, VK_NULL_HANDLE, 1, &cpci, nullptr, &outPipe);
        vk.destroyShaderModule(device, mod, nullptr);
        if (res != VK_SUCCESS) {
            err = str(boost::format("vkCreateComputePipelines failed (%d)") % static_cast<int>(res));
            return false;
        }
        return true;
    }

    bool uploadRgbaTexture(const uint8_t *rgba, int w, int h, GpuImage &outImg, std::string &err) {
        VkDeviceSize bytes = static_cast<VkDeviceSize>(w) * static_cast<VkDeviceSize>(h) * 4u;
        if (stagingBuf.buffer == VK_NULL_HANDLE || stagingBuf.size < bytes) {
            if (!createBuffer(std::max<VkDeviceSize>(bytes, 16 * 1024 * 1024),
                              VK_BUFFER_USAGE_TRANSFER_SRC_BIT,
                              VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT,
                              false, stagingBuf, err)) {
                return false;
            }
        }
        std::memcpy(stagingBuf.mapped, rgba, static_cast<size_t>(bytes));
        if (!createImage(w, h, VK_FORMAT_R8G8B8A8_UNORM,
                         VK_IMAGE_USAGE_TRANSFER_DST_BIT | VK_IMAGE_USAGE_SAMPLED_BIT,
                         false, 0, GL_LINEAR, outImg, err)) {
            return false;
        }
        vk.resetCommandBuffer(uploadCmdBuf, 0);
        VkCommandBufferBeginInfo bi {VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
        bi.flags = VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT;
        vk.beginCommandBuffer(uploadCmdBuf, &bi);
        cmdImageBarrier(uploadCmdBuf, outImg.image, VK_IMAGE_LAYOUT_UNDEFINED, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,
                        0, VK_ACCESS_TRANSFER_WRITE_BIT,
                        VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT);
        VkBufferImageCopy region {};
        region.imageSubresource.aspectMask = VK_IMAGE_ASPECT_COLOR_BIT;
        region.imageSubresource.layerCount = 1;
        region.imageExtent = {static_cast<uint32_t>(w), static_cast<uint32_t>(h), 1};
        vk.cmdCopyBufferToImage(uploadCmdBuf, stagingBuf.buffer, outImg.image, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, 1, &region);
        cmdImageBarrier(uploadCmdBuf, outImg.image, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL,
                        VK_ACCESS_TRANSFER_WRITE_BIT, VK_ACCESS_SHADER_READ_BIT,
                        VK_PIPELINE_STAGE_TRANSFER_BIT, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT);
        vk.endCommandBuffer(uploadCmdBuf);
        if (!submitAndWaitUpload(uploadCmdBuf)) {
            err = "submitAndWaitUpload failed for texture";
            destroyImage(outImg);
            return false;
        }
        return true;
    }

    uint32_t getOrUploadTexture(const graphics::Texture *tex) {
        if (!tex) return 0;
        auto it = texCache.find(tex);
        if (it != texCache.end()) {
            return it->second.slot;
        }
        if (nextTexSlot >= kMaxTextures) {
            return 0;
        }
        std::vector<uint8_t> rgba;
        int w = 0, h = 0;
        glm::vec3 avgSrgb(1.0f);
        if (!convertTextureToRgba8(*tex, rgba, w, h, avgSrgb)) {
            TexEntry fallback;
            fallback.slot = 0;
            fallback.avgSrgb = glm::vec3(1.0f);
            texCache.emplace(tex, std::move(fallback));
            return 0;
        }
        TexEntry entry;
        entry.slot = nextTexSlot;
        entry.avgSrgb = avgSrgb;
        std::string texErr;
        if (!uploadRgbaTexture(rgba.data(), w, h, entry.image, texErr)) {
            entry.slot = 0;
            texCache.emplace(tex, std::move(entry));
            return 0;
        }
        ++nextTexSlot;

        VkDescriptorImageInfo imgInfo {};
        imgInfo.sampler = texSampler;
        imgInfo.imageView = entry.image.view;
        imgInfo.imageLayout = VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL;
        VkWriteDescriptorSet write {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
        write.dstSet = traceSet;
        write.dstBinding = 9;
        write.dstArrayElement = entry.slot;
        write.descriptorCount = 1;
        write.descriptorType = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER;
        write.pImageInfo = &imgInfo;
        vk.updateDescriptorSets(device, 1, &write, 0, nullptr);

        uint32_t slot = entry.slot;
        texCache.emplace(tex, std::move(entry));
        return slot;
    }

    bool buildBlasData(const std::vector<RtVertexGpu> &verts, const std::vector<uint32_t> &indices,
                       bool fastTrace, BlasEntry &out, std::string &err) {
        if (verts.empty() || indices.size() < 3) {
            return false;
        }
        if (!createBuffer(verts.size() * sizeof(RtVertexGpu),
                          VK_BUFFER_USAGE_STORAGE_BUFFER_BIT | VK_BUFFER_USAGE_ACCELERATION_STRUCTURE_BUILD_INPUT_READ_ONLY_BIT_KHR,
                          VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT,
                          true, out.vertexBuf, err)) {
            return false;
        }
        std::memcpy(out.vertexBuf.mapped, verts.data(), verts.size() * sizeof(RtVertexGpu));

        if (!createBuffer(indices.size() * sizeof(uint32_t),
                          VK_BUFFER_USAGE_STORAGE_BUFFER_BIT | VK_BUFFER_USAGE_ACCELERATION_STRUCTURE_BUILD_INPUT_READ_ONLY_BIT_KHR,
                          VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT,
                          true, out.indexBuf, err)) {
            destroyBlas(out);
            return false;
        }
        std::memcpy(out.indexBuf.mapped, indices.data(), indices.size() * sizeof(uint32_t));

        uint32_t triCount = static_cast<uint32_t>(indices.size() / 3);
        out.triangleCount = triCount;

        VkAccelerationStructureGeometryTrianglesDataKHR tri {VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_GEOMETRY_TRIANGLES_DATA_KHR};
        tri.vertexFormat = VK_FORMAT_R32G32B32_SFLOAT;
        tri.vertexData.deviceAddress = out.vertexBuf.address;
        tri.vertexStride = sizeof(RtVertexGpu);
        tri.maxVertex = static_cast<uint32_t>(verts.size() - 1);
        tri.indexType = VK_INDEX_TYPE_UINT32;
        tri.indexData.deviceAddress = out.indexBuf.address;

        VkAccelerationStructureGeometryKHR geom {VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_GEOMETRY_KHR};
        geom.geometryType = VK_GEOMETRY_TYPE_TRIANGLES_KHR;
        geom.flags = VK_GEOMETRY_OPAQUE_BIT_KHR;
        geom.geometry.triangles = tri;

        VkAccelerationStructureBuildGeometryInfoKHR bgi {VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_BUILD_GEOMETRY_INFO_KHR};
        bgi.type = VK_ACCELERATION_STRUCTURE_TYPE_BOTTOM_LEVEL_KHR;
        bgi.flags = fastTrace ? VK_BUILD_ACCELERATION_STRUCTURE_PREFER_FAST_TRACE_BIT_KHR
                              : VK_BUILD_ACCELERATION_STRUCTURE_PREFER_FAST_BUILD_BIT_KHR;
        bgi.geometryCount = 1;
        bgi.pGeometries = &geom;

        VkAccelerationStructureBuildSizesInfoKHR sizes {VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_BUILD_SIZES_INFO_KHR};
        vk.getAccelerationStructureBuildSizesKHR(device, VK_ACCELERATION_STRUCTURE_BUILD_TYPE_DEVICE_KHR, &bgi, &triCount, &sizes);

        if (!createBuffer(sizes.accelerationStructureSize,
                          VK_BUFFER_USAGE_ACCELERATION_STRUCTURE_STORAGE_BIT_KHR,
                          VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT,
                          true, out.asBuf, err)) {
            destroyBlas(out);
            return false;
        }
        if (!ensureScratch(blasScratchBuf, sizes.buildScratchSize, err)) {
            destroyBlas(out);
            return false;
        }

        VkAccelerationStructureCreateInfoKHR asci {VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_CREATE_INFO_KHR};
        asci.buffer = out.asBuf.buffer;
        asci.size = sizes.accelerationStructureSize;
        asci.type = VK_ACCELERATION_STRUCTURE_TYPE_BOTTOM_LEVEL_KHR;
        if (vk.createAccelerationStructureKHR(device, &asci, nullptr, &out.as) != VK_SUCCESS) {
            err = "vkCreateAccelerationStructureKHR (BLAS) failed";
            destroyBlas(out);
            return false;
        }

        bgi.mode = VK_BUILD_ACCELERATION_STRUCTURE_MODE_BUILD_KHR;
        bgi.dstAccelerationStructure = out.as;
        bgi.scratchData.deviceAddress = ((blasScratchBuf.address + minScratchAlign - 1) / minScratchAlign) * minScratchAlign;

        VkAccelerationStructureBuildRangeInfoKHR range {};
        range.primitiveCount = triCount;
        const VkAccelerationStructureBuildRangeInfoKHR *pRange = &range;

        vk.resetCommandBuffer(uploadCmdBuf, 0);
        VkCommandBufferBeginInfo bi {VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
        bi.flags = VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT;
        vk.beginCommandBuffer(uploadCmdBuf, &bi);
        vk.cmdBuildAccelerationStructuresKHR(uploadCmdBuf, 1, &bgi, &pRange);
        vk.endCommandBuffer(uploadCmdBuf);
        if (!submitAndWaitUpload(uploadCmdBuf)) {
            err = "BLAS build submit failed";
            destroyBlas(out);
            return false;
        }

        VkAccelerationStructureDeviceAddressInfoKHR dai {VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_DEVICE_ADDRESS_INFO_KHR};
        dai.accelerationStructure = out.as;
        out.asAddr = vk.getAccelerationStructureDeviceAddressKHR(device, &dai);
        return true;
    }

    const BlasEntry *getOrBuildStaticBlas(const graphics::Mesh &mesh) {
        auto it = staticBlasCache.find(&mesh);
        if (it != staticBlasCache.end()) {
            return &it->second;
        }
        const auto &srcVerts = mesh.vertices();
        const auto &srcFaces = mesh.faces();
        if (srcVerts.empty() || srcFaces.empty()) {
            return nullptr;
        }
        std::vector<RtVertexGpu> verts(srcVerts.size());
        for (size_t i = 0; i < srcVerts.size(); ++i) {
            const auto &sv = srcVerts[i];
            glm::vec3 n = sv.normal.value_or(glm::vec3(0.0f, 0.0f, 1.0f));
            if (glm::dot(n, n) < 1e-8f) n = glm::vec3(0.0f, 0.0f, 1.0f);
            glm::vec2 uv = sv.uv1.value_or(glm::vec2(0.0f));
            verts[i].pos_u = glm::vec4(sv.position, uv.x);
            verts[i].norm_v = glm::vec4(glm::normalize(n), uv.y);
        }
        std::vector<uint32_t> indices;
        indices.reserve(srcFaces.size() * 3);
        for (const auto &face : srcFaces) {
            if (face.vertices[0] < srcVerts.size() &&
                face.vertices[1] < srcVerts.size() &&
                face.vertices[2] < srcVerts.size()) {
                indices.push_back(face.vertices[0]);
                indices.push_back(face.vertices[1]);
                indices.push_back(face.vertices[2]);
            }
        }
        if (indices.size() < 3) {
            return nullptr;
        }
        BlasEntry entry;
        std::string blasErr;
        if (!buildBlasData(verts, indices, true, entry, blasErr)) {
            warn("vkrt static BLAS failed: " + blasErr, LogChannel::Render);
            return nullptr;
        }
        auto [insIt, _] = staticBlasCache.emplace(&mesh, std::move(entry));
        return &insIt->second;
    }

    struct QueuedDynBlas {
        size_t slotIndex {0};
        uint32_t triCount {0};
        VkDeviceSize scratchSize {0};
        VkAccelerationStructureGeometryKHR geom {};
        VkAccelerationStructureBuildGeometryInfoKHR bgi {};
    };

    const BlasEntry *prepareDynamicSkinnedBlas(const MeshSceneNode &meshNode, const graphics::Mesh &mesh,
                                               std::vector<QueuedDynBlas> &dynQueue, std::string &err) {
        const auto &srcVerts = mesh.vertices();
        const auto &srcFaces = mesh.faces();
        if (srcVerts.empty() || srcFaces.empty()) {
            return nullptr;
        }
        auto bones = meshNode.skinBoneTransforms();
        std::vector<RtVertexGpu> verts(srcVerts.size());
        for (size_t i = 0; i < srcVerts.size(); ++i) {
            const auto &sv = srcVerts[i];
            glm::vec3 pos = sv.position;
            glm::vec3 norm = sv.normal.value_or(glm::vec3(0.0f, 0.0f, 1.0f));
            if (!bones.empty() && sv.boneIndices && sv.boneWeights) {
                glm::vec3 pSum(0.0f);
                glm::vec3 nSum(0.0f);
                float wSum = 0.0f;
                for (int k = 0; k < 4; ++k) {
                    int bIdx = (*sv.boneIndices)[k];
                    float w = (*sv.boneWeights)[k];
                    if (w > 0.0f && bIdx >= 0 && bIdx < static_cast<int>(bones.size())) {
                        pSum += glm::vec3(bones[bIdx] * glm::vec4(pos, 1.0f)) * w;
                        nSum += glm::vec3(bones[bIdx] * glm::vec4(norm, 0.0f)) * w;
                        wSum += w;
                    }
                }
                if (wSum > 1e-4f) {
                    pos = pSum / wSum;
                    norm = nSum;
                }
            }
            if (glm::dot(norm, norm) < 1e-8f) norm = glm::vec3(0.0f, 0.0f, 1.0f);
            glm::vec2 uv = sv.uv1.value_or(glm::vec2(0.0f));
            verts[i].pos_u = glm::vec4(pos, uv.x);
            verts[i].norm_v = glm::vec4(glm::normalize(norm), uv.y);
        }
        std::vector<uint32_t> indices;
        indices.reserve(srcFaces.size() * 3);
        for (const auto &face : srcFaces) {
            if (face.vertices[0] < srcVerts.size() &&
                face.vertices[1] < srcVerts.size() &&
                face.vertices[2] < srcVerts.size()) {
                indices.push_back(face.vertices[0]);
                indices.push_back(face.vertices[1]);
                indices.push_back(face.vertices[2]);
            }
        }
        if (indices.size() < 3) {
            return nullptr;
        }
        if (dynBlasUsed >= dynBlasPool.size()) {
            dynBlasPool.emplace_back();
        }
        BlasEntry &slot = dynBlasPool[dynBlasUsed];

        VkDeviceSize vBytes = verts.size() * sizeof(RtVertexGpu);
        VkDeviceSize iBytes = indices.size() * sizeof(uint32_t);
        if (!slot.vertexBuf.mapped || slot.vertexBuf.size < vBytes) {
            destroyBuffer(slot.vertexBuf);
            if (!createBuffer(std::max<VkDeviceSize>(vBytes, 4096),
                              VK_BUFFER_USAGE_STORAGE_BUFFER_BIT | VK_BUFFER_USAGE_ACCELERATION_STRUCTURE_BUILD_INPUT_READ_ONLY_BIT_KHR,
                              VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT,
                              true, slot.vertexBuf, err)) {
                return nullptr;
            }
        }
        std::memcpy(slot.vertexBuf.mapped, verts.data(), static_cast<size_t>(vBytes));

        if (!slot.indexBuf.mapped || slot.indexBuf.size < iBytes) {
            destroyBuffer(slot.indexBuf);
            if (!createBuffer(std::max<VkDeviceSize>(iBytes, 2048),
                              VK_BUFFER_USAGE_STORAGE_BUFFER_BIT | VK_BUFFER_USAGE_ACCELERATION_STRUCTURE_BUILD_INPUT_READ_ONLY_BIT_KHR,
                              VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT,
                              true, slot.indexBuf, err)) {
                return nullptr;
            }
        }
        std::memcpy(slot.indexBuf.mapped, indices.data(), static_cast<size_t>(iBytes));

        uint32_t triCount = static_cast<uint32_t>(indices.size() / 3);
        slot.triangleCount = triCount;

        VkAccelerationStructureGeometryTrianglesDataKHR tri {VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_GEOMETRY_TRIANGLES_DATA_KHR};
        tri.vertexFormat = VK_FORMAT_R32G32B32_SFLOAT;
        tri.vertexData.deviceAddress = slot.vertexBuf.address;
        tri.vertexStride = sizeof(RtVertexGpu);
        tri.maxVertex = static_cast<uint32_t>(verts.size() - 1);
        tri.indexType = VK_INDEX_TYPE_UINT32;
        tri.indexData.deviceAddress = slot.indexBuf.address;

        QueuedDynBlas q {};
        q.slotIndex = dynBlasUsed;
        q.triCount = triCount;
        q.geom.sType = VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_GEOMETRY_KHR;
        q.geom.geometryType = VK_GEOMETRY_TYPE_TRIANGLES_KHR;
        q.geom.flags = VK_GEOMETRY_OPAQUE_BIT_KHR;
        q.geom.geometry.triangles = tri;

        q.bgi.sType = VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_BUILD_GEOMETRY_INFO_KHR;
        q.bgi.type = VK_ACCELERATION_STRUCTURE_TYPE_BOTTOM_LEVEL_KHR;
        q.bgi.flags = VK_BUILD_ACCELERATION_STRUCTURE_PREFER_FAST_BUILD_BIT_KHR;
        q.bgi.geometryCount = 1;
        q.bgi.pGeometries = &q.geom;

        VkAccelerationStructureBuildSizesInfoKHR sizes {VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_BUILD_SIZES_INFO_KHR};
        vk.getAccelerationStructureBuildSizesKHR(device, VK_ACCELERATION_STRUCTURE_BUILD_TYPE_DEVICE_KHR, &q.bgi, &triCount, &sizes);
        q.scratchSize = sizes.buildScratchSize;

        if (slot.as == VK_NULL_HANDLE || slot.asBuf.size < sizes.accelerationStructureSize) {
            if (slot.as != VK_NULL_HANDLE) {
                vk.destroyAccelerationStructureKHR(device, slot.as, nullptr);
                slot.as = VK_NULL_HANDLE;
            }
            destroyBuffer(slot.asBuf);
            if (!createBuffer(std::max<VkDeviceSize>(sizes.accelerationStructureSize * 2, 16384),
                              VK_BUFFER_USAGE_ACCELERATION_STRUCTURE_STORAGE_BIT_KHR,
                              VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT,
                              true, slot.asBuf, err)) {
                return nullptr;
            }
            VkAccelerationStructureCreateInfoKHR asci {VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_CREATE_INFO_KHR};
            asci.buffer = slot.asBuf.buffer;
            asci.size = slot.asBuf.size;
            asci.type = VK_ACCELERATION_STRUCTURE_TYPE_BOTTOM_LEVEL_KHR;
            if (vk.createAccelerationStructureKHR(device, &asci, nullptr, &slot.as) != VK_SUCCESS) {
                err = "vkCreateAccelerationStructureKHR (dynamic BLAS) failed";
                return nullptr;
            }
            VkAccelerationStructureDeviceAddressInfoKHR dai {VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_DEVICE_ADDRESS_INFO_KHR};
            dai.accelerationStructure = slot.as;
            slot.asAddr = vk.getAccelerationStructureDeviceAddressKHR(device, &dai);
        }

        dynQueue.push_back(q);
        ++dynBlasUsed;
        return &slot;
    }

    void updateTraceTlasDescriptor() {
        if (tlas == VK_NULL_HANDLE) return;
        VkWriteDescriptorSetAccelerationStructureKHR asWrite {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET_ACCELERATION_STRUCTURE_KHR};
        asWrite.accelerationStructureCount = 1;
        asWrite.pAccelerationStructures = &tlas;

        VkWriteDescriptorSet write {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
        write.pNext = &asWrite;
        write.dstSet = traceSet;
        write.dstBinding = 0;
        write.descriptorCount = 1;
        write.descriptorType = VK_DESCRIPTOR_TYPE_ACCELERATION_STRUCTURE_KHR;
        vk.updateDescriptorSets(device, 1, &write, 0, nullptr);
    }

    bool rebuildBatchedAs(std::vector<QueuedDynBlas> &dynQueue,
                          const std::vector<VkAccelerationStructureInstanceKHR> &vkInstances,
                          std::string &err) {
        if (vkInstances.empty()) {
            return true;
        }
        VkDeviceSize maxDynScratch = 0;
        for (const auto &q : dynQueue) {
            maxDynScratch = std::max(maxDynScratch, q.scratchSize);
        }
        if (maxDynScratch > 0 && !ensureScratch(blasScratchBuf, maxDynScratch, err)) {
            return false;
        }

        VkDeviceSize instBytes = vkInstances.size() * sizeof(VkAccelerationStructureInstanceKHR);
        std::memcpy(tlasInstancesBuf.mapped, vkInstances.data(), static_cast<size_t>(instBytes));

        VkAccelerationStructureGeometryInstancesDataKHR instData {VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_GEOMETRY_INSTANCES_DATA_KHR};
        instData.arrayOfPointers = VK_FALSE;
        instData.data.deviceAddress = tlasInstancesBuf.address;

        VkAccelerationStructureGeometryKHR geom {VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_GEOMETRY_KHR};
        geom.geometryType = VK_GEOMETRY_TYPE_INSTANCES_KHR;
        geom.geometry.instances = instData;

        VkAccelerationStructureBuildGeometryInfoKHR bgi {VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_BUILD_GEOMETRY_INFO_KHR};
        bgi.type = VK_ACCELERATION_STRUCTURE_TYPE_TOP_LEVEL_KHR;
        bgi.flags = VK_BUILD_ACCELERATION_STRUCTURE_PREFER_FAST_BUILD_BIT_KHR;
        bgi.geometryCount = 1;
        bgi.pGeometries = &geom;

        uint32_t primCount = static_cast<uint32_t>(vkInstances.size());
        VkAccelerationStructureBuildSizesInfoKHR sizes {VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_BUILD_SIZES_INFO_KHR};
        vk.getAccelerationStructureBuildSizesKHR(device, VK_ACCELERATION_STRUCTURE_BUILD_TYPE_DEVICE_KHR, &bgi, &primCount, &sizes);

        if (tlas == VK_NULL_HANDLE || tlasBuf.size < sizes.accelerationStructureSize) {
            if (tlas != VK_NULL_HANDLE) {
                vk.destroyAccelerationStructureKHR(device, tlas, nullptr);
                tlas = VK_NULL_HANDLE;
            }
            if (!createBuffer(std::max<VkDeviceSize>(sizes.accelerationStructureSize * 2, 2 * 1024 * 1024),
                              VK_BUFFER_USAGE_ACCELERATION_STRUCTURE_STORAGE_BIT_KHR,
                              VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT,
                              true, tlasBuf, err)) {
                return false;
            }
            VkAccelerationStructureCreateInfoKHR asci {VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_CREATE_INFO_KHR};
            asci.buffer = tlasBuf.buffer;
            asci.size = tlasBuf.size;
            asci.type = VK_ACCELERATION_STRUCTURE_TYPE_TOP_LEVEL_KHR;
            if (vk.createAccelerationStructureKHR(device, &asci, nullptr, &tlas) != VK_SUCCESS) {
                err = "vkCreateAccelerationStructureKHR (TLAS) failed";
                return false;
            }
            updateTraceTlasDescriptor();
        }
        if (!ensureScratch(tlasScratchBuf, sizes.buildScratchSize, err)) {
            return false;
        }
        bgi.mode = VK_BUILD_ACCELERATION_STRUCTURE_MODE_BUILD_KHR;
        bgi.dstAccelerationStructure = tlas;
        bgi.scratchData.deviceAddress = ((tlasScratchBuf.address + minScratchAlign - 1) / minScratchAlign) * minScratchAlign;

        VkAccelerationStructureBuildRangeInfoKHR range {};
        range.primitiveCount = primCount;
        const VkAccelerationStructureBuildRangeInfoKHR *pRange = &range;

        vk.resetCommandBuffer(uploadCmdBuf, 0);
        VkCommandBufferBeginInfo bi {VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
        bi.flags = VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT;
        vk.beginCommandBuffer(uploadCmdBuf, &bi);

        if (!dynQueue.empty()) {
            VkDeviceAddress dynScratchAddr = ((blasScratchBuf.address + minScratchAlign - 1) / minScratchAlign) * minScratchAlign;
            for (size_t i = 0; i < dynQueue.size(); ++i) {
                auto &q = dynQueue[i];
                q.bgi.pGeometries = &q.geom;
                q.bgi.mode = VK_BUILD_ACCELERATION_STRUCTURE_MODE_BUILD_KHR;
                q.bgi.dstAccelerationStructure = dynBlasPool[q.slotIndex].as;
                q.bgi.scratchData.deviceAddress = dynScratchAddr;
                VkAccelerationStructureBuildRangeInfoKHR dr {};
                dr.primitiveCount = q.triCount;
                const VkAccelerationStructureBuildRangeInfoKHR *pDr = &dr;
                vk.cmdBuildAccelerationStructuresKHR(uploadCmdBuf, 1, &q.bgi, &pDr);
                if (i + 1 < dynQueue.size()) {
                    cmdMemoryBarrier(uploadCmdBuf,
                                     VK_ACCESS_ACCELERATION_STRUCTURE_WRITE_BIT_KHR,
                                     VK_ACCESS_ACCELERATION_STRUCTURE_WRITE_BIT_KHR,
                                     VK_PIPELINE_STAGE_ACCELERATION_STRUCTURE_BUILD_BIT_KHR,
                                     VK_PIPELINE_STAGE_ACCELERATION_STRUCTURE_BUILD_BIT_KHR);
                }
            }
            cmdMemoryBarrier(uploadCmdBuf,
                             VK_ACCESS_ACCELERATION_STRUCTURE_WRITE_BIT_KHR,
                             VK_ACCESS_ACCELERATION_STRUCTURE_READ_BIT_KHR,
                             VK_PIPELINE_STAGE_ACCELERATION_STRUCTURE_BUILD_BIT_KHR,
                             VK_PIPELINE_STAGE_ACCELERATION_STRUCTURE_BUILD_BIT_KHR);
        }

        vk.cmdBuildAccelerationStructuresKHR(uploadCmdBuf, 1, &bgi, &pRange);
        vk.endCommandBuffer(uploadCmdBuf);
        return submitAndWaitUpload(uploadCmdBuf);
    }

    bool rebuildTlas(const std::vector<VkAccelerationStructureInstanceKHR> &vkInstances, std::string &err) {
        std::vector<QueuedDynBlas> emptyQueue;
        return rebuildBatchedAs(emptyQueue, vkInstances, err);
    }

    void waitPreviousFrame() {
        if (renderFenceSubmitted && renderFence != VK_NULL_HANDLE) {
            vk.waitForFences(device, 1, &renderFence, VK_TRUE, 2000000000ULL);
            vk.resetFences(device, 1, &renderFence);
            renderFenceSubmitted = false;
        }
    }
};

VulkanRTContext::VulkanRTContext() :
    _impl(std::make_unique<Impl>()) {
}

VulkanRTContext::~VulkanRTContext() {
    deinit();
}

bool VulkanRTContext::init(const glm::ivec2 &size, bool withGlInterop, bool forceUnavailable) {
    deinit();
    _impl->size = glm::max(size, glm::ivec2(1));
    _impl->withGlInterop = withGlInterop;

    if (forceUnavailable) {
        _impl->error = "Vulkan RT disabled by forceUnavailable flag";
        return false;
    }

    if (withGlInterop && !_impl->gl.load()) {
        _impl->error = "OpenGL external memory/semaphore extensions unavailable";
        warn("vkrt: " + _impl->error, LogChannel::Render);
        return false;
    }

    if (!_impl->vk.loadGlobal()) {
        _impl->error = "vulkan-1.dll or vkCreateInstance not available";
        warn("vkrt: " + _impl->error, LogChannel::Render);
        return false;
    }

    VkApplicationInfo appInfo {VK_STRUCTURE_TYPE_APPLICATION_INFO};
    appInfo.pApplicationName = "reone_vkrt";
    appInfo.apiVersion = VK_API_VERSION_1_2;

    std::vector<const char *> instExts {
        VK_KHR_GET_PHYSICAL_DEVICE_PROPERTIES_2_EXTENSION_NAME,
        VK_KHR_EXTERNAL_MEMORY_CAPABILITIES_EXTENSION_NAME,
        VK_KHR_EXTERNAL_SEMAPHORE_CAPABILITIES_EXTENSION_NAME};
    VkInstanceCreateInfo ici {VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO};
    ici.pApplicationInfo = &appInfo;
    ici.enabledExtensionCount = static_cast<uint32_t>(instExts.size());
    ici.ppEnabledExtensionNames = instExts.data();

    if (_impl->vk.createInstance(&ici, nullptr, &_impl->instance) != VK_SUCCESS) {
        _impl->error = "vkCreateInstance failed";
        deinit();
        return false;
    }
    if (!_impl->vk.loadInstance(_impl->instance)) {
        _impl->error = "Failed to load Vulkan instance functions";
        deinit();
        return false;
    }

    std::array<GLubyte, 16> glUuid {};
    if (withGlInterop) {
        _impl->gl.getUnsignedBytei_v(kGlDeviceUuidExt, 0, glUuid.data());
    }

    uint32_t devCount = 0;
    _impl->vk.enumeratePhysicalDevices(_impl->instance, &devCount, nullptr);
    if (devCount == 0) {
        _impl->error = "No Vulkan physical devices found";
        deinit();
        return false;
    }
    std::vector<VkPhysicalDevice> physDevs(devCount);
    _impl->vk.enumeratePhysicalDevices(_impl->instance, &devCount, physDevs.data());

    std::vector<const char *> requiredDevExts {
        VK_KHR_ACCELERATION_STRUCTURE_EXTENSION_NAME,
        VK_KHR_RAY_QUERY_EXTENSION_NAME,
        VK_KHR_DEFERRED_HOST_OPERATIONS_EXTENSION_NAME,
        VK_KHR_BUFFER_DEVICE_ADDRESS_EXTENSION_NAME};
    if (withGlInterop) {
        requiredDevExts.push_back(VK_KHR_EXTERNAL_MEMORY_WIN32_EXTENSION_NAME);
        requiredDevExts.push_back(VK_KHR_EXTERNAL_SEMAPHORE_WIN32_EXTENSION_NAME);
    }

    VkPhysicalDevice chosen = VK_NULL_HANDLE;
    uint32_t chosenFamily = 0;
    std::string chosenName;
    VkDeviceSize chosenScratchAlign = 256;

    for (auto pd : physDevs) {
        VkPhysicalDeviceIDProperties idProps {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_ID_PROPERTIES};
        VkPhysicalDeviceAccelerationStructurePropertiesKHR asProps {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_ACCELERATION_STRUCTURE_PROPERTIES_KHR};
        asProps.pNext = &idProps;
        VkPhysicalDeviceProperties2 props2 {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2};
        props2.pNext = &asProps;
        _impl->vk.getPhysicalDeviceProperties2(pd, &props2);

        if (props2.properties.apiVersion < VK_API_VERSION_1_2) {
            continue;
        }
        if (withGlInterop && std::memcmp(idProps.deviceUUID, glUuid.data(), 16) != 0) {
            continue;
        }

        uint32_t extCount = 0;
        _impl->vk.enumerateDeviceExtensionProperties(pd, nullptr, &extCount, nullptr);
        std::vector<VkExtensionProperties> exts(extCount);
        _impl->vk.enumerateDeviceExtensionProperties(pd, nullptr, &extCount, exts.data());
        bool allExts = true;
        for (const char *req : requiredDevExts) {
            bool found = std::any_of(exts.begin(), exts.end(), [req](const auto &e) {
                return std::strcmp(e.extensionName, req) == 0;
            });
            if (!found) {
                allExts = false;
                break;
            }
        }
        if (!allExts) {
            continue;
        }

        VkPhysicalDeviceRayQueryFeaturesKHR rqFeat {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_RAY_QUERY_FEATURES_KHR};
        VkPhysicalDeviceAccelerationStructureFeaturesKHR asFeat {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_ACCELERATION_STRUCTURE_FEATURES_KHR};
        asFeat.pNext = &rqFeat;
        VkPhysicalDeviceVulkan12Features vk12Feat {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_2_FEATURES};
        vk12Feat.pNext = &asFeat;
        VkPhysicalDeviceFeatures2 feat2 {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2};
        feat2.pNext = &vk12Feat;
        _impl->vk.getPhysicalDeviceFeatures2(pd, &feat2);

        if (!feat2.features.shaderInt64 || !vk12Feat.bufferDeviceAddress || !vk12Feat.scalarBlockLayout ||
            !vk12Feat.descriptorIndexing || !vk12Feat.runtimeDescriptorArray ||
            !vk12Feat.shaderSampledImageArrayNonUniformIndexing || !vk12Feat.descriptorBindingPartiallyBound ||
            !vk12Feat.descriptorBindingSampledImageUpdateAfterBind ||
            !asFeat.accelerationStructure || !rqFeat.rayQuery) {
            continue;
        }

        uint32_t qCount = 0;
        _impl->vk.getPhysicalDeviceQueueFamilyProperties(pd, &qCount, nullptr);
        std::vector<VkQueueFamilyProperties> qProps(qCount);
        _impl->vk.getPhysicalDeviceQueueFamilyProperties(pd, &qCount, qProps.data());
        int foundFamily = -1;
        for (uint32_t i = 0; i < qCount; ++i) {
            if (qProps[i].queueFlags & (VK_QUEUE_COMPUTE_BIT | VK_QUEUE_TRANSFER_BIT)) {
                foundFamily = static_cast<int>(i);
                if (qProps[i].queueFlags & VK_QUEUE_GRAPHICS_BIT) {
                    break;
                }
            }
        }
        if (foundFamily < 0) {
            continue;
        }

        chosen = pd;
        chosenFamily = static_cast<uint32_t>(foundFamily);
        chosenName = props2.properties.deviceName;
        chosenScratchAlign = std::max<VkDeviceSize>(256, asProps.minAccelerationStructureScratchOffsetAlignment);
        if (props2.properties.deviceType == VK_PHYSICAL_DEVICE_TYPE_DISCRETE_GPU) {
            break;
        }
    }

    if (chosen == VK_NULL_HANDLE) {
        _impl->error = withGlInterop
                           ? "No Vulkan RT physical device matching OpenGL GL_DEVICE_UUID_EXT"
                           : "No Vulkan RT physical device supporting rayQuery + accelerationStructure";
        warn("vkrt: " + _impl->error, LogChannel::Render);
        deinit();
        return false;
    }

    _impl->physDev = chosen;
    _impl->queueFamily = chosenFamily;
    _impl->gpuName = chosenName;
    _impl->minScratchAlign = chosenScratchAlign;
    _impl->vk.getPhysicalDeviceMemoryProperties(chosen, &_impl->memProps);

    float qPriority = 1.0f;
    VkDeviceQueueCreateInfo qci {VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO};
    qci.queueFamilyIndex = chosenFamily;
    qci.queueCount = 1;
    qci.pQueuePriorities = &qPriority;

    VkPhysicalDeviceRayQueryFeaturesKHR rqEnable {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_RAY_QUERY_FEATURES_KHR};
    rqEnable.rayQuery = VK_TRUE;
    VkPhysicalDeviceAccelerationStructureFeaturesKHR asEnable {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_ACCELERATION_STRUCTURE_FEATURES_KHR};
    asEnable.pNext = &rqEnable;
    asEnable.accelerationStructure = VK_TRUE;
    VkPhysicalDeviceVulkan12Features vk12Enable {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_2_FEATURES};
    vk12Enable.pNext = &asEnable;
    vk12Enable.bufferDeviceAddress = VK_TRUE;
    vk12Enable.scalarBlockLayout = VK_TRUE;
    vk12Enable.descriptorIndexing = VK_TRUE;
    vk12Enable.shaderSampledImageArrayNonUniformIndexing = VK_TRUE;
    vk12Enable.runtimeDescriptorArray = VK_TRUE;
    vk12Enable.descriptorBindingPartiallyBound = VK_TRUE;
    vk12Enable.descriptorBindingSampledImageUpdateAfterBind = VK_TRUE;

    VkPhysicalDeviceFeatures coreFeat {};
    coreFeat.shaderInt64 = VK_TRUE;

    VkDeviceCreateInfo dci {VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO};
    dci.pNext = &vk12Enable;
    dci.queueCreateInfoCount = 1;
    dci.pQueueCreateInfos = &qci;
    dci.enabledExtensionCount = static_cast<uint32_t>(requiredDevExts.size());
    dci.ppEnabledExtensionNames = requiredDevExts.data();
    dci.pEnabledFeatures = &coreFeat;

    if (_impl->vk.createDevice(chosen, &dci, nullptr, &_impl->device) != VK_SUCCESS) {
        _impl->error = "vkCreateDevice failed";
        deinit();
        return false;
    }
    std::string missingDevFn;
    if (!_impl->vk.loadDevice(_impl->device, withGlInterop, missingDevFn)) {
        _impl->error = "Failed to load Vulkan device function: " + missingDevFn;
        deinit();
        return false;
    }
    _impl->vk.getDeviceQueue(_impl->device, chosenFamily, 0, &_impl->queue);

    VkCommandPoolCreateInfo cpci {VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO};
    cpci.flags = VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT;
    cpci.queueFamilyIndex = chosenFamily;
    if (_impl->vk.createCommandPool(_impl->device, &cpci, nullptr, &_impl->cmdPool) != VK_SUCCESS) {
        _impl->error = "vkCreateCommandPool failed";
        deinit();
        return false;
    }

    VkCommandBuffer cmdBufs[2] {};
    VkCommandBufferAllocateInfo cbai {VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO};
    cbai.commandPool = _impl->cmdPool;
    cbai.level = VK_COMMAND_BUFFER_LEVEL_PRIMARY;
    cbai.commandBufferCount = 2;
    if (_impl->vk.allocateCommandBuffers(_impl->device, &cbai, cmdBufs) != VK_SUCCESS) {
        _impl->error = "vkAllocateCommandBuffers failed";
        deinit();
        return false;
    }
    _impl->cmdBuf = cmdBufs[0];
    _impl->uploadCmdBuf = cmdBufs[1];

    VkFenceCreateInfo fci {VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};
    if (_impl->vk.createFence(_impl->device, &fci, nullptr, &_impl->renderFence) != VK_SUCCESS ||
        _impl->vk.createFence(_impl->device, &fci, nullptr, &_impl->uploadFence) != VK_SUCCESS) {
        _impl->error = "vkCreateFence failed";
        deinit();
        return false;
    }

    if (withGlInterop) {
        auto createSharedSem = [&](VkSemaphore &vkSem, GLuint &glSem) -> bool {
            VkExportSemaphoreCreateInfo esci {VK_STRUCTURE_TYPE_EXPORT_SEMAPHORE_CREATE_INFO};
            esci.handleTypes = VK_EXTERNAL_SEMAPHORE_HANDLE_TYPE_OPAQUE_WIN32_BIT;
            VkSemaphoreCreateInfo sci {VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO};
            sci.pNext = &esci;
            if (_impl->vk.createSemaphore(_impl->device, &sci, nullptr, &vkSem) != VK_SUCCESS) {
                return false;
            }
            VkSemaphoreGetWin32HandleInfoKHR ghi {VK_STRUCTURE_TYPE_SEMAPHORE_GET_WIN32_HANDLE_INFO_KHR};
            ghi.semaphore = vkSem;
            ghi.handleType = VK_EXTERNAL_SEMAPHORE_HANDLE_TYPE_OPAQUE_WIN32_BIT;
            HANDLE h = nullptr;
            if (_impl->vk.getSemaphoreWin32HandleKHR(_impl->device, &ghi, &h) != VK_SUCCESS || !h) {
                return false;
            }
            while (glGetError() != GL_NO_ERROR) {}
            _impl->gl.genSemaphores(1, &glSem);
            _impl->gl.importSemaphoreWin32Handle(glSem, kGlHandleTypeOpaqueWin32, h);
            if (glGetError() != GL_NO_ERROR) {
                CloseHandle(h);
                return false;
            }
            return true;
        };
        if (!createSharedSem(_impl->glDoneSem, _impl->glDoneGlSem) ||
            !createSharedSem(_impl->vkDoneSem, _impl->vkDoneGlSem)) {
            _impl->error = "Failed to create Win32 shared GL/VK semaphores";
            deinit();
            return false;
        }
    }

    // Create 5 interop images (or unshared Vulkan-only images when withGlInterop == false)
    const int w = _impl->size.x;
    const int h = _impl->size.y;
    std::string imgErr;
    VkImageUsageFlags interopUsage = VK_IMAGE_USAGE_STORAGE_BIT | VK_IMAGE_USAGE_SAMPLED_BIT |
                                     VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT | VK_IMAGE_USAGE_TRANSFER_SRC_BIT |
                                     VK_IMAGE_USAGE_TRANSFER_DST_BIT;
    if (!_impl->createImage(w, h, VK_FORMAT_R32G32B32A32_SFLOAT, interopUsage, withGlInterop, kGlRgba32f, GL_NEAREST, _impl->gbufPosRough, imgErr) ||
        !_impl->createImage(w, h, VK_FORMAT_R16G16B16A16_SFLOAT, interopUsage, withGlInterop, kGlRgba16f, GL_NEAREST, _impl->gbufNormMetal, imgErr) ||
        !_impl->createImage(w, h, VK_FORMAT_R16G16B16A16_SFLOAT, interopUsage, withGlInterop, kGlRgba16f, GL_NEAREST, _impl->gbufAlbedoLm, imgErr) ||
        !_impl->createImage(w, h, VK_FORMAT_R16G16B16A16_SFLOAT, interopUsage, withGlInterop, kGlRgba16f, GL_NEAREST, _impl->gbufEmisGeom, imgErr) ||
        !_impl->createImage(w, h, VK_FORMAT_R16G16B16A16_SFLOAT, interopUsage, withGlInterop, kGlRgba16f, GL_LINEAR, _impl->rtOutRadiance, imgErr)) {
        _impl->error = imgErr;
        deinit();
        return false;
    }

    // Create internal denoiser images
    VkImageUsageFlags denUsage = VK_IMAGE_USAGE_STORAGE_BIT | VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT;
    if (!_impl->createImage(w, h, VK_FORMAT_R16G16B16A16_SFLOAT, denUsage, false, 0, GL_NEAREST, _impl->rawTrace, imgErr) ||
        !_impl->createImage(w, h, VK_FORMAT_R16G16B16A16_SFLOAT, denUsage, false, 0, GL_NEAREST, _impl->atrousPing, imgErr) ||
        !_impl->createImage(w, h, VK_FORMAT_R16G16B16A16_SFLOAT, denUsage, false, 0, GL_NEAREST, _impl->atrousPong, imgErr) ||
        !_impl->createImage(w, h, VK_FORMAT_R16G16B16A16_SFLOAT, denUsage, false, 0, GL_NEAREST, _impl->histRadiance[0], imgErr) ||
        !_impl->createImage(w, h, VK_FORMAT_R16G16B16A16_SFLOAT, denUsage, false, 0, GL_NEAREST, _impl->histRadiance[1], imgErr) ||
        !_impl->createImage(w, h, VK_FORMAT_R32G32B32A32_SFLOAT, denUsage, false, 0, GL_NEAREST, _impl->histPosRough[0], imgErr) ||
        !_impl->createImage(w, h, VK_FORMAT_R32G32B32A32_SFLOAT, denUsage, false, 0, GL_NEAREST, _impl->histPosRough[1], imgErr) ||
        !_impl->createImage(w, h, VK_FORMAT_R16G16B16A16_SFLOAT, denUsage, false, 0, GL_NEAREST, _impl->histNormAge[0], imgErr) ||
        !_impl->createImage(w, h, VK_FORMAT_R16G16B16A16_SFLOAT, denUsage, false, 0, GL_NEAREST, _impl->histNormAge[1], imgErr)) {
        _impl->error = imgErr;
        deinit();
        return false;
    }

    // Create reusable uniform/storage/instance buffers
    std::string bufErr;
    if (!_impl->createBuffer(sizeof(SceneUboGpu), VK_BUFFER_USAGE_UNIFORM_BUFFER_BIT,
                             VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT, false, _impl->sceneUbo, bufErr) ||
        !_impl->createBuffer(kMaxLights * sizeof(RtLightGpu), VK_BUFFER_USAGE_STORAGE_BUFFER_BIT,
                             VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT, false, _impl->lightsBuf, bufErr) ||
        !_impl->createBuffer(kMaxInstances * sizeof(RtInstanceGpu), VK_BUFFER_USAGE_STORAGE_BUFFER_BIT,
                             VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT, false, _impl->instancesBuf, bufErr) ||
        !_impl->createBuffer(kMaxInstances * sizeof(VkAccelerationStructureInstanceKHR),
                             VK_BUFFER_USAGE_ACCELERATION_STRUCTURE_BUILD_INPUT_READ_ONLY_BIT_KHR | VK_BUFFER_USAGE_SHADER_DEVICE_ADDRESS_BIT,
                             VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT, true, _impl->tlasInstancesBuf, bufErr)) {
        _impl->error = bufErr;
        deinit();
        return false;
    }

    VkSamplerCreateInfo smci {VK_STRUCTURE_TYPE_SAMPLER_CREATE_INFO};
    smci.magFilter = VK_FILTER_LINEAR;
    smci.minFilter = VK_FILTER_LINEAR;
    smci.mipmapMode = VK_SAMPLER_MIPMAP_MODE_LINEAR;
    smci.addressModeU = VK_SAMPLER_ADDRESS_MODE_REPEAT;
    smci.addressModeV = VK_SAMPLER_ADDRESS_MODE_REPEAT;
    smci.addressModeW = VK_SAMPLER_ADDRESS_MODE_REPEAT;
    if (_impl->vk.createSampler(_impl->device, &smci, nullptr, &_impl->texSampler) != VK_SUCCESS) {
        _impl->error = "vkCreateSampler failed";
        deinit();
        return false;
    }

    // Upload slot 0 white fallback texture
    const uint8_t white[4] = {255, 255, 255, 255};
    if (!_impl->uploadRgbaTexture(white, 1, 1, _impl->defaultWhiteTex, imgErr)) {
        _impl->error = imgErr;
        deinit();
        return false;
    }

    // Transition all images to GENERAL layout once & clear history
    _impl->vk.resetCommandBuffer(_impl->uploadCmdBuf, 0);
    VkCommandBufferBeginInfo cbbi {VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
    cbbi.flags = VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT;
    _impl->vk.beginCommandBuffer(_impl->uploadCmdBuf, &cbbi);
    for (GpuImage *img : {&_impl->gbufPosRough, &_impl->gbufNormMetal, &_impl->gbufAlbedoLm,
                          &_impl->gbufEmisGeom, &_impl->rtOutRadiance, &_impl->rawTrace,
                          &_impl->atrousPing, &_impl->atrousPong,
                          &_impl->histRadiance[0], &_impl->histRadiance[1],
                          &_impl->histPosRough[0], &_impl->histPosRough[1],
                          &_impl->histNormAge[0], &_impl->histNormAge[1]}) {
        _impl->cmdImageBarrier(_impl->uploadCmdBuf, img->image,
                               VK_IMAGE_LAYOUT_UNDEFINED, VK_IMAGE_LAYOUT_GENERAL,
                               0, VK_ACCESS_SHADER_WRITE_BIT | VK_ACCESS_TRANSFER_WRITE_BIT,
                               VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT | VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT);
    }
    VkClearColorValue zeroClear {};
    VkClearColorValue invalidPos {0.0f, 0.0f, 0.0f, -1.0f};
    VkImageSubresourceRange range {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
    for (int i = 0; i < 2; ++i) {
        _impl->vk.cmdClearColorImage(_impl->uploadCmdBuf, _impl->histRadiance[i].image, VK_IMAGE_LAYOUT_GENERAL, &zeroClear, 1, &range);
        _impl->vk.cmdClearColorImage(_impl->uploadCmdBuf, _impl->histPosRough[i].image, VK_IMAGE_LAYOUT_GENERAL, &invalidPos, 1, &range);
        _impl->vk.cmdClearColorImage(_impl->uploadCmdBuf, _impl->histNormAge[i].image, VK_IMAGE_LAYOUT_GENERAL, &zeroClear, 1, &range);
    }
    _impl->vk.cmdClearColorImage(_impl->uploadCmdBuf, _impl->gbufPosRough.image, VK_IMAGE_LAYOUT_GENERAL, &invalidPos, 1, &range);
    _impl->vk.cmdClearColorImage(_impl->uploadCmdBuf, _impl->rtOutRadiance.image, VK_IMAGE_LAYOUT_GENERAL, &zeroClear, 1, &range);
    _impl->vk.endCommandBuffer(_impl->uploadCmdBuf);
    if (!_impl->submitAndWaitUpload(_impl->uploadCmdBuf)) {
        _impl->error = "Initial image layout transition failed";
        deinit();
        return false;
    }

    // Create descriptor pool (with UPDATE_AFTER_BIND for bindless textures)
    std::array<VkDescriptorPoolSize, 4> poolSizes {{
        {VK_DESCRIPTOR_TYPE_ACCELERATION_STRUCTURE_KHR, 2},
        {VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, 64},
        {VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER, 8},
        {VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, 8},
    }};
    std::array<VkDescriptorPoolSize, 5> allPoolSizes {{
        poolSizes[0], poolSizes[1], poolSizes[2], poolSizes[3],
        {VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, kMaxTextures + 16},
    }};
    VkDescriptorPoolCreateInfo dpci {VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO};
    dpci.flags = VK_DESCRIPTOR_POOL_CREATE_UPDATE_AFTER_BIND_BIT;
    dpci.maxSets = 8;
    dpci.poolSizeCount = static_cast<uint32_t>(allPoolSizes.size());
    dpci.pPoolSizes = allPoolSizes.data();
    if (_impl->vk.createDescriptorPool(_impl->device, &dpci, nullptr, &_impl->descPool) != VK_SUCCESS) {
        _impl->error = "vkCreateDescriptorPool failed";
        deinit();
        return false;
    }

    // 1) Trace layout & pipeline
    {
        std::array<VkDescriptorSetLayoutBinding, 10> b {};
        b[0] = {0, VK_DESCRIPTOR_TYPE_ACCELERATION_STRUCTURE_KHR, 1, VK_SHADER_STAGE_COMPUTE_BIT, nullptr};
        for (uint32_t i = 1; i <= 5; ++i) {
            b[i] = {i, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, 1, VK_SHADER_STAGE_COMPUTE_BIT, nullptr};
        }
        b[6] = {6, VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER, 1, VK_SHADER_STAGE_COMPUTE_BIT, nullptr};
        b[7] = {7, VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, 1, VK_SHADER_STAGE_COMPUTE_BIT, nullptr};
        b[8] = {8, VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, 1, VK_SHADER_STAGE_COMPUTE_BIT, nullptr};
        b[9] = {9, VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, kMaxTextures, VK_SHADER_STAGE_COMPUTE_BIT, nullptr};

        std::array<VkDescriptorBindingFlags, 10> bFlags {};
        bFlags[0] = VK_DESCRIPTOR_BINDING_PARTIALLY_BOUND_BIT;
        bFlags[9] = VK_DESCRIPTOR_BINDING_PARTIALLY_BOUND_BIT | VK_DESCRIPTOR_BINDING_UPDATE_AFTER_BIND_BIT;

        VkDescriptorSetLayoutBindingFlagsCreateInfo bfi {VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_BINDING_FLAGS_CREATE_INFO};
        bfi.bindingCount = static_cast<uint32_t>(bFlags.size());
        bfi.pBindingFlags = bFlags.data();

        VkDescriptorSetLayoutCreateInfo slci {VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};
        slci.pNext = &bfi;
        slci.flags = VK_DESCRIPTOR_SET_LAYOUT_CREATE_UPDATE_AFTER_BIND_POOL_BIT;
        slci.bindingCount = static_cast<uint32_t>(b.size());
        slci.pBindings = b.data();
        if (_impl->vk.createDescriptorSetLayout(_impl->device, &slci, nullptr, &_impl->traceSetLayout) != VK_SUCCESS) {
            _impl->error = "vkCreateDescriptorSetLayout (trace) failed";
            deinit();
            return false;
        }
        VkDescriptorSetAllocateInfo dsai {VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO};
        dsai.descriptorPool = _impl->descPool;
        dsai.descriptorSetCount = 1;
        dsai.pSetLayouts = &_impl->traceSetLayout;
        if (_impl->vk.allocateDescriptorSets(_impl->device, &dsai, &_impl->traceSet) != VK_SUCCESS) {
            _impl->error = "vkAllocateDescriptorSets (trace) failed";
            deinit();
            return false;
        }
        if (!_impl->createShaderAndPipeline(kVkrtTraceSpv, kVkrtTraceSpvSize, _impl->traceSetLayout,
                                            nullptr, _impl->tracePipeLayout, _impl->tracePipeline, _impl->error)) {
            deinit();
            return false;
        }

        // Bind static trace descriptors (images 1..5, buffers 6..8, and 2048 default white slots)
        VkDescriptorImageInfo imgs[5] {
            {VK_NULL_HANDLE, _impl->gbufPosRough.view, VK_IMAGE_LAYOUT_GENERAL},
            {VK_NULL_HANDLE, _impl->gbufNormMetal.view, VK_IMAGE_LAYOUT_GENERAL},
            {VK_NULL_HANDLE, _impl->gbufAlbedoLm.view, VK_IMAGE_LAYOUT_GENERAL},
            {VK_NULL_HANDLE, _impl->gbufEmisGeom.view, VK_IMAGE_LAYOUT_GENERAL},
            {VK_NULL_HANDLE, _impl->rawTrace.view, VK_IMAGE_LAYOUT_GENERAL},
        };
        VkDescriptorBufferInfo uboInfo {_impl->sceneUbo.buffer, 0, VK_WHOLE_SIZE};
        VkDescriptorBufferInfo lightInfo {_impl->lightsBuf.buffer, 0, VK_WHOLE_SIZE};
        VkDescriptorBufferInfo instInfo {_impl->instancesBuf.buffer, 0, VK_WHOLE_SIZE};
        std::vector<VkDescriptorImageInfo> texInfos(kMaxTextures, VkDescriptorImageInfo {
            _impl->texSampler, _impl->defaultWhiteTex.view, VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL});

        std::array<VkWriteDescriptorSet, 9> writes {};
        for (uint32_t i = 0; i < 5; ++i) {
            writes[i] = {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
            writes[i].dstSet = _impl->traceSet;
            writes[i].dstBinding = i + 1;
            writes[i].descriptorCount = 1;
            writes[i].descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_IMAGE;
            writes[i].pImageInfo = &imgs[i];
        }
        writes[5] = {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
        writes[5].dstSet = _impl->traceSet;
        writes[5].dstBinding = 6;
        writes[5].descriptorCount = 1;
        writes[5].descriptorType = VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER;
        writes[5].pBufferInfo = &uboInfo;

        writes[6] = {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
        writes[6].dstSet = _impl->traceSet;
        writes[6].dstBinding = 7;
        writes[6].descriptorCount = 1;
        writes[6].descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER;
        writes[6].pBufferInfo = &lightInfo;

        writes[7] = {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
        writes[7].dstSet = _impl->traceSet;
        writes[7].dstBinding = 8;
        writes[7].descriptorCount = 1;
        writes[7].descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER;
        writes[7].pBufferInfo = &instInfo;

        writes[8] = {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
        writes[8].dstSet = _impl->traceSet;
        writes[8].dstBinding = 9;
        writes[8].descriptorCount = kMaxTextures;
        writes[8].descriptorType = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER;
        writes[8].pImageInfo = texInfos.data();

        _impl->vk.updateDescriptorSets(_impl->device, static_cast<uint32_t>(writes.size()), writes.data(), 0, nullptr);
    }

    // 2) Temporal layout & pipeline (2 ping-pong sets)
    {
        std::array<VkDescriptorSetLayoutBinding, 10> b {};
        for (uint32_t i = 0; i < 9; ++i) {
            b[i] = {i, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, 1, VK_SHADER_STAGE_COMPUTE_BIT, nullptr};
        }
        b[9] = {9, VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER, 1, VK_SHADER_STAGE_COMPUTE_BIT, nullptr};
        VkDescriptorSetLayoutCreateInfo slci {VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};
        slci.bindingCount = static_cast<uint32_t>(b.size());
        slci.pBindings = b.data();
        if (_impl->vk.createDescriptorSetLayout(_impl->device, &slci, nullptr, &_impl->temporalSetLayout) != VK_SUCCESS) {
            _impl->error = "vkCreateDescriptorSetLayout (temporal) failed";
            deinit();
            return false;
        }
        VkDescriptorSetLayout layouts[2] {_impl->temporalSetLayout, _impl->temporalSetLayout};
        VkDescriptorSetAllocateInfo dsai {VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO};
        dsai.descriptorPool = _impl->descPool;
        dsai.descriptorSetCount = 2;
        dsai.pSetLayouts = layouts;
        if (_impl->vk.allocateDescriptorSets(_impl->device, &dsai, _impl->temporalSets) != VK_SUCCESS) {
            _impl->error = "vkAllocateDescriptorSets (temporal) failed";
            deinit();
            return false;
        }
        if (!_impl->createShaderAndPipeline(kVkrtTemporalSpv, kVkrtTemporalSpvSize, _impl->temporalSetLayout,
                                            nullptr, _impl->temporalPipeLayout, _impl->temporalPipeline, _impl->error)) {
            deinit();
            return false;
        }
        for (int s = 0; s < 2; ++s) {
            int prev = s;
            int next = 1 - s;
            VkDescriptorImageInfo infos[9] {
                {VK_NULL_HANDLE, _impl->rawTrace.view, VK_IMAGE_LAYOUT_GENERAL},
                {VK_NULL_HANDLE, _impl->gbufPosRough.view, VK_IMAGE_LAYOUT_GENERAL},
                {VK_NULL_HANDLE, _impl->gbufNormMetal.view, VK_IMAGE_LAYOUT_GENERAL},
                {VK_NULL_HANDLE, _impl->histRadiance[prev].view, VK_IMAGE_LAYOUT_GENERAL},
                {VK_NULL_HANDLE, _impl->histPosRough[prev].view, VK_IMAGE_LAYOUT_GENERAL},
                {VK_NULL_HANDLE, _impl->histNormAge[prev].view, VK_IMAGE_LAYOUT_GENERAL},
                {VK_NULL_HANDLE, _impl->histRadiance[next].view, VK_IMAGE_LAYOUT_GENERAL},
                {VK_NULL_HANDLE, _impl->histPosRough[next].view, VK_IMAGE_LAYOUT_GENERAL},
                {VK_NULL_HANDLE, _impl->histNormAge[next].view, VK_IMAGE_LAYOUT_GENERAL},
            };
            VkDescriptorBufferInfo uboInfo {_impl->sceneUbo.buffer, 0, VK_WHOLE_SIZE};
            std::array<VkWriteDescriptorSet, 10> writes {};
            for (uint32_t i = 0; i < 9; ++i) {
                writes[i] = {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
                writes[i].dstSet = _impl->temporalSets[s];
                writes[i].dstBinding = i;
                writes[i].descriptorCount = 1;
                writes[i].descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_IMAGE;
                writes[i].pImageInfo = &infos[i];
            }
            writes[9] = {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
            writes[9].dstSet = _impl->temporalSets[s];
            writes[9].dstBinding = 9;
            writes[9].descriptorCount = 1;
            writes[9].descriptorType = VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER;
            writes[9].pBufferInfo = &uboInfo;
            _impl->vk.updateDescriptorSets(_impl->device, static_cast<uint32_t>(writes.size()), writes.data(), 0, nullptr);
        }
    }

    // 3) A-Trous SVGF layout & pipeline (passes 0, 1, 2)
    {
        std::array<VkDescriptorSetLayoutBinding, 4> b {};
        for (uint32_t i = 0; i < 4; ++i) {
            b[i] = {i, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, 1, VK_SHADER_STAGE_COMPUTE_BIT, nullptr};
        }
        VkDescriptorSetLayoutCreateInfo slci {VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};
        slci.bindingCount = static_cast<uint32_t>(b.size());
        slci.pBindings = b.data();
        if (_impl->vk.createDescriptorSetLayout(_impl->device, &slci, nullptr, &_impl->atrousSetLayout) != VK_SUCCESS) {
            _impl->error = "vkCreateDescriptorSetLayout (atrous) failed";
            deinit();
            return false;
        }
        VkDescriptorSetLayout layouts[3] {_impl->atrousSetLayout, _impl->atrousSetLayout, _impl->atrousSetLayout};
        VkDescriptorSetAllocateInfo dsai {VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO};
        dsai.descriptorPool = _impl->descPool;
        dsai.descriptorSetCount = 3;
        dsai.pSetLayouts = layouts;
        if (_impl->vk.allocateDescriptorSets(_impl->device, &dsai, _impl->atrousSets) != VK_SUCCESS) {
            _impl->error = "vkAllocateDescriptorSets (atrous) failed";
            deinit();
            return false;
        }
        VkPushConstantRange pcr {VK_SHADER_STAGE_COMPUTE_BIT, 0, sizeof(AtrousPushGpu)};
        if (!_impl->createShaderAndPipeline(kVkrtAtrousSpv, kVkrtAtrousSpvSize, _impl->atrousSetLayout,
                                            &pcr, _impl->atrousPipeLayout, _impl->atrousPipeline, _impl->error)) {
            deinit();
            return false;
        }
        // Pass 0 input image is updated dynamically per frame (histRadiance[next] -> atrousPing)
        // Pass 1: atrousPing -> atrousPong
        // Pass 2: atrousPong -> rtOutRadiance
        auto bindAtrous = [&](int setIdx, VkImageView inView, VkImageView outView) {
            VkDescriptorImageInfo infos[4] {
                {VK_NULL_HANDLE, inView, VK_IMAGE_LAYOUT_GENERAL},
                {VK_NULL_HANDLE, _impl->gbufPosRough.view, VK_IMAGE_LAYOUT_GENERAL},
                {VK_NULL_HANDLE, _impl->gbufNormMetal.view, VK_IMAGE_LAYOUT_GENERAL},
                {VK_NULL_HANDLE, outView, VK_IMAGE_LAYOUT_GENERAL},
            };
            std::array<VkWriteDescriptorSet, 4> writes {};
            for (uint32_t i = 0; i < 4; ++i) {
                writes[i] = {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
                writes[i].dstSet = _impl->atrousSets[setIdx];
                writes[i].dstBinding = i;
                writes[i].descriptorCount = 1;
                writes[i].descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_IMAGE;
                writes[i].pImageInfo = &infos[i];
            }
            _impl->vk.updateDescriptorSets(_impl->device, 4, writes.data(), 0, nullptr);
        };
        bindAtrous(0, _impl->histRadiance[1].view, _impl->atrousPing.view);
        bindAtrous(1, _impl->atrousPing.view, _impl->atrousPong.view);
        bindAtrous(2, _impl->atrousPong.view, _impl->rtOutRadiance.view);
    }

    _impl->ready = true;
    _impl->error.clear();
    info(str(boost::format("vkrt: initialized Vulkan hardware RT on '%s' (%dx%d, interop=%d)") %
             _impl->gpuName % w % h % (withGlInterop ? 1 : 0)),
         LogChannel::Render);
    return true;
}

void VulkanRTContext::deinit() {
    auto &d = *_impl;
    if (d.device != VK_NULL_HANDLE) {
        d.waitPreviousFrame();
        d.vk.deviceWaitIdle(d.device);

        for (auto &kv : d.staticBlasCache) {
            d.destroyBlas(kv.second);
        }
        d.staticBlasCache.clear();
        for (auto &b : d.dynBlasPool) {
            d.destroyBlas(b);
        }
        d.dynBlasPool.clear();
        d.dynBlasUsed = 0;

        for (auto &kv : d.texCache) {
            d.destroyImage(kv.second.image);
        }
        d.texCache.clear();
        d.nextTexSlot = 1;
        d.destroyImage(d.defaultWhiteTex);

        if (d.tlas != VK_NULL_HANDLE) {
            d.vk.destroyAccelerationStructureKHR(d.device, d.tlas, nullptr);
            d.tlas = VK_NULL_HANDLE;
        }
        d.destroyBuffer(d.tlasBuf);
        d.destroyBuffer(d.tlasScratchBuf);
        d.destroyBuffer(d.tlasInstancesBuf);
        d.destroyBuffer(d.blasScratchBuf);
        d.destroyBuffer(d.stagingBuf);
        d.destroyBuffer(d.instancesBuf);
        d.destroyBuffer(d.lightsBuf);
        d.destroyBuffer(d.sceneUbo);

        for (GpuImage *img : {&d.gbufPosRough, &d.gbufNormMetal, &d.gbufAlbedoLm,
                              &d.gbufEmisGeom, &d.rtOutRadiance, &d.rawTrace,
                              &d.atrousPing, &d.atrousPong,
                              &d.histRadiance[0], &d.histRadiance[1],
                              &d.histPosRough[0], &d.histPosRough[1],
                              &d.histNormAge[0], &d.histNormAge[1]}) {
            d.destroyImage(*img);
        }

        if (d.texSampler != VK_NULL_HANDLE) {
            d.vk.destroySampler(d.device, d.texSampler, nullptr);
            d.texSampler = VK_NULL_HANDLE;
        }
        if (d.tracePipeline != VK_NULL_HANDLE) {
            d.vk.destroyPipeline(d.device, d.tracePipeline, nullptr);
            d.tracePipeline = VK_NULL_HANDLE;
        }
        if (d.tracePipeLayout != VK_NULL_HANDLE) {
            d.vk.destroyPipelineLayout(d.device, d.tracePipeLayout, nullptr);
            d.tracePipeLayout = VK_NULL_HANDLE;
        }
        if (d.traceSetLayout != VK_NULL_HANDLE) {
            d.vk.destroyDescriptorSetLayout(d.device, d.traceSetLayout, nullptr);
            d.traceSetLayout = VK_NULL_HANDLE;
        }
        if (d.temporalPipeline != VK_NULL_HANDLE) {
            d.vk.destroyPipeline(d.device, d.temporalPipeline, nullptr);
            d.temporalPipeline = VK_NULL_HANDLE;
        }
        if (d.temporalPipeLayout != VK_NULL_HANDLE) {
            d.vk.destroyPipelineLayout(d.device, d.temporalPipeLayout, nullptr);
            d.temporalPipeLayout = VK_NULL_HANDLE;
        }
        if (d.temporalSetLayout != VK_NULL_HANDLE) {
            d.vk.destroyDescriptorSetLayout(d.device, d.temporalSetLayout, nullptr);
            d.temporalSetLayout = VK_NULL_HANDLE;
        }
        if (d.atrousPipeline != VK_NULL_HANDLE) {
            d.vk.destroyPipeline(d.device, d.atrousPipeline, nullptr);
            d.atrousPipeline = VK_NULL_HANDLE;
        }
        if (d.atrousPipeLayout != VK_NULL_HANDLE) {
            d.vk.destroyPipelineLayout(d.device, d.atrousPipeLayout, nullptr);
            d.atrousPipeLayout = VK_NULL_HANDLE;
        }
        if (d.atrousSetLayout != VK_NULL_HANDLE) {
            d.vk.destroyDescriptorSetLayout(d.device, d.atrousSetLayout, nullptr);
            d.atrousSetLayout = VK_NULL_HANDLE;
        }
        if (d.descPool != VK_NULL_HANDLE) {
            d.vk.destroyDescriptorPool(d.device, d.descPool, nullptr);
            d.descPool = VK_NULL_HANDLE;
        }

        if (d.glDoneGlSem && d.gl.deleteSemaphores) {
            d.gl.deleteSemaphores(1, &d.glDoneGlSem);
            d.glDoneGlSem = 0;
        }
        if (d.vkDoneGlSem && d.gl.deleteSemaphores) {
            d.gl.deleteSemaphores(1, &d.vkDoneGlSem);
            d.vkDoneGlSem = 0;
        }
        if (d.glDoneSem != VK_NULL_HANDLE) {
            d.vk.destroySemaphore(d.device, d.glDoneSem, nullptr);
            d.glDoneSem = VK_NULL_HANDLE;
        }
        if (d.vkDoneSem != VK_NULL_HANDLE) {
            d.vk.destroySemaphore(d.device, d.vkDoneSem, nullptr);
            d.vkDoneSem = VK_NULL_HANDLE;
        }
        if (d.renderFence != VK_NULL_HANDLE) {
            d.vk.destroyFence(d.device, d.renderFence, nullptr);
            d.renderFence = VK_NULL_HANDLE;
        }
        if (d.uploadFence != VK_NULL_HANDLE) {
            d.vk.destroyFence(d.device, d.uploadFence, nullptr);
            d.uploadFence = VK_NULL_HANDLE;
        }
        if (d.cmdPool != VK_NULL_HANDLE) {
            d.vk.destroyCommandPool(d.device, d.cmdPool, nullptr);
            d.cmdPool = VK_NULL_HANDLE;
            d.cmdBuf = VK_NULL_HANDLE;
            d.uploadCmdBuf = VK_NULL_HANDLE;
        }
        d.vk.destroyDevice(d.device, nullptr);
        d.device = VK_NULL_HANDLE;
    }
    if (d.instance != VK_NULL_HANDLE) {
        d.vk.destroyInstance(d.instance, nullptr);
        d.instance = VK_NULL_HANDLE;
    }
    d.vk.unload();
    d.ready = false;
    d.withGlInterop = false;
    d.frameIndex = 0;
    d.histCur = 0;
}

bool VulkanRTContext::isReady() const {
    return _impl->ready;
}

const std::string &VulkanRTContext::lastError() const {
    return _impl->error;
}

VulkanRTContext::SharedTextures VulkanRTContext::sharedGlTextures() const {
    return {
        _impl->gbufPosRough.glTexture,
        _impl->gbufNormMetal.glTexture,
        _impl->gbufAlbedoLm.glTexture,
        _impl->gbufEmisGeom.glTexture,
        _impl->rtOutRadiance.glTexture};
}

void VulkanRTContext::signalGlDone() {
    if (!_impl->ready || !_impl->withGlInterop) {
        return;
    }
    const GLuint textures[5] {
        _impl->gbufPosRough.glTexture,
        _impl->gbufNormMetal.glTexture,
        _impl->gbufAlbedoLm.glTexture,
        _impl->gbufEmisGeom.glTexture,
        _impl->rtOutRadiance.glTexture};
    const GLenum dstLayouts[5] {
        kGlLayoutGeneralExt,
        kGlLayoutGeneralExt,
        kGlLayoutGeneralExt,
        kGlLayoutGeneralExt,
        kGlLayoutGeneralExt};
    _impl->gl.signalSemaphore(_impl->glDoneGlSem, 0, nullptr, 5, textures, dstLayouts);
    glFlush();
}

void VulkanRTContext::waitVkDone() {
    if (!_impl->ready || !_impl->withGlInterop) {
        return;
    }
    const GLuint textures[5] {
        _impl->gbufPosRough.glTexture,
        _impl->gbufNormMetal.glTexture,
        _impl->gbufAlbedoLm.glTexture,
        _impl->gbufEmisGeom.glTexture,
        _impl->rtOutRadiance.glTexture};
    const GLenum srcLayouts[5] {
        kGlLayoutGeneralExt,
        kGlLayoutGeneralExt,
        kGlLayoutGeneralExt,
        kGlLayoutGeneralExt,
        kGlLayoutGeneralExt};
    _impl->gl.waitSemaphore(_impl->vkDoneGlSem, 0, nullptr, 5, textures, srcLayouts);
}

bool VulkanRTContext::traceAndDenoise(const RayTraceSceneData &scene) {
    if (!_impl->ready) {
        return false;
    }
    auto t0 = std::chrono::steady_clock::now();
    _impl->waitPreviousFrame();
    _impl->dynBlasUsed = 0;

    // 1. Collect BLAS + TLAS instances and auto-detect emissive architectural fixtures
    std::vector<VkAccelerationStructureInstanceKHR> vkInstances;
    std::vector<RtInstanceGpu> metaInstances;
    struct EmissiveCandidate {
        glm::vec3 pos;
        glm::vec3 color;
        float strength;
        float clearance;
    };
    std::vector<EmissiveCandidate> emissiveCands;
    uint32_t totalTris = 0;

    std::vector<Impl::QueuedDynBlas> dynQueue;
    dynQueue.reserve(64);

    if (scene.opaqueMeshes) {
        vkInstances.reserve(std::min<size_t>(scene.opaqueMeshes->size(), kMaxInstances));
        metaInstances.reserve(std::min<size_t>(scene.opaqueMeshes->size(), kMaxInstances));
        for (MeshSceneNode *meshNode : *scene.opaqueMeshes) {
            if (!meshNode || vkInstances.size() >= kMaxInstances) continue;
            auto mdlMesh = meshNode->modelNode().mesh();
            if (!mdlMesh || !mdlMesh->mesh || mdlMesh->backgroundGeometry) continue;

            const BlasEntry *blas = nullptr;
            if (meshNode->modelNode().isSkinMesh()) {
                std::string dynErr;
                blas = _impl->prepareDynamicSkinnedBlas(*meshNode, *mdlMesh->mesh, dynQueue, dynErr);
                if (!blas && !dynErr.empty()) {
                    warn("vkrt dynamic BLAS prepare failed: " + dynErr, LogChannel::Render);
                }
            } else {
                blas = _impl->getOrBuildStaticBlas(*mdlMesh->mesh);
            }
            if (!blas || blas->asAddr == 0) continue;

            uint32_t texSlot = _impl->getOrUploadTexture(meshNode->diffuseTexture());
            bool hasEnv = (meshNode->envmapTexture() != nullptr);
            glm::vec3 emisLin = srgbToLinear(glm::clamp(meshNode->selfIllumColor(), 0.0f, 1.0f));
            float emisLuma = srgbLuma(meshNode->selfIllumColor());
            if (emisLuma > 0.35f) {
                const auto &box = mdlMesh->mesh->aabb();
                glm::vec3 worldCenter = glm::vec3(meshNode->absoluteTransform() * glm::vec4(0.5f * (box.min() + box.max()), 1.0f));
                glm::vec3 fixCol = emisLin;
                if (texSlot != 0 && meshNode->diffuseTexture()) {
                    auto tit = _impl->texCache.find(meshNode->diffuseTexture());
                    if (tit != _impl->texCache.end()) {
                        fixCol *= srgbToLinear(tit->second.avgSrgb);
                    }
                }
                float halfDiag = 0.5f * glm::length(glm::mat3(meshNode->absoluteTransform()) * (box.max() - box.min()));
                float clearance = std::clamp(halfDiag * 0.65f + 0.12f, 0.25f, 1.05f);
                emissiveCands.push_back({worldCenter, glm::max(fixCol, glm::vec3(0.08f)), emisLuma, clearance});
            }

            uint32_t idx = static_cast<uint32_t>(metaInstances.size());
            RtInstanceGpu meta;
            meta.vertexAddr = blas->vertexBuf.address;
            meta.indexAddr = blas->indexBuf.address;
            meta.texIndex = texSlot;
            meta.flags = hasEnv ? 1u : 0u;
            meta.roughness = hasEnv ? 0.28f : 0.65f;
            meta.metallic = hasEnv ? 0.55f : 0.05f;
            meta.emissiveColor = glm::vec4(emisLin, 1.0f);
            meta.uvOffset = glm::vec4(meshNode->uvOffset(), 0.0f, 0.0f);
            meta.normalMat = glm::transpose(meshNode->absoluteTransformInverse());
            metaInstances.push_back(meta);

            VkAccelerationStructureInstanceKHR vkInst {};
            const glm::mat4 &m = meshNode->absoluteTransform();
            for (int r = 0; r < 3; ++r) {
                for (int c = 0; c < 4; ++c) {
                    vkInst.transform.matrix[r][c] = m[c][r];
                }
            }
            vkInst.instanceCustomIndex = idx;
            vkInst.mask = 0xFF;
            vkInst.flags = VK_GEOMETRY_INSTANCE_TRIANGLE_FACING_CULL_DISABLE_BIT_KHR;
            vkInst.accelerationStructureReference = blas->asAddr;
            vkInstances.push_back(vkInst);

            totalTris += blas->triangleCount;
        }
    }

    if (!metaInstances.empty()) {
        std::memcpy(_impl->instancesBuf.mapped, metaInstances.data(), metaInstances.size() * sizeof(RtInstanceGpu));
    }

    // 2. Build dynamic BLASes + TLAS in one batched GPU submit
    std::string err;
    if (!_impl->rebuildBatchedAs(dynQueue, vkInstances, err)) {
        _impl->error = err;
        return false;
    }

    // 3. Collect scene lights + synthesized lightsaber lights + emissive fixtures
    std::vector<RtLightGpu> gpuLights;
    uint32_t sceneLightCount = 0;
    uint32_t saberLightCount = 0;
    uint32_t emissiveLightCount = 0;

    if (scene.lights) {
        std::vector<LightSceneNode *> sortedLights;
        sortedLights.reserve(scene.lights->size());
        for (LightSceneNode *l : *scene.lights) {
            if (!l || !l->model().isEnabled() || !l->modelNode().light()) continue;
            float baseMult = l->multiplier() * l->presence();
            if (l->modelNode().light()->fading) baseMult *= std::max(l->strength(), 0.25f);
            if (baseMult <= 1e-4f || l->radius() <= 0.0f) continue;
            sortedLights.push_back(l);
        }
        std::sort(sortedLights.begin(), sortedLights.end(), [&](LightSceneNode *a, LightSceneNode *b) {
            if (a->isDirectional() != b->isDirectional()) return a->isDirectional();
            float da = glm::dot(a->origin() - scene.cameraPos, a->origin() - scene.cameraPos);
            float db = glm::dot(b->origin() - scene.cameraPos, b->origin() - scene.cameraPos);
            return da < db;
        });
        for (LightSceneNode *l : sortedLights) {
            if (gpuLights.size() >= 48) break;
            float mult = l->multiplier() * l->presence();
            if (l->modelNode().light()->fading) mult *= std::max(l->strength(), 0.25f);
            RtLightGpu gl {};
            gl.pos_isDir = glm::vec4(l->origin(), l->isDirectional() ? 1.0f : 0.0f);
            gl.color_mult = glm::vec4(srgbToLinear(l->color()) * mult, l->radius());
            gl.params = glm::vec4(l->isDirectional() ? 0.009f : 0.07f,
                                  l->modelNode().light()->ambientOnly ? 1.0f : 0.0f,
                                  0.0f, l->isDirectional() ? 0.0f : 0.35f);
            gpuLights.push_back(gl);
            ++sceneLightCount;
        }
    }

    // Synthesize vivid dynamic lightsaber blade lights (filter retracted/hidden blades cleanly)
    if (scene.glowMeshes) {
        std::vector<glm::vec3> saberCenters;
        for (MeshSceneNode *glow : *scene.glowMeshes) {
            if (!glow || !glow->isEnabled() || !glow->model().isEnabled() || glow->model().isCulled()) {
                continue;
            }
            if (gpuLights.size() >= kMaxLights || saberLightCount >= 8) break;
            auto mdlMesh = glow->modelNode().mesh();
            if (!mdlMesh || !mdlMesh->mesh) continue;
            const auto &box = mdlMesh->mesh->aabb();
            float worldDiag = glm::length(glm::mat3(glow->absoluteTransform()) * (box.max() - box.min()));
            if (worldDiag < 0.35f) {
                continue;
            }
            glm::vec3 localCenter = 0.5f * (box.min() + box.max());
            glm::vec3 worldCenter = glm::vec3(glow->absoluteTransform() * glm::vec4(localCenter, 1.0f));

            bool dup = std::any_of(saberCenters.begin(), saberCenters.end(), [&](const glm::vec3 &p) {
                return glm::distance(p, worldCenter) < 0.40f;
            });
            if (dup) continue;
            saberCenters.push_back(worldCenter);

            glm::vec3 saberSrgb(0.25f, 0.65f, 1.0f);
            if (glow->diffuseTexture()) {
                _impl->getOrUploadTexture(glow->diffuseTexture());
                auto tit = _impl->texCache.find(glow->diffuseTexture());
                if (tit != _impl->texCache.end()) {
                    glm::vec3 avg = tit->second.avgSrgb;
                    float peak = std::max({avg.r, avg.g, avg.b});
                    if (peak > 0.05f) {
                        saberSrgb = avg / peak;
                    }
                }
            }
            RtLightGpu sl {};
            sl.pos_isDir = glm::vec4(worldCenter, 0.0f);
            sl.color_mult = glm::vec4(srgbToLinear(saberSrgb) * 2.6f, 5.5f);
            sl.params = glm::vec4(0.04f, 0.0f, 1.0f, 0.08f);
            gpuLights.push_back(sl);
            ++saberLightCount;
        }
    }

    // Synthesize emissive architectural fixture lights
    if (!emissiveCands.empty() && gpuLights.size() < kMaxLights) {
        std::sort(emissiveCands.begin(), emissiveCands.end(), [&](const EmissiveCandidate &a, const EmissiveCandidate &b) {
            float da = glm::dot(a.pos - scene.cameraPos, a.pos - scene.cameraPos);
            float db = glm::dot(b.pos - scene.cameraPos, b.pos - scene.cameraPos);
            return da < db;
        });
        for (const auto &cand : emissiveCands) {
            if (gpuLights.size() >= kMaxLights || emissiveLightCount >= 8) break;
            bool nearExisting = std::any_of(gpuLights.begin(), gpuLights.end(), [&](const RtLightGpu &el) {
                return el.params.z > 1.5f && glm::distance(glm::vec3(el.pos_isDir), cand.pos) < 1.2f;
            });
            if (nearExisting) continue;
            RtLightGpu el {};
            el.pos_isDir = glm::vec4(cand.pos, 0.0f);
            el.color_mult = glm::vec4(cand.color * 1.4f, 6.5f);
            el.params = glm::vec4(0.14f, 0.0f, 2.0f, cand.clearance);
            gpuLights.push_back(el);
            ++emissiveLightCount;
        }
    }

    if (!gpuLights.empty()) {
        std::memcpy(_impl->lightsBuf.mapped, gpuLights.data(), gpuLights.size() * sizeof(RtLightGpu));
    }

    // 4. Upload SceneUBO
    SceneUboGpu ubo {};
    ubo.viewProj = scene.viewProj;
    ubo.prevViewProj = (_impl->frameIndex == 0) ? scene.viewProj : _impl->prevViewProj;
    ubo.cameraPos_frame = glm::vec4(scene.cameraPos, static_cast<float>(_impl->frameIndex));
    ubo.ambientColor_numLights = glm::vec4(srgbToLinear(scene.ambientColor), static_cast<float>(gpuLights.size()));
    ubo.fogColor_enabled = glm::vec4(srgbToLinear(scene.fogColor), scene.fogEnabled ? 1.0f : 0.0f);
    ubo.fogParams_res = glm::vec4(scene.fogNear, scene.fogFar, static_cast<float>(_impl->size.x), static_cast<float>(_impl->size.y));
    glm::vec3 skyHint = scene.fogEnabled ? glm::max(srgbToLinear(scene.fogColor), glm::vec3(0.05f, 0.07f, 0.10f))
                                         : glm::max(srgbToLinear(scene.ambientColor) * 0.35f, glm::vec3(0.03f, 0.035f, 0.045f));
    ubo.skyColor_flags = glm::vec4(skyHint, 1.0f);
    std::memcpy(_impl->sceneUbo.mapped, &ubo, sizeof(ubo));

    // Update atrous pass 0 input image to current temporal output
    int prevHist = _impl->histCur;
    int nextHist = 1 - prevHist;
    {
        VkDescriptorImageInfo inInfo {VK_NULL_HANDLE, _impl->histRadiance[nextHist].view, VK_IMAGE_LAYOUT_GENERAL};
        VkWriteDescriptorSet write {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
        write.dstSet = _impl->atrousSets[0];
        write.dstBinding = 0;
        write.descriptorCount = 1;
        write.descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_IMAGE;
        write.pImageInfo = &inInfo;
        _impl->vk.updateDescriptorSets(_impl->device, 1, &write, 0, nullptr);
    }

    // 5. Record compute passes: (optional) raytrace -> temporal -> 3-pass A-Trous SVGF
    const uint32_t gx = static_cast<uint32_t>((_impl->size.x + 7) / 8);
    const uint32_t gy = static_cast<uint32_t>((_impl->size.y + 7) / 8);

    _impl->vk.resetCommandBuffer(_impl->cmdBuf, 0);
    VkCommandBufferBeginInfo bi {VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
    bi.flags = VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT;
    _impl->vk.beginCommandBuffer(_impl->cmdBuf, &bi);

    if (_impl->tlas != VK_NULL_HANDLE && !vkInstances.empty()) {
        _impl->vk.cmdBindPipeline(_impl->cmdBuf, VK_PIPELINE_BIND_POINT_COMPUTE, _impl->tracePipeline);
        _impl->vk.cmdBindDescriptorSets(_impl->cmdBuf, VK_PIPELINE_BIND_POINT_COMPUTE, _impl->tracePipeLayout, 0, 1, &_impl->traceSet, 0, nullptr);
        _impl->vk.cmdDispatch(_impl->cmdBuf, gx, gy, 1);

        _impl->cmdMemoryBarrier(_impl->cmdBuf,
                                VK_ACCESS_SHADER_WRITE_BIT, VK_ACCESS_SHADER_READ_BIT,
                                VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT);

        _impl->vk.cmdBindPipeline(_impl->cmdBuf, VK_PIPELINE_BIND_POINT_COMPUTE, _impl->temporalPipeline);
        _impl->vk.cmdBindDescriptorSets(_impl->cmdBuf, VK_PIPELINE_BIND_POINT_COMPUTE, _impl->temporalPipeLayout, 0, 1, &_impl->temporalSets[prevHist], 0, nullptr);
        _impl->vk.cmdDispatch(_impl->cmdBuf, gx, gy, 1);

        _impl->cmdMemoryBarrier(_impl->cmdBuf,
                                VK_ACCESS_SHADER_WRITE_BIT, VK_ACCESS_SHADER_READ_BIT,
                                VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT);

        const int steps[3] {1, 2, 2};
        _impl->vk.cmdBindPipeline(_impl->cmdBuf, VK_PIPELINE_BIND_POINT_COMPUTE, _impl->atrousPipeline);
        for (int p = 0; p < 3; ++p) {
            AtrousPushGpu push {_impl->size.x, _impl->size.y, steps[p], p};
            _impl->vk.cmdBindDescriptorSets(_impl->cmdBuf, VK_PIPELINE_BIND_POINT_COMPUTE, _impl->atrousPipeLayout, 0, 1, &_impl->atrousSets[p], 0, nullptr);
            _impl->vk.cmdPushConstants(_impl->cmdBuf, _impl->atrousPipeLayout, VK_SHADER_STAGE_COMPUTE_BIT, 0, sizeof(push), &push);
            _impl->vk.cmdDispatch(_impl->cmdBuf, gx, gy, 1);
            if (p < 2) {
                _impl->cmdMemoryBarrier(_impl->cmdBuf,
                                        VK_ACCESS_SHADER_WRITE_BIT, VK_ACCESS_SHADER_READ_BIT,
                                        VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT);
            }
        }
    } else {
        VkClearColorValue zeroClear {};
        VkImageSubresourceRange range {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
        _impl->vk.cmdClearColorImage(_impl->cmdBuf, _impl->rtOutRadiance.image, VK_IMAGE_LAYOUT_GENERAL, &zeroClear, 1, &range);
    }
    _impl->cmdMemoryBarrier(_impl->cmdBuf,
                            VK_ACCESS_SHADER_WRITE_BIT | VK_ACCESS_TRANSFER_WRITE_BIT,
                            VK_ACCESS_MEMORY_READ_BIT,
                            VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT | VK_PIPELINE_STAGE_TRANSFER_BIT,
                            VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT);
    _impl->vk.endCommandBuffer(_impl->cmdBuf);

    VkPipelineStageFlags waitStage = VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT | VK_PIPELINE_STAGE_TRANSFER_BIT;
    VkSubmitInfo si {VK_STRUCTURE_TYPE_SUBMIT_INFO};
    si.commandBufferCount = 1;
    si.pCommandBuffers = &_impl->cmdBuf;
    if (_impl->withGlInterop) {
        si.waitSemaphoreCount = 1;
        si.pWaitSemaphores = &_impl->glDoneSem;
        si.pWaitDstStageMask = &waitStage;
        si.signalSemaphoreCount = 1;
        si.pSignalSemaphores = &_impl->vkDoneSem;
    }

    if (_impl->vk.queueSubmit(_impl->queue, 1, &si, _impl->renderFence) != VK_SUCCESS) {
        _impl->error = "vkQueueSubmit failed for traceAndDenoise";
        return false;
    }
    _impl->renderFenceSubmitted = true;
    _impl->histCur = nextHist;
    _impl->prevViewProj = scene.viewProj;
    ++_impl->frameIndex;

    auto t1 = std::chrono::steady_clock::now();
    _impl->lastTraceMs = std::chrono::duration<double, std::milli>(t1 - t0).count();
    _impl->lastTlasInstances = static_cast<uint32_t>(vkInstances.size());
    _impl->lastTriangles = totalTris;
    _impl->lastSceneLights = sceneLightCount;
    _impl->lastSaberLights = saberLightCount;
    _impl->lastEmissiveLights = emissiveLightCount;
    return true;
}

bool VulkanRTContext::buildSyntheticSceneTest(const graphics::Mesh &mesh) {
    if (!_impl->ready) {
        return false;
    }
    _impl->waitPreviousFrame();
    const BlasEntry *blas = _impl->getOrBuildStaticBlas(mesh);
    if (!blas || blas->asAddr == 0) {
        _impl->error = "Synthetic BLAS build returned null";
        return false;
    }

    RtInstanceGpu meta {};
    meta.vertexAddr = blas->vertexBuf.address;
    meta.indexAddr = blas->indexBuf.address;
    meta.texIndex = 0;
    meta.roughness = 0.4f;
    meta.metallic = 0.5f;
    meta.normalMat = glm::mat4(1.0f);
    std::memcpy(_impl->instancesBuf.mapped, &meta, sizeof(meta));

    VkAccelerationStructureInstanceKHR vkInst {};
    vkInst.transform.matrix[0][0] = 1.0f;
    vkInst.transform.matrix[1][1] = 1.0f;
    vkInst.transform.matrix[2][2] = 1.0f;
    vkInst.instanceCustomIndex = 0;
    vkInst.mask = 0xFF;
    vkInst.flags = VK_GEOMETRY_INSTANCE_TRIANGLE_FACING_CULL_DISABLE_BIT_KHR;
    vkInst.accelerationStructureReference = blas->asAddr;

    std::string err;
    if (!_impl->rebuildTlas({vkInst}, err)) {
        _impl->error = err;
        return false;
    }

    _impl->lastTlasInstances = 1;
    _impl->lastTriangles = blas->triangleCount;

    SceneUboGpu ubo {};
    ubo.fogParams_res = glm::vec4(0.0f, 0.0f, static_cast<float>(_impl->size.x), static_cast<float>(_impl->size.y));
    std::memcpy(_impl->sceneUbo.mapped, &ubo, sizeof(ubo));

    const uint32_t gx = static_cast<uint32_t>((_impl->size.x + 7) / 8);
    const uint32_t gy = static_cast<uint32_t>((_impl->size.y + 7) / 8);
    _impl->vk.resetCommandBuffer(_impl->cmdBuf, 0);
    VkCommandBufferBeginInfo bi {VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
    bi.flags = VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT;
    _impl->vk.beginCommandBuffer(_impl->cmdBuf, &bi);
    _impl->vk.cmdBindPipeline(_impl->cmdBuf, VK_PIPELINE_BIND_POINT_COMPUTE, _impl->tracePipeline);
    _impl->vk.cmdBindDescriptorSets(_impl->cmdBuf, VK_PIPELINE_BIND_POINT_COMPUTE, _impl->tracePipeLayout, 0, 1, &_impl->traceSet, 0, nullptr);
    _impl->vk.cmdDispatch(_impl->cmdBuf, gx, gy, 1);
    _impl->vk.endCommandBuffer(_impl->cmdBuf);

    VkSubmitInfo si {VK_STRUCTURE_TYPE_SUBMIT_INFO};
    si.commandBufferCount = 1;
    si.pCommandBuffers = &_impl->cmdBuf;
    if (_impl->vk.queueSubmit(_impl->queue, 1, &si, _impl->renderFence) != VK_SUCCESS) {
        _impl->error = "Synthetic compute dispatch submit failed";
        return false;
    }
    _impl->renderFenceSubmitted = true;
    _impl->waitPreviousFrame();
    ++_impl->frameIndex;
    return true;
}

VulkanRTContext::Stats VulkanRTContext::stats() const {
    Stats s;
    s.ready = _impl->ready;
    s.gpuName = _impl->gpuName;
    s.blasCount = static_cast<uint32_t>(_impl->staticBlasCache.size());
    s.dynamicBlasCount = _impl->dynBlasUsed;
    s.tlasInstances = _impl->lastTlasInstances;
    s.triangles = _impl->lastTriangles;
    s.textures = static_cast<uint32_t>(_impl->texCache.size());
    s.sceneLights = _impl->lastSceneLights;
    s.saberLights = _impl->lastSaberLights;
    s.emissiveLights = _impl->lastEmissiveLights;
    s.frameIndex = _impl->frameIndex;
    s.traceMs = _impl->lastTraceMs;
    s.error = _impl->error;
    return s;
}

std::string VulkanRTContext::statsJson() const {
    Stats s = stats();
    std::ostringstream out;
    out << "{\"ready\":" << (s.ready ? 1 : 0)
        << ",\"gpu\":\"" << s.gpuName << "\""
        << ",\"blasCount\":" << s.blasCount
        << ",\"dynamicBlasCount\":" << s.dynamicBlasCount
        << ",\"tlasInstances\":" << s.tlasInstances
        << ",\"triangles\":" << s.triangles
        << ",\"textures\":" << s.textures
        << ",\"sceneLights\":" << s.sceneLights
        << ",\"saberLights\":" << s.saberLights
        << ",\"emissiveLights\":" << s.emissiveLights
        << ",\"frameIndex\":" << s.frameIndex
        << ",\"traceMs\":" << s.traceMs
        << ",\"error\":\"" << s.error << "\"}";
    return out.str();
}

} // namespace scene

} // namespace reone

#else // !_WIN32

namespace reone {

namespace scene {

struct VulkanRTContext::Impl {
    std::string error {"Vulkan RT requires Windows"};
};

VulkanRTContext::VulkanRTContext() : _impl(std::make_unique<Impl>()) {}
VulkanRTContext::~VulkanRTContext() = default;
bool VulkanRTContext::init(const glm::ivec2 &, bool, bool) { return false; }
void VulkanRTContext::deinit() {}
bool VulkanRTContext::isReady() const { return false; }
const std::string &VulkanRTContext::lastError() const { return _impl->error; }
VulkanRTContext::SharedTextures VulkanRTContext::sharedGlTextures() const { return {}; }
void VulkanRTContext::signalGlDone() {}
bool VulkanRTContext::traceAndDenoise(const RayTraceSceneData &) { return false; }
void VulkanRTContext::waitVkDone() {}
bool VulkanRTContext::buildSyntheticSceneTest(const graphics::Mesh &) { return false; }
VulkanRTContext::Stats VulkanRTContext::stats() const {
    Stats s;
    s.error = _impl->error;
    return s;
}
std::string VulkanRTContext::statsJson() const {
    return "{\"ready\":0,\"error\":\"Vulkan RT requires Windows\"}";
}

} // namespace scene

} // namespace reone

#endif
