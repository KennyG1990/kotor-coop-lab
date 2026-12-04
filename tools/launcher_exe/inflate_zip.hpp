// KotOR: Unscripted — Self-contained RFC 1951 DEFLATE + ZIP Central Directory Unpacker
// Copyright (C) 2026 KennyG1990 — Licensed under GPL-3.0-or-later.
// Zero external DLL dependencies: verifies CRC-32 on every extracted entry and refuses path traversal.
#pragma once

#include <cstdint>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <functional>
#include <stdexcept>
#include <string>
#include <vector>

#ifdef _WIN32
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#endif

namespace unscripted_zip {

inline uint32_t crc32_compute(const uint8_t* data, size_t len, uint32_t seed = 0) {
    static uint32_t table[256];
    static bool initialized = false;
    if (!initialized) {
        for (uint32_t i = 0; i < 256; ++i) {
            uint32_t c = i;
            for (int k = 0; k < 8; ++k) {
                c = (c & 1) ? (0xEDB88320u ^ (c >> 1)) : (c >> 1);
            }
            table[i] = c;
        }
        initialized = true;
    }
    uint32_t crc = ~seed;
    for (size_t i = 0; i < len; ++i) {
        crc = table[(crc ^ data[i]) & 0xFFu] ^ (crc >> 8);
    }
    return ~crc;
}

// Compact RFC 1951 raw DEFLATE decompressor
class BitReader {
public:
    BitReader(const uint8_t* src, size_t len) : src_(src), len_(len), pos_(0), bitbuf_(0), bitcnt_(0) {}

    uint32_t bits(int count) {
        while (bitcnt_ < count) {
            if (pos_ >= len_) {
                throw std::runtime_error("Truncated DEFLATE stream inside installer archive.");
            }
            bitbuf_ |= static_cast<uint64_t>(src_[pos_++]) << bitcnt_;
            bitcnt_ += 8;
        }
        uint32_t out = static_cast<uint32_t>(bitbuf_ & ((1ULL << count) - 1ULL));
        bitbuf_ >>= count;
        bitcnt_ -= count;
        return out;
    }

    void align_byte() {
        bitbuf_ >>= (bitcnt_ & 7);
        bitcnt_ &= ~7;
    }

    void read_bytes(uint8_t* dst, size_t n) {
        align_byte();
        while (n > 0 && bitcnt_ >= 8) {
            *dst++ = static_cast<uint8_t>(bitbuf_ & 0xFFu);
            bitbuf_ >>= 8;
            bitcnt_ -= 8;
            --n;
        }
        if (pos_ + n > len_) {
            throw std::runtime_error("Truncated uncompressed block inside DEFLATE stream.");
        }
        if (n > 0) {
            std::memcpy(dst, src_ + pos_, n);
            pos_ += n;
        }
    }

private:
    const uint8_t* src_;
    size_t len_;
    size_t pos_;
    uint64_t bitbuf_;
    int bitcnt_;
};

struct HuffTree {
    uint16_t counts[16]{};
    uint16_t symbols[320]{};

    void build(const uint8_t* lengths, int num_syms) {
        std::memset(counts, 0, sizeof(counts));
        for (int i = 0; i < num_syms; ++i) {
            if (lengths[i] > 15) throw std::runtime_error("Invalid Huffman code length.");
            if (lengths[i]) counts[lengths[i]]++;
        }
        uint16_t offsets[16]{};
        uint16_t sum = 0;
        for (int len = 1; len <= 15; ++len) {
            offsets[len] = sum;
            sum += counts[len];
        }
        for (int i = 0; i < num_syms; ++i) {
            if (lengths[i]) {
                symbols[offsets[lengths[i]]++] = static_cast<uint16_t>(i);
            }
        }
    }

