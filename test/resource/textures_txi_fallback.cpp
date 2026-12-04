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

#include <gtest/gtest.h>

#include <glad/gl.h>

#include "reone/graphics/options.h"
#include "reone/graphics/texture.h"
#include "reone/resource/provider/textures.h"
#include "reone/system/threadutil.h"

#include "../fixtures/resource.h"

using namespace reone;
using namespace reone::graphics;
using namespace reone::resource;

using testing::NiceMock;
using testing::Return;

namespace {

void GLAD_API_PTR nopGenTextures(GLsizei n, GLuint *textures) {
    for (GLsizei i = 0; i < n; ++i) {
        textures[i] = static_cast<GLuint>(i + 1);
    }
}
void GLAD_API_PTR nopBindTexture(GLenum, GLuint) {}
void GLAD_API_PTR nopTexParameteri(GLenum, GLenum, GLint) {}
void GLAD_API_PTR nopTexParameterf(GLenum, GLenum, GLfloat) {}
void GLAD_API_PTR nopTexParameterfv(GLenum, GLenum, const GLfloat *) {}
void GLAD_API_PTR nopTexImage2D(GLenum, GLint, GLint, GLsizei, GLsizei, GLint, GLenum, GLenum, const void *) {}
void GLAD_API_PTR nopGenerateMipmap(GLenum) {}
void GLAD_API_PTR nopGetFloatv(GLenum, GLfloat *data) {
    if (data) {
        *data = 1.0f;
    }
}
void GLAD_API_PTR nopDeleteTextures(GLsizei, const GLuint *) {}

struct ScopedTextureGLStubs {
    decltype(glad_glGenTextures) origGenTextures {glad_glGenTextures};
    decltype(glad_glBindTexture) origBindTexture {glad_glBindTexture};
    decltype(glad_glTexParameteri) origTexParameteri {glad_glTexParameteri};
    decltype(glad_glTexParameterf) origTexParameterf {glad_glTexParameterf};
    decltype(glad_glTexParameterfv) origTexParameterfv {glad_glTexParameterfv};
    decltype(glad_glTexImage2D) origTexImage2D {glad_glTexImage2D};
    decltype(glad_glGenerateMipmap) origGenerateMipmap {glad_glGenerateMipmap};
    decltype(glad_glGetFloatv) origGetFloatv {glad_glGetFloatv};
    decltype(glad_glDeleteTextures) origDeleteTextures {glad_glDeleteTextures};

    ScopedTextureGLStubs() {
        glad_glGenTextures = nopGenTextures;
        glad_glBindTexture = nopBindTexture;
        glad_glTexParameteri = nopTexParameteri;
        glad_glTexParameterf = nopTexParameterf;
        glad_glTexParameterfv = nopTexParameterfv;
        glad_glTexImage2D = nopTexImage2D;
        glad_glGenerateMipmap = nopGenerateMipmap;
        glad_glGetFloatv = nopGetFloatv;
        glad_glDeleteTextures = nopDeleteTextures;
    }

