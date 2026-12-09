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

#include "reone/game/script/runner.h"

#include <cstring>

#include <boost/algorithm/string/case_conv.hpp>

#include "reone/game/script/savedsituation.h"
#include "reone/game/game.h"
#include "reone/resource/k2merge.h"
#include "reone/resource/provider/scripts.h"
#include "reone/script/executioncontext.h"
#include "reone/script/routines.h"
#include "reone/script/virtualmachine.h"


using namespace reone::script;

namespace reone {

namespace game {

IRoutines *ScriptRunner::routinesFor(const ScriptProgram &program) {
    if (resource::isK2ScriptName(program.name())) {
        return _k2Routines;
    }
    return &_routines;
}

bool ScriptRunner::isAllowedNestedMechanicsScript(const std::string &resRef) {
    std::string lower = boost::to_lower_copy(resRef);
    if (lower.rfind(resource::kK2ScriptPrefix, 0) == 0) {
        lower.erase(0, std::strlen(resource::kK2ScriptPrefix));
    }
    if (lower.empty()) {
        return false;
    }
    static constexpr const char *kAllowedPrefixes[] = {
        "k_sp",
        "k_sup_",
        "k_inc_",
        "k_ai_",
        "k_def_",
        "k_act_",
    };
    for (const char *prefix : kAllowedPrefixes) {
        if (lower.rfind(prefix, 0) == 0) {
            return true;
        }
    }
    return false;
}

int ScriptRunner::run(
    const std::string &resRef,
    const std::vector<Argument> &args,
    ScriptRunPolicy policy) {
    if (_suppressed) {
        return -1;
    }
    if (_noStoryMode && policy != ScriptRunPolicy::Mechanics) {
        recordSuppressedStoryEvent();
        return -1;
    }
    auto program = _scripts.get(resRef);
    if (!program)
        return -1;
    auto *routines = routinesFor(*program);
    if (!routines) {
        return -1;
    }

    auto ctx = std::make_unique<ExecutionContext>();
    ctx->routines = routines;
    ctx->isK2Script = resource::isK2ScriptName(program->name());
    ctx->args = args;

    if (policy == ScriptRunPolicy::Mechanics) {
        MechanicsScope scope(*this);
        return VirtualMachine(program, std::move(ctx)).run();
    }
    return VirtualMachine(program, std::move(ctx)).run();
}

int ScriptRunner::run(const std::string &resRef, uint32_t callerId, ScriptRunPolicy policy) {
    std::vector<Argument> args;
    if (callerId) {
        args.emplace_back(script::ArgKind::Caller, Variable::ofObject(callerId));
    }
    return run(resRef, args, policy);
}

int ScriptRunner::run(
    const SavedScriptContinuation &continuation,
    const Game &game,
    const std::vector<Argument> &args) {
    if (_suppressed || !game.hasPlayableRuntimeSession() || !continuation.isCurrent(game)) {
        return -1;
    }
    if (_noStoryMode && !continuation.isMechanicsOrigin()) {
        recordSuppressedStoryEvent();
        return -1;
    }

    // Invocation advances semantic VM state even though this runner works on a
    // copy. The untouched retail snapshot may no longer be reused by a save.
    continuation.markAdvanced();

    auto *routines = continuation._state->program ? routinesFor(*continuation._state->program) : &_routines;
    if (!routines) {
        return -1;
    }
    auto ctx = std::make_unique<ExecutionContext>();
    ctx->routines = routines;
    ctx->isK2Script = continuation._state->program && resource::isK2ScriptName(continuation._state->program->name());
    ctx->args = args;
    ctx->savedState = std::make_shared<ExecutionState>(*continuation._state);
    if (continuation.isMechanicsOrigin()) {
        MechanicsScope scope(*this);
        return VirtualMachine(continuation._state->program, std::move(ctx)).run();
    }
    return VirtualMachine(continuation._state->program, std::move(ctx)).run();
}

int ScriptRunner::run(
    const SavedScriptContinuation &continuation,
    const Game &game,
    uint32_t callerId) {
    std::vector<Argument> args;
    if (callerId) {
        args.emplace_back(script::ArgKind::Caller, Variable::ofObject(callerId));
    }
    return run(continuation, game, args);
}

} // namespace game

} // namespace reone