    int decode(BitReader& br) const {
        int code = 0;
        int first = 0;
        int index = 0;
        for (int len = 1; len <= 15; ++len) {
            code |= static_cast<int>(br.bits(1));
            int count = counts[len];
            if (code - count < first) {
                return symbols[index + (code - first)];
            }
            index += count;
            first += count;
            first <<= 1;
            code <<= 1;
        }
        throw std::runtime_error("Invalid Huffman symbol in archive stream.");
    }
};

inline void inflate_raw(const uint8_t* comp, size_t comp_len, std::vector<uint8_t>& out, size_t expected_size) {
    out.clear();
    out.reserve(expected_size);
    BitReader br(comp, comp_len);

    static const uint16_t len_base[29] = {
        3,4,5,6,7,8,9,10,11,13,15,17,19,23,27,31,35,43,51,59,67,83,99,115,131,163,195,227,258
    };
    static const uint8_t len_extra[29] = {
        0,0,0,0,0,0,0,0,1,1,1,1,2,2,2,2,3,3,3,3,4,4,4,4,5,5,5,5,0
    };
    static const uint16_t dist_base[30] = {
        1,2,3,4,5,7,9,13,17,25,33,49,65,97,129,193,257,385,513,769,1025,1537,2049,3073,4097,6145,8193,12289,16385,24577
    };
    static const uint8_t dist_extra[30] = {
        0,0,0,0,1,1,2,2,3,3,4,4,5,5,6,6,7,7,8,8,9,9,10,10,11,11,12,12,13,13
    };
    static const uint8_t clen_order[19] = {
        16,17,18,0,8,7,9,6,10,5,11,4,12,3,13,2,14,1,15
    };

    bool final_block = false;
    while (!final_block) {
        final_block = (br.bits(1) != 0);
        uint32_t btype = br.bits(2);
        if (btype == 0) {
            uint8_t hdr[4];
            br.read_bytes(hdr, 4);
            uint16_t len = static_cast<uint16_t>(hdr[0] | (hdr[1] << 8));
            uint16_t nlen = static_cast<uint16_t>(hdr[2] | (hdr[3] << 8));
            if (static_cast<uint16_t>(~nlen) != len) {
                throw std::runtime_error("Corrupt stored DEFLATE block length.");
            }
            size_t old_sz = out.size();
            out.resize(old_sz + len);
            if (len > 0) br.read_bytes(out.data() + old_sz, len);
        } else if (btype == 1 || btype == 2) {
            HuffTree litlen_tree, dist_tree;
            if (btype == 1) {
                uint8_t ll[288], dl[32];
                for (int i = 0; i <= 143; ++i) ll[i] = 8;
                for (int i = 144; i <= 255; ++i) ll[i] = 9;
                for (int i = 256; i <= 279; ++i) ll[i] = 7;
                for (int i = 280; i <= 287; ++i) ll[i] = 8;
                for (int i = 0; i < 32; ++i) dl[i] = 5;
                litlen_tree.build(ll, 288);
                dist_tree.build(dl, 32);
            } else {
                int hlit = static_cast<int>(br.bits(5)) + 257;
                int hdist = static_cast<int>(br.bits(5)) + 1;
                int hclen = static_cast<int>(br.bits(4)) + 4;
                uint8_t clen[19]{};
                for (int i = 0; i < hclen; ++i) {
                    clen[clen_order[i]] = static_cast<uint8_t>(br.bits(3));
                }
                HuffTree code_tree;
                code_tree.build(clen, 19);
                uint8_t lengths[320]{};
                int idx = 0;
                while (idx < hlit + hdist) {
                    int sym = code_tree.decode(br);
                    if (sym < 16) {
                        lengths[idx++] = static_cast<uint8_t>(sym);
                    } else if (sym == 16) {
                        if (idx == 0) throw std::runtime_error("Invalid repeat code in dynamic Huffman header.");
                        int rep = static_cast<int>(br.bits(2)) + 3;
                        uint8_t prev = lengths[idx - 1];
                        while (rep-- > 0 && idx < hlit + hdist) lengths[idx++] = prev;
                    } else if (sym == 17) {
                        int rep = static_cast<int>(br.bits(3)) + 3;
                        while (rep-- > 0 && idx < hlit + hdist) lengths[idx++] = 0;
                    } else if (sym == 18) {
                        int rep = static_cast<int>(br.bits(7)) + 11;
                        while (rep-- > 0 && idx < hlit + hdist) lengths[idx++] = 0;
                    } else {
                        throw std::runtime_error("Unknown code-length symbol.");
                    }
                }
                litlen_tree.build(lengths, hlit);
                dist_tree.build(lengths + hlit, hdist);
            }

            while (true) {
                int sym = litlen_tree.decode(br);
                if (sym < 256) {
                    out.push_back(static_cast<uint8_t>(sym));
                } else if (sym == 256) {
                    break;
                } else {
                    int lidx = sym - 257;
                    if (lidx < 0 || lidx >= 29) throw std::runtime_error("Invalid match length code.");
                    size_t length = len_base[lidx] + br.bits(len_extra[lidx]);
                    int didx = dist_tree.decode(br);
                    if (didx < 0 || didx >= 30) throw std::runtime_error("Invalid distance code.");
                    size_t dist = dist_base[didx] + br.bits(dist_extra[didx]);
                    if (dist == 0 || dist > out.size()) throw std::runtime_error("Invalid lookback distance.");
                    size_t start = out.size() - dist;
                    for (size_t k = 0; k < length; ++k) {
                        out.push_back(out[start + k]);
                    }
                }
            }
        } else {
            throw std::runtime_error("Reserved DEFLATE block type encountered.");
        }
    }
}

inline uint16_t rd16(const uint8_t* p) {
    return static_cast<uint16_t>(p[0] | (uint16_t(p[1]) << 8));
}
inline uint32_t rd32(const uint8_t* p) {
    return static_cast<uint32_t>(p[0] | (uint32_t(p[1]) << 8) | (uint32_t(p[2]) << 16) | (uint32_t(p[3]) << 24));
}

struct TrailerInfo {
    bool has_payload = false;
    uint64_t zip_offset = 0;
    uint64_t zip_size = 0;
};

// Footer format appended by tools/package.py: [uint64_t zip_offset][uint64_t zip_size]["KOTORUNS" (8 bytes)]
inline TrailerInfo inspect_self_trailer(const std::filesystem::path& exe_path) {
    TrailerInfo info{};
    std::ifstream in(exe_path, std::ios::binary | std::ios::ate);
    if (!in) return info;
    uint64_t total = static_cast<uint64_t>(in.tellg());
    if (total < 64) return info;
    in.seekg(static_cast<std::streamoff>(total - 24));
    uint8_t tail[24]{};
    in.read(reinterpret_cast<char*>(tail), 24);
    if (std::memcmp(tail + 16, "KOTORUNS", 8) != 0) {
        return info;
    }
    uint64_t off = 0, sz = 0;
    std::memcpy(&off, tail, 8);
    std::memcpy(&sz, tail + 8, 8);
    if (off > 0 && sz > 22 && off + sz + 24 == total) {
        info.has_payload = true;
        info.zip_offset = off;
        info.zip_size = sz;
    }
    return info;
}

using ProgressCallback = std::function<void(size_t current, size_t total, const std::string& name)>;

inline size_t extract_zip_region(const std::filesystem::path& archive_file,
                                 uint64_t zip_offset,
                                 uint64_t zip_size,
                                 const std::filesystem::path& dest_root,
                                 bool strip_single_top_folder,
                                 ProgressCallback on_progress) {
    std::ifstream in(archive_file, std::ios::binary);
    if (!in) throw std::runtime_error("Cannot open installer binary for reading.");

    // Locate End of Central Directory (EOCD) in the last 65 KB of the ZIP region
    uint64_t search_len = (zip_size < 65558ULL) ? zip_size : 65558ULL;
    std::vector<uint8_t> tail(static_cast<size_t>(search_len));
    in.seekg(static_cast<std::streamoff>(zip_offset + zip_size - search_len));
    in.read(reinterpret_cast<char*>(tail.data()), static_cast<std::streamsize>(search_len));

    ptrdiff_t eocd_pos = -1;
    for (ptrdiff_t i = static_cast<ptrdiff_t>(tail.size()) - 22; i >= 0; --i) {
        if (rd32(tail.data() + i) == 0x06054b50u) {
            eocd_pos = i;
            break;
        }
    }
    if (eocd_pos < 0) {
        throw std::runtime_error("Invalid ZIP central directory in installer archive.");
    }

    uint16_t total_entries = rd16(tail.data() + eocd_pos + 10);
    uint32_t cd_size = rd32(tail.data() + eocd_pos + 12);
    uint32_t cd_offset = rd32(tail.data() + eocd_pos + 16);

    std::vector<uint8_t> cd(cd_size);
    in.seekg(static_cast<std::streamoff>(zip_offset + cd_offset));
    in.read(reinterpret_cast<char*>(cd.data()), static_cast<std::streamsize>(cd_size));

    struct Entry {
        std::string name;
        uint16_t method;
        uint32_t crc;
        uint32_t comp_size;
        uint32_t uncomp_size;
        uint32_t local_hdr_off;
        bool is_dir;
    };
    std::vector<Entry> entries;
    entries.reserve(total_entries);

    size_t p = 0;
    std::string common_prefix;
    bool prefix_consistent = strip_single_top_folder;

    while (p + 46 <= cd.size() && entries.size() < total_entries) {
        if (rd32(cd.data() + p) != 0x02014b50u) {
            throw std::runtime_error("Corrupt central directory entry signature.");
        }
        uint16_t method = rd16(cd.data() + p + 10);
        uint32_t crc = rd32(cd.data() + p + 16);
        uint32_t comp_sz = rd32(cd.data() + p + 20);
        uint32_t uncomp_sz = rd32(cd.data() + p + 24);
        uint16_t name_len = rd16(cd.data() + p + 28);
        uint16_t extra_len = rd16(cd.data() + p + 30);
        uint16_t comment_len = rd16(cd.data() + p + 32);
        uint32_t local_off = rd32(cd.data() + p + 42);

        if (p + 46 + name_len > cd.size()) throw std::runtime_error("Truncated filename in central directory.");
        std::string name(reinterpret_cast<const char*>(cd.data() + p + 46), name_len);
        for (char& ch : name) {
            if (ch == '\\') ch = '/';
        }
        bool is_dir = (!name.empty() && name.back() == '/');

        if (prefix_consistent) {
            auto slash = name.find('/');
            if (slash == std::string::npos) {
                prefix_consistent = false;
            } else {
                std::string top = name.substr(0, slash + 1);
                if (common_prefix.empty()) common_prefix = top;
                else if (common_prefix != top) prefix_consistent = false;
            }
        }

        entries.push_back(Entry{name, method, crc, comp_sz, uncomp_sz, local_off, is_dir});
        p += 46 + name_len + extra_len + comment_len;
    }

    std::filesystem::create_directories(dest_root);
    std::filesystem::path canon_dest = std::filesystem::weakly_canonical(dest_root);

    // Best-effort sweep of prior `.old_update` rename-aside leftovers once locks have cleared
    {
        std::error_code ec;
        for (std::filesystem::recursive_directory_iterator it(canon_dest, std::filesystem::directory_options::skip_permission_denied, ec), end;
             !ec && it != end;
             it.increment(ec)) {
            std::error_code fec;
            if (it->is_regular_file(fec) && it->path().extension() == L".old_update") {
                std::filesystem::remove(it->path(), fec);
            }
        }
    }

    std::vector<uint8_t> comp_buf;
    std::vector<uint8_t> out_buf;
    size_t files_written = 0;

    for (size_t i = 0; i < entries.size(); ++i) {
        const auto& e = entries[i];
        std::string rel = (prefix_consistent && !common_prefix.empty() && e.name.size() >= common_prefix.size())
            ? e.name.substr(common_prefix.size())
            : e.name;
        if (rel.empty()) continue;

        std::filesystem::path out_path = std::filesystem::weakly_canonical(canon_dest / std::filesystem::u8path(rel));
        // Path-traversal guard: extracted path must live inside canon_dest
        auto rel_check = out_path.lexically_relative(canon_dest);
        if (rel_check.empty() || rel_check.native().rfind(L"..", 0) == 0) {
            throw std::runtime_error("Refused unsafe path in archive: " + rel);
        }

        if (e.is_dir) {
            std::filesystem::create_directories(out_path);
            continue;
        }

        if (on_progress) {
            on_progress(i + 1, entries.size(), rel);
        }

        std::filesystem::create_directories(out_path.parent_path());

        uint8_t lhdr[30]{};
        in.seekg(static_cast<std::streamoff>(zip_offset + e.local_hdr_off));
        in.read(reinterpret_cast<char*>(lhdr), 30);
        if (rd32(lhdr) != 0x04034b50u) {
            throw std::runtime_error("Corrupt local file header for " + rel);
        }
        uint16_t l_name = rd16(lhdr + 26);
        uint16_t l_extra = rd16(lhdr + 28);
        in.seekg(static_cast<std::streamoff>(zip_offset + e.local_hdr_off + 30 + l_name + l_extra));

        comp_buf.resize(e.comp_size);
        if (e.comp_size > 0) {
            in.read(reinterpret_cast<char*>(comp_buf.data()), static_cast<std::streamsize>(e.comp_size));
        }

        const uint8_t* write_ptr = nullptr;
        size_t write_len = 0;
        if (e.method == 0) {
            if (e.comp_size != e.uncomp_size) throw std::runtime_error("Stored size mismatch for " + rel);
            write_ptr = comp_buf.data();
            write_len = comp_buf.size();
        } else if (e.method == 8) {
            inflate_raw(comp_buf.data(), comp_buf.size(), out_buf, e.uncomp_size);
            if (out_buf.size() != e.uncomp_size) {
                throw std::runtime_error("Decompressed size mismatch for " + rel);
            }
            write_ptr = out_buf.data();
            write_len = out_buf.size();
        } else {
            throw std::runtime_error("Unsupported ZIP compression method on " + rel);
        }

        uint32_t actual_crc = crc32_compute(write_ptr, write_len);
        if (actual_crc != e.crc) {
            throw std::runtime_error("CRC-32 integrity check failed on " + rel);
        }

        // Fast-skip unchanged identical files so memory-mapped DLLs (e.g. libcrypto-3.dll / python312.dll) never lock updates
        {
            std::error_code ec;
            if (std::filesystem::is_regular_file(out_path, ec)
                && std::filesystem::file_size(out_path, ec) == write_len) {
                bool identical = (write_len == 0);
                if (!identical) {
                    std::ifstream cur_in(out_path, std::ios::binary);
                    if (cur_in) {
                        std::vector<uint8_t> cur_buf(write_len);
                        if (cur_in.read(reinterpret_cast<char*>(cur_buf.data()), static_cast<std::streamsize>(write_len))
                            && crc32_compute(cur_buf.data(), write_len) == e.crc
                            && std::memcmp(cur_buf.data(), write_ptr, write_len) == 0) {
                            identical = true;
                        }
                    }
                }
                if (identical) {
                    ++files_written;
                    continue;
                }
            }
        }

        std::ofstream out(out_path, std::ios::binary | std::ios::trunc);
#ifdef _WIN32
        if (!out) {
            std::error_code ec;
            if (std::filesystem::is_regular_file(out_path, ec)) {
                std::filesystem::path aside = out_path;
                aside += L".old_update";
                if (MoveFileExW(out_path.c_str(), aside.c_str(), MOVEFILE_REPLACE_EXISTING)) {
                    out.open(out_path, std::ios::binary | std::ios::trunc);
                }
            }
        }
#endif
        if (!out) {
            throw std::runtime_error(
                "Cannot write file (close KotOR: Unscripted / Server first, or check folder permissions): "
                + out_path.u8string()
            );
        }
        if (write_len > 0) {
            out.write(reinterpret_cast<const char*>(write_ptr), static_cast<std::streamsize>(write_len));
        }
        out.close();
        ++files_written;
    }

    return files_written;
}

} // namespace unscripted_zip
