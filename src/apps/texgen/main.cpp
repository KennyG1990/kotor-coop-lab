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

#include "reone/graphics/format/tgareader.h"
#include "reone/graphics/format/tgawriter.h"
#include "reone/graphics/format/tpcreader.h"
#include "reone/graphics/format/txireader.h"
#include "reone/graphics/texture.h"
#include "reone/graphics/textureutil.h"
#include "reone/system/exception/validation.h"
#include "reone/system/stream/memoryinput.h"
#include "reone/texgen/job.h"

using namespace reone;
using namespace reone::graphics;
using namespace reone::resource;
using namespace reone::texgen;

namespace po = boost::program_options;

namespace {

std::string lowerCopy(const std::string &s) {
    return boost::to_lower_copy(s);
}

bool endsWith(const std::string &s, const char *suffix) {
    size_t n = std::strlen(suffix);
    return s.size() >= n && s.compare(s.size() - n, n, suffix) == 0;
}

bool matchOnlyGlob(const std::string &only, const std::string &name) {
    if (only.empty()) {
        return true;
    }
    std::stringstream ss(only);
    std::string pat;
    while (std::getline(ss, pat, ',')) {
        boost::trim(pat);
        if (!pat.empty() && globMatch(pat, name)) {
            return true;
        }
    }
    return false;
}

void writeAtomicBytes(const std::filesystem::path &path, const ByteBuffer &bytes) {
    auto tmp = path;
    tmp += ".tmp";
    {
        std::ofstream out(tmp, std::ios::binary | std::ios::trunc);
        if (!out) {
            throw std::runtime_error("cannot write " + tmp.string());
        }
        out.write(bytes.data(), static_cast<std::streamsize>(bytes.size()));
        if (!out) {
            throw std::runtime_error("cannot write " + tmp.string());
        }
    }
    std::filesystem::rename(tmp, path);
}

bool alphaIsCutout(const Image &image) {
    size_t count = static_cast<size_t>(image.width) * image.height;
    size_t clear = 0;
    size_t binary = 0;
    for (size_t i = 0; i < count; ++i) {
        float a = image.rgba[i * 4 + 3];
        if (a < 0.1f) {
            ++clear;
            ++binary;
        } else if (a > 0.9f) {
            ++binary;
        }
    }
    return count > 0 && binary >= count * 9 / 10 && clear >= count / 50;
}

std::shared_ptr<Texture> decodeSourceTexture(const TextureSource &source, const SourceSet &sources, Texture::Features &features) {
    ByteBuffer bytes = source.read();
    if (source.type == ResType::Tpc) {
        MemoryInputStream stream(bytes);
        TpcReader reader(stream, source.name, TextureUsage::Default);
        reader.load();
        auto tex = reader.texture();
        if (tex) {
            features = tex->features();
        }
        return tex;
    }
    MemoryInputStream stream(bytes);
    TgaReader reader(stream, source.name, TextureUsage::Default);
    reader.load();
    auto tex = reader.texture();
    if (auto found = sources.txis.find(source.name); found != sources.txis.end()) {
        if (auto looseTxi = found->second()) {
            MemoryInputStream txiStream(*looseTxi);
            TxiReader txi;
            txi.load(txiStream);
            features = txi.features();
        }
    }
    return tex;
}

TextureInfo buildTextureInfo(const std::string &name, const Texture &tex, const Texture::Features &features, const Image &img) {
    TextureInfo info;
    info.name = name;
    info.width = img.width;
    info.height = img.height;
    info.hasAlpha = hasAlphaChannel(tex.pixelFormat());
    info.cutout = features.blending == Texture::Blending::PunchThrough || (info.hasAlpha && alphaIsCutout(img));
    info.decal = features.decal;
    info.font = features.numChars > 0;
    info.shiny = !features.envmapTexture.empty() || !features.bumpyShinyTexture.empty();
    return info;
}

std::optional<Image> readLooseTga(const std::filesystem::path &path, const std::string &name) {
    std::error_code ec;
    if (!std::filesystem::is_regular_file(path, ec)) {
        return std::nullopt;
    }
    std::ifstream in(path, std::ios::binary);
    if (!in) {
        throw std::runtime_error("cannot open " + path.string());
    }
    ByteBuffer bytes((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
    MemoryInputStream stream(bytes);
    TgaReader reader(stream, name, TextureUsage::Default);
    reader.load();
    if (!reader.texture()) {
        return std::nullopt;
    }
    return imageFromTexture(*reader.texture());
}

const char *blendingName(Texture::Blending b) {
    switch (b) {
    case Texture::Blending::Default:
        return "default";
    case Texture::Blending::Additive:
        return "additive";
    case Texture::Blending::PunchThrough:
        return "punchthrough";
    default:
        return "none";
    }
}

int runExtract(const SourceSet &sources, const Rules &rules, const std::filesystem::path &outDir,
               const std::string &only, float baseStrength, bool quiet) {
    std::filesystem::create_directories(outDir);
    boost::json::array entries;
    size_t extracted = 0;
    size_t skipped = 0;
    size_t failed = 0;
    for (const auto &[name, source] : sources.textures) {
        if (!matchOnlyGlob(only, name)) {
            continue;
        }
        try {
            Texture::Features features;
            auto tex = decodeSourceTexture(source, sources, features);
            if (!tex || tex->isCubeMap() || tex->layers().size() > 1 ||
                features.procedureType != Texture::ProcedureType::Invalid ||
                features.numX * features.numY > 1) {
                ++skipped;
                continue;
            }
            Image img = imageFromTexture(*tex);
            TextureInfo info = buildTextureInfo(name, *tex, features, img);
            Decision decision = rules.classify(info, baseStrength);
            if (only.empty() && decision.action == Action::Skip) {
                ++skipped;
                continue;
            }
            TgaWriter writer(img.width, img.height, PixelFormat::RGBA8, toBytes(img, 4), TgaOrigin::BottomLeft);
            writeAtomicBytes(outDir / (name + ".tga"), writer.toBytes());

            boost::json::object obj;
            obj["name"] = name;
            obj["width"] = img.width;
            obj["height"] = img.height;
            obj["hasAlpha"] = info.hasAlpha;
            obj["shiny"] = info.shiny;
            obj["cutout"] = info.cutout;
            obj["class"] = decision.className;
            obj["action"] = decision.action == Action::Skip ? "skip" : "generate";
            obj["strength"] = decision.strength;
            obj["envmap"] = features.envmapTexture;
            obj["blending"] = blendingName(features.blending);
            entries.push_back(std::move(obj));
            ++extracted;
            if (!quiet) {
                std::cout << "extract " << name << " " << img.width << "x" << img.height
                          << " class=" << decision.className << " shiny=" << info.shiny
                          << " hasAlpha=" << info.hasAlpha << std::endl;
            }
        } catch (const std::exception &e) {
            ++failed;
            std::cerr << "extract " << name << " FAILED " << e.what() << std::endl;
        }
    }
    boost::json::object root;
    root["tool"] = "texgen-extract";
    root["textures"] = std::move(entries);
    std::string metaText = boost::json::serialize(root);
    ByteBuffer metaBytes(metaText.begin(), metaText.end());
    writeAtomicBytes(outDir / "extracted_meta.json", metaBytes);
    std::cout << "texgen: extract done: " << extracted << " extracted, " << skipped << " skipped, " << failed << " failed" << std::endl;
    return failed > 0 ? 1 : 0;
}

int runPack(const SourceSet &sources, const Rules &rules, const std::filesystem::path &inDir,
            const std::filesystem::path &outDir, const std::string &only, float baseStrength,
            MaterialCodec codec, bool quiet) {
    std::error_code ec;
    if (!std::filesystem::is_directory(inDir, ec)) {
        throw std::runtime_error("pack directory does not exist: " + inDir.string());
    }
    std::filesystem::create_directories(outDir);

    std::map<std::string, std::filesystem::path> tgaByLowerStem;
    for (const auto &entry : std::filesystem::directory_iterator(inDir, ec)) {
        if (!entry.is_regular_file()) {
            continue;
        }
        if (lowerCopy(entry.path().extension().string()) != ".tga") {
            continue;
        }
        tgaByLowerStem[lowerCopy(entry.path().stem().string())] = entry.path();
    }

    size_t packed = 0;
    size_t skipped = 0;
    size_t failed = 0;
    for (const auto &[name, path] : tgaByLowerStem) {
        if ((endsWith(name, "_d") || endsWith(name, "_n") || endsWith(name, "_m")) && !sources.has(name)) {
            continue;
        }
        if (!matchOnlyGlob(only, name)) {
            continue;
        }
        try {
            auto maybeDiffuse = readLooseTga(path, name);
            if (!maybeDiffuse) {
                ++skipped;
                continue;
            }
            const Image &diffuse = *maybeDiffuse;

            TextureInfo info;
            info.name = name;
            info.width = diffuse.width;
            info.height = diffuse.height;
            info.hasAlpha = true;
            if (auto srcIt = sources.textures.find(name); srcIt != sources.textures.end()) {
                Texture::Features features;
                if (auto origTex = decodeSourceTexture(srcIt->second, sources, features)) {
                    Image origImg = imageFromTexture(*origTex);
                    info = buildTextureInfo(name, *origTex, features, origImg);
                    info.width = diffuse.width;
                    info.height = diffuse.height;
                }
            }
            Decision decision = rules.classify(info, baseStrength);

            std::optional<Image> customNormal;
            if (auto nIt = tgaByLowerStem.find(name + "_n"); nIt != tgaByLowerStem.end()) {
                customNormal = readLooseTga(nIt->second, name + "_n");
            }
            std::optional<Image> customMaterial;
            if (auto mIt = tgaByLowerStem.find(name + "_m"); mIt != tgaByLowerStem.end()) {
                customMaterial = readLooseTga(mIt->second, name + "_m");
            }

            NormalOptions normalOpts;
            normalOpts.strength = decision.strength;
            MaterialOptions matOpts;
            matOpts.shiny = info.shiny;

            Image normalImg = customNormal ? *customNormal : generateNormalMap(diffuse, normalOpts);
            Image materialImg = customMaterial ? *customMaterial : generateMaterialMap(diffuse, matOpts);

            writeAtomicBytes(outDir / (name + "_d.dds"), encodeDiffuseDds(diffuse));
            writeAtomicBytes(outDir / (name + "_n.dds"), encodeNormalDds(normalImg));
            writeAtomicBytes(outDir / (name + "_m.dds"), encodeMaterialDds(materialImg, codec));

            for (const char *suffix : {"_d", "_n", "_m"}) {
                std::filesystem::remove(outDir / (name + suffix + ".tga"), ec);
            }
            ++packed;
            if (!quiet) {
                std::cout << "pack " << name << " " << diffuse.width << "x" << diffuse.height
                          << " class=" << decision.className << " shiny=" << info.shiny
                          << " strength=" << decision.strength << std::endl;
            }
        } catch (const std::exception &e) {
            ++failed;
            std::cerr << "pack " << name << " FAILED " << e.what() << std::endl;
        }
    }
    std::cout << "texgen: pack done: " << packed << " packed, " << skipped << " skipped, " << failed << " failed" << std::endl;
    return failed > 0 ? 1 : 0;
}

} // namespace

static const char *kUsage =
    "texgen: make normal and material maps from your own KotOR textures.\n"
    "\n"
    "  texgen --game <install dir | key | erf | rim | tga | tpc> --out <folder> [options]\n"
    "\n"
    "The output (<name>_n.dds, <name>_m.dds - or .tga with --format tga - and texgen_manifest.json) is derived from game\n"
    "files: keep it on your machine, never share or commit it.\n";

static int run(const po::variables_map &args) {
    if (args.count("print-default-rules")) {
        std::cout << boost::json::serialize(Rules::defaults().toJson()) << std::endl;
        return 0;
    }
    const bool doExtract = args.count("extract") > 0;
    const bool doPack = args.count("pack") > 0;
    if (doExtract && doPack) {
        std::cerr << "texgen: --extract and --pack cannot be used together\n";
        return 2;
    }
    if (!args.count("game") || (!doExtract && !args.count("out"))) {
        std::cerr << kUsage << "\nneeds --game and --out (see --help)\n";
        return 2;
    }

    Rules rules = args.count("rules") ? Rules::load(args["rules"].as<std::string>()) : Rules::defaults();
    SourceSet sources = scanSources(args["game"].as<std::string>());
    for (const auto &warning : sources.warnings) {
        std::cerr << "texgen: warning: " << warning << "\n";
    }

    float baseStrength = args["strength"].as<float>();
    if (baseStrength < 0.0f) {
        std::cerr << "texgen: --strength cannot be negative\n";
        return 2;
    }
    std::string only = args.count("only") ? args["only"].as<std::string>() : "";
    bool quiet = args.count("quiet") > 0;

    auto codec = args["material-codec"].as<std::string>();
    MaterialCodec materialCodec = MaterialCodec::BC7;
    if (codec == "bc7") {
        materialCodec = MaterialCodec::BC7;
    } else if (codec == "bc1") {
        materialCodec = MaterialCodec::BC1;
    } else {
        std::cerr << "texgen: --material-codec must be bc7 or bc1\n";
        return 2;
    }

    if (doExtract) {
        return runExtract(sources, rules, args["extract"].as<std::string>(), only, baseStrength, quiet);
    }
    if (doPack) {
        return runPack(sources, rules, args["pack"].as<std::string>(), args["out"].as<std::string>(),
                       only, baseStrength, materialCodec, quiet);
    }

    JobOptions options;
    options.outputDir = args["out"].as<std::string>();
    options.baseStrength = baseStrength;
    options.threads = args["threads"].as<int>();
    options.force = args.count("force") > 0;
    options.dryRun = args.count("dry-run") > 0;
    auto format = args["format"].as<std::string>();
    if (format == "dds") {
        options.format = OutputFormat::Dds;
    } else if (format == "tga") {
        options.format = OutputFormat::Tga;
    } else {
        std::cerr << "texgen: --format must be dds or tga\n";
        return 2;
    }
    options.materialCodec = materialCodec;
    options.only = only;

    std::cout << "texgen: " << sources.textures.size() << " textures found" << std::endl;
    static const char *kNames[] = {"generated", "skipped", "unchanged", "FAILED"};
    auto summary = runJob(sources, rules, options, [&](const Progress &p) {
        if (quiet && p.outcome != Outcome::Failed) {
            return;
        }
        // One line per texture, easy for a launcher to read: progress <done>/<total> <name> <outcome> [detail]
        std::cout << "progress " << p.done << "/" << p.total << " " << p.texture << " "
                  << kNames[static_cast<int>(p.outcome)];
        if (!p.detail.empty()) {
            std::cout << " " << p.detail;
        }
        std::cout << std::endl;
    });
    std::cout << "texgen: done: " << summary.generated << " generated, " << summary.unchanged << " unchanged, "
              << summary.skipped << " skipped, " << summary.failed << " failed (of " << summary.total << ")" << std::endl;
    return summary.failed > 0 ? 1 : 0;
}

int main(int argc, char **argv) {
    try {
        po::options_description description("Options");
        description.add_options()
            ("help,h", "this help")
            ("game,g", po::value<std::string>(), "a KotOR install directory, or one KEY, ERF, MOD, RIM, TGA or TPC file")
            ("out,o", po::value<std::string>(), "folder for the generated maps and the manifest")
            ("rules,r", po::value<std::string>(), "a JSON rules file (default: built-in naming-convention rules)")
            ("strength,s", po::value<float>()->default_value(2.0f), "base normal map strength")
            ("threads,j", po::value<int>()->default_value(0), "worker threads (0: one per core)")
            ("format", po::value<std::string>()->default_value("dds"), "output format: dds (BC5 normals, BC7 materials, mip maps; about a quarter of the size) or tga")
            ("material-codec", po::value<std::string>()->default_value("bc7"), "DDS material maps: bc7 or bc1 (half the size, coarser)")
            ("only", po::value<std::string>(), "only textures whose name matches this glob (* and ?, or comma-separated globs in extract/pack)")
            ("extract", po::value<std::string>(), "extract matching 2D textures as lossless BottomLeft RGBA TGA + extracted_meta.json into this folder")
            ("pack", po::value<std::string>(), "pack enhanced BottomLeft TGA files from this folder into <out>/<name>_d.dds, _n.dds, _m.dds")
            ("force", "regenerate even what the manifest says is up to date")
            ("dry-run", "classify and report; write nothing")
            ("quiet,q", "print only failures and the summary")
            ("print-default-rules", "print the built-in rules as JSON and exit");
        po::variables_map args;
        po::store(po::command_line_parser(argc, argv).options(description).run(), args);
        if (args.count("help")) {
            std::cout << kUsage << "\n" << description << std::endl;
            return 0;
        }
        po::notify(args);
        return run(args);
    } catch (const std::exception &e) {
        std::cerr << "texgen: " << e.what() << std::endl;
        return 1;
    }
}
