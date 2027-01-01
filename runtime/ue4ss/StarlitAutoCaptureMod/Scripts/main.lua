-- StarlitAutoCaptureMod: Pure-memory, ZERO-shell (no os.execute / no io.popen!) UE4SS mod
-- Provides deterministic TimeDilation (1x / 2x / 3x Slomo) for Route B fast 720p testing
-- and writes clean telemetry so Desktop Studio can verify UE4SS health without popping any cmd window.
--
-- Hotkeys:
--   F6 = 1.0x Normal Speed (for final HD/4K render)
--   F7 = 2.0x Fast Preview Speed
--   F8 = 3.0x Turbo Preview Speed
--   F9 = Dump current map / camera / time-dilation status to runs/route_b_status.txt

local READY_PATH  = "E:\\agent\\UE4-Anime-Port\\runs\\route_b_ready.txt"
local CMD_PATH    = "E:\\agent\\UE4-Anime-Port\\runs\\route_b_cmd.txt"
local STATUS_PATH = "E:\\agent\\UE4-Anime-Port\\runs\\route_b_status.txt"

local CURRENT_SPEED = 1.0
local LAST_CMD_CONTENT = ""

local function write_text(path, text)
    local f = io.open(path, "wb")
    if f then
        f:write(text)
        f:close()
    end
end

local function read_text(path)
    local f = io.open(path, "rb")
    if not f then return nil end
    local data = f:read("*a")
    f:close()
    return data
end

local function set_world_speed(speed)
    if speed < 0.25 then speed = 0.25 end
    if speed > 4.0 then speed = 4.0 end
    CURRENT_SPEED = speed
    local ws = FindFirstOf("WorldSettings")
    if ws and ws:IsValid() then
        pcall(function()
            ws.TimeDilation = speed
        end)
    end
    write_text(STATUS_PATH, string.format("speed=%.2f\ntimestamp=%d\n", CURRENT_SPEED, os.time()))
end

local function dump_status()
    local lines = {
        string.format("speed=%.2f", CURRENT_SPEED),
        string.format("timestamp=%d", os.time()),
    }
    local ws = FindFirstOf("WorldSettings")
    if ws and ws:IsValid() then
        local ok, td = pcall(function() return ws.TimeDilation end)
        table.insert(lines, "world_settings=" .. tostring(ws:GetFullName()))
        table.insert(lines, "actual_time_dilation=" .. tostring(ok and td or "err"))
    else
        table.insert(lines, "world_settings=none")
    end
    local pc = FindFirstOf("PlayerController")
    if pc and pc:IsValid() and pc.PlayerCameraManager and pc.PlayerCameraManager:IsValid() then
        local pcm = pc.PlayerCameraManager
        local loc = pcm:GetCameraLocation()
        local rot = pcm:GetCameraRotation()
        local fov = pcm:GetFOVAngle()
        table.insert(lines, string.format("cam_loc=%.1f,%.1f,%.1f", loc.X, loc.Y, loc.Z))
        table.insert(lines, string.format("cam_rot=%.1f,%.1f,%.1f", rot.Pitch, rot.Yaw, rot.Roll))
        table.insert(lines, string.format("cam_fov=%.1f", fov))
    end
    write_text(STATUS_PATH, table.concat(lines, "\n") .. "\n")
end

-- Mark UE4SS cleanly booted (pure Lua file write, zero cmd.exe!)
write_text(READY_PATH, string.format("ready=1\ntimestamp=%d\n", os.time()))

-- Hotkeys
RegisterKeyBind(Key.F6, function() ExecuteInGameThread(function() set_world_speed(1.0) end) end)
RegisterKeyBind(Key.F7, function() ExecuteInGameThread(function() set_world_speed(2.0) end) end)
RegisterKeyBind(Key.F8, function() ExecuteInGameThread(function() set_world_speed(3.0) end) end)
RegisterKeyBind(Key.F9, function() ExecuteInGameThread(dump_status) end)

-- Poll single small command file (pure io.open, ZERO shell spawning!)
LoopAsync(500, function()
    local raw = read_text(CMD_PATH)
    if raw and raw ~= "" and raw ~= LAST_CMD_CONTENT then
        LAST_CMD_CONTENT = raw
        local spd = raw:match("speed=([%d%.]+)")
        if spd then
            local num = tonumber(spd)
            if num then
                ExecuteInGameThread(function() set_world_speed(num) end)
            end
        end
        if raw:find("dump=1") then
            ExecuteInGameThread(dump_status)
        end
    end
    -- Re-apply desired speed if level transition reset WorldSettings.TimeDilation
    if CURRENT_SPEED ~= 1.0 then
        ExecuteInGameThread(function()
            local ws = FindFirstOf("WorldSettings")
            if ws and ws:IsValid() then
                local ok, td = pcall(function() return ws.TimeDilation end)
                if ok and td and math.abs(td - CURRENT_SPEED) > 0.05 then
                    ws.TimeDilation = CURRENT_SPEED
                end
            end
        end)
    end
    return false
end)
