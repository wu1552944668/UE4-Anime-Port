-- UE4AnimePortBridge: RE-UE4SS Lua file-queue runtime bridge for UE4-Anime-Port
-- Polls <mod_dir>/queue/requests/*.json and writes responses to <mod_dir>/queue/responses/<id>.json

local MOD_VERSION = "0.1.0"
local POLL_INTERVAL_MS = 250
local HEARTBEAT_EVERY_TICKS = 8

local function get_script_dir()
    local info = debug.getinfo(1, "S")
    local src = info and info.source or ""
    if src:sub(1, 1) == "@" then
        src = src:sub(2)
    end
    return src:match("^(.*)[/\\]") or "."
end

local MOD_ROOT = get_script_dir():gsub("[/\\]scripts$", "")
local QUEUE_DIR = MOD_ROOT .. "\\queue"
local REQ_DIR = QUEUE_DIR .. "\\requests"
local RES_DIR = QUEUE_DIR .. "\\responses"
local HEARTBEAT_PATH = QUEUE_DIR .. "\\heartbeat.json"

local function ensure_dirs()
    os.execute(string.format('mkdir "%s" >nul 2>&1', REQ_DIR))
    os.execute(string.format('mkdir "%s" >nul 2>&1', RES_DIR))
end

-- Minimal JSON encoder (handles primitives, arrays, flat/nested objects)
local function escape_str(s)
    return s:gsub("\\", "\\\\"):gsub('"', '\\"'):gsub("\n", "\\n"):gsub("\r", "\\r"):gsub("\t", "\\t")
end

local function json_encode(v)
    local t = type(v)
    if t == "nil" then
        return "null"
    elseif t == "boolean" then
        return v and "true" or "false"
    elseif t == "number" then
        if v ~= v or v == math.huge or v == -math.huge then
            return "0"
        end
        return tostring(v)
    elseif t == "string" then
        return '"' .. escape_str(v) .. '"'
    elseif t == "table" then
        local is_array = true
        local max_idx = 0
        for k, _ in pairs(v) do
            if type(k) ~= "number" or k <= 0 or math.floor(k) ~= k then
                is_array = false
                break
            end
            if k > max_idx then max_idx = k end
        end
        local parts = {}
        if is_array then
            for i = 1, max_idx do
                parts[#parts + 1] = json_encode(v[i])
            end
            return "[" .. table.concat(parts, ",") .. "]"
        else
            for k, val in pairs(v) do
                parts[#parts + 1] = '"' .. escape_str(tostring(k)) .. '":' .. json_encode(val)
            end
            return "{" .. table.concat(parts, ",") .. "}"
        end
    end
    return "null"
end

-- Lightweight field extractors for well-structured queue envelopes
local function extract_string(raw, key)
    return raw:match('"' .. key .. '"%s*:%s*"([^"]*)"')
end

local function extract_number(raw, key)
    local n = raw:match('"' .. key .. '"%s*:%s*([%-]?%d+%.?%d*)')
    return n and tonumber(n) or nil
end

local function extract_vec3(raw, key)
    local a, b, c = raw:match('"' .. key .. '"%s*:%s*%[%s*([%-]?%d+%.?%d*)%s*,%s*([%-]?%d+%.?%d*)%s*,%s*([%-]?%d+%.?%d*)%s*%]')
    if a and b and c then
        return { tonumber(a), tonumber(b), tonumber(c) }
    end
    return nil
end

local function write_atomic(target_path, content)
    local tmp_path = target_path .. ".tmp"
    local f = io.open(tmp_path, "wb")
    if not f then return false end
    f:write(content)
    f:close()
    os.remove(target_path)
    os.rename(tmp_path, target_path)
    return true
end

local function write_heartbeat()
    local payload = {
        mod = "UE4AnimePortBridge",
        version = MOD_VERSION,
        timestamp = os.time(),
        queue_dir = QUEUE_DIR,
    }
    write_atomic(HEARTBEAT_PATH, json_encode(payload))
end

local function get_player_controller()
    local pc = FindFirstOf("PlayerController")
    if pc and pc:IsValid() then
        return pc
    end
    return nil
end

local function handle_camera_get()
    local pc = get_player_controller()
    if not pc then
        return { status = "error", message = "PlayerController not found" }
    end
    local cam = pc.PlayerCameraManager
    if not cam or not cam:IsValid() then
        return { status = "error", message = "PlayerCameraManager not valid" }
    end
    local loc = cam:GetCameraLocation()
    local rot = cam:GetCameraRotation()
    local fov = cam:GetFOVAngle()
    return {
        status = "ok",
        location = { loc.X, loc.Y, loc.Z },
        rotation = { rot.Pitch, rot.Yaw, rot.Roll },
        fov = fov,
    }
end

local function handle_camera_set(raw)
    local pc = get_player_controller()
    if not pc then
        return { status = "error", message = "PlayerController not found" }
    end
    local cam = pc.PlayerCameraManager
    if not cam or not cam:IsValid() then
        return { status = "error", message = "PlayerCameraManager not valid" }
    end
    local fov = extract_number(raw, "fov")
    if fov then
        cam:SetFOV(fov)
    end
    local loc = extract_vec3(raw, "location")
    local rot = extract_vec3(raw, "rotation")
    if loc or rot then
        local vt = pc:GetViewTarget()
        if vt and vt:IsValid() then
            if loc then
                vt:K2_SetActorLocation({ X = loc[1], Y = loc[2], Z = loc[3] }, false, {}, true)
            end
            if rot then
                vt:K2_SetActorRotation({ Pitch = rot[1], Yaw = rot[2], Roll = rot[3] }, true)
            end
        end
    end
    return handle_camera_get()
end

local function handle_capture_screenshot(raw)
    local tag = extract_string(raw, "tag") or "qa"
    local pc = get_player_controller()
    if not pc then
        return { status = "error", message = "PlayerController not found" }
    end
    local ksl = StaticFindObject("/Script/Engine.Default__KismetSystemLibrary")
    if ksl and ksl:IsValid() then
        ksl:ExecuteConsoleCommand(pc, "Shot", pc)
        return { status = "ok", tag = tag, command = "Shot", timestamp = os.time() }
    end
    return { status = "error", message = "KismetSystemLibrary not available" }
end

local function handle_list_idols()
    local comps = FindAllOf("SkeletalMeshComponent") or {}
    local items = {}
    for _, comp in ipairs(comps) do
        if comp:IsValid() and comp.SkeletalMesh and comp.SkeletalMesh:IsValid() then
            local mesh_name = comp.SkeletalMesh:GetFullName()
            if mesh_name:find("chr") or mesh_name:find("SK_") then
                items[#items + 1] = mesh_name
            end
        end
    end
    return { status = "ok", count = #items, meshes = items }
end

local function process_request_file(filename)
    local full_path = REQ_DIR .. "\\" .. filename
    local f = io.open(full_path, "rb")
    if not f then return end
    local raw = f:read("*a")
    f:close()
    os.remove(full_path)

    local req_id = extract_string(raw, "id") or filename:gsub("%.json$", "")
    local action = extract_string(raw, "action") or ""
    local ok, res = pcall(function()
        if action == "ue4_camera_get" then
            return handle_camera_get()
        elseif action == "ue4_camera_set" then
            return handle_camera_set(raw)
        elseif action == "ue4_capture_screenshot" then
            return handle_capture_screenshot(raw)
        elseif action == "ue4_list_idols" then
            return handle_list_idols()
        else
            return { status = "error", message = "Unsupported action: " .. action }
        end
    end)

    local out = ok and res or { status = "error", message = tostring(res) }
    out.id = req_id
    out.action = action
    write_atomic(RES_DIR .. "\\" .. req_id .. ".json", json_encode(out))
end

local function poll_once()
    local pipe = io.popen(string.format('dir /b "%s\\*.json" 2>nul', REQ_DIR))
    if not pipe then return end
    for line in pipe:lines() do
        if line ~= "" then
            process_request_file(line)
        end
    end
    pipe:close()
end

ensure_dirs()
write_heartbeat()
print(string.format("[UE4AnimePortBridge v%s] Ready. Queue: %s\n", MOD_VERSION, QUEUE_DIR))

local tick_counter = 0
LoopAsync(POLL_INTERVAL_MS, function()
    tick_counter = tick_counter + 1
    if tick_counter % HEARTBEAT_EVERY_TICKS == 0 then
        write_heartbeat()
    end
    ExecuteInGameThread(function()
        poll_once()
    end)
    return false
end)
