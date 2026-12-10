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

#include "reone/resource/provider/2das.h"

#include "reone/resource/format/2dareader.h"
#include "reone/resource/resources.h"
#include "reone/system/loadtelemetry.h"

#include <chrono>
#include "reone/system/stream/memoryinput.h"

namespace reone {

namespace resource {

std::shared_ptr<TwoDA> TwoDAs::get(const std::string &resRef) {
    return _cache.getOrAdd(resRef, [this, &resRef]() {
        auto start = std::chrono::steady_clock::now();
        auto res = _resources.find(ResourceId(resRef, ResType::TwoDA));
        if (!res) {
            return std::shared_ptr<TwoDA>();
        }
        try {
            MemoryInputStream stream(res->data);
            TwoDAReader reader(stream);
            reader.load();
            double ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - start).count();
            loadtelemetry::recordFileLoaded(resRef + ".2da", "2da", ms, true);
            return reader.twoDA();
        } catch (const std::exception &ex) {
            loadtelemetry::emitFileError(resRef + ".2da", "2da", ex.what());
            throw;
        }
    });
}

} // namespace resource

} // namespace reone