    ~ScopedTextureGLStubs() {
        glad_glGenTextures = origGenTextures;
        glad_glBindTexture = origBindTexture;
        glad_glTexParameteri = origTexParameteri;
        glad_glTexParameterf = origTexParameterf;
        glad_glTexParameterfv = origTexParameterfv;
        glad_glTexImage2D = origTexImage2D;
        glad_glGenerateMipmap = origGenerateMipmap;
        glad_glGetFloatv = origGetFloatv;
        glad_glDeleteTextures = origDeleteTextures;
    }
};

ByteBuffer make1x1RgbaTga() {
    ByteBuffer buf(22, 0);
    buf[2] = 2;   // TGADataType::RGBA
    buf[12] = 1;  // width = 1 LE
    buf[14] = 1;  // height = 1 LE
    buf[16] = 32; // bpp = 32
    buf[17] = 8;  // alpha bits = 8, flipY = 0
    buf[18] = 0xff;
    buf[19] = 0x80;
    buf[20] = 0x40;
    buf[21] = 0xff;
    return buf;
}

ByteBuffer make1x1RgbaTpc(const std::string &embeddedTxi) {
    ByteBuffer buf(128 + 4 + embeddedTxi.size(), 0);
    // dataSize (0..3) = 0 -> uncompressed, alphaTest (4..7) = 0.0f
    buf[8] = 1;  // width = 1 LE
    buf[10] = 1; // height = 1 LE
    buf[12] = 4; // EncodingType::RGBA
    buf[13] = 1; // numMipMaps = 1
    // 1x1 RGBA pixel at offset 128..131
    buf[128] = 0xff;
    buf[129] = 0x80;
    buf[130] = 0x40;
    buf[131] = 0xff;
    for (size_t i = 0; i < embeddedTxi.size(); ++i) {
        buf[132 + i] = static_cast<uint8_t>(embeddedTxi[i]);
    }
    return buf;
}

ByteBuffer bytesOf(const std::string &s) {
    return ByteBuffer(s.begin(), s.end());
}

TEST(TexturesTxiFallback, loose_override_tga_without_txi_inherits_stock_tpc_txi) {
    markMainThread();
    ScopedTextureGLStubs glStubs;
    GraphicsOptions options;
    NiceMock<MockResources> resources;
    Textures textures(options, resources);

    EXPECT_CALL(resources, find(ResourceId("armor_mod", ResType::Tga)))
        .WillRepeatedly(Return(Resource {make1x1RgbaTga()}));
    EXPECT_CALL(resources, find(ResourceId("armor_mod", ResType::Txi)))
        .WillRepeatedly(Return(std::nullopt));
    EXPECT_CALL(resources, find(ResourceId("armor_mod", ResType::Tpc)))
        .WillRepeatedly(Return(Resource {make1x1RgbaTpc("envmaptexture cm_baremetal\n")}));

    auto tex = textures.get("armor_mod", TextureUsage::MainTex);
    ASSERT_NE(nullptr, tex);
    EXPECT_EQ("cm_baremetal", tex->features().envmapTexture);
}

TEST(TexturesTxiFallback, loose_nonempty_txi_overrides_stock_tpc_txi) {
    markMainThread();
    ScopedTextureGLStubs glStubs;
    GraphicsOptions options;
    NiceMock<MockResources> resources;
    Textures textures(options, resources);

    EXPECT_CALL(resources, find(ResourceId("armor_mod", ResType::Tga)))
        .WillRepeatedly(Return(Resource {make1x1RgbaTga()}));
    EXPECT_CALL(resources, find(ResourceId("armor_mod", ResType::Txi)))
        .WillRepeatedly(Return(Resource {bytesOf("envmaptexture custom_env\n")}));
    EXPECT_CALL(resources, find(ResourceId("armor_mod", ResType::Tpc)))
        .WillRepeatedly(Return(Resource {make1x1RgbaTpc("envmaptexture cm_baremetal\n")}));

    auto tex = textures.get("armor_mod", TextureUsage::MainTex);
    ASSERT_NE(nullptr, tex);
    EXPECT_EQ("custom_env", tex->features().envmapTexture);
}

TEST(TexturesTxiFallback, explicit_empty_loose_txi_suppresses_tpc_fallback) {
    markMainThread();
    ScopedTextureGLStubs glStubs;
    GraphicsOptions options;
    NiceMock<MockResources> resources;
    Textures textures(options, resources);

    EXPECT_CALL(resources, find(ResourceId("armor_mod", ResType::Tga)))
        .WillRepeatedly(Return(Resource {make1x1RgbaTga()}));
    EXPECT_CALL(resources, find(ResourceId("armor_mod", ResType::Txi)))
        .WillRepeatedly(Return(Resource {ByteBuffer {}}));
    EXPECT_CALL(resources, find(ResourceId("armor_mod", ResType::Tpc)))
        .WillRepeatedly(Return(Resource {make1x1RgbaTpc("envmaptexture cm_baremetal\n")}));

    auto tex = textures.get("armor_mod", TextureUsage::MainTex);
    ASSERT_NE(nullptr, tex);
    EXPECT_TRUE(tex->features().envmapTexture.empty());
}

} // namespace
