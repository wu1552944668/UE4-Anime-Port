-- StarlitAutoCaptureMod: Pure-memory, ZERO-shell, crash-safe UE4SS controller for Route B
-- 1. Safe in-engine resolution switch (1280x720 Windowed / 1920x1080 Windowed / Fullscreen HD)
--    via UGameUserSettings (never touches GraphicSetting.sav and never tears down LEVEL_Root!)
-- 2. Deterministic TimeDilation (1x / 2x / 3x Slomo via F6 / F7 / F8 or Studio command file)

local READY_PATH  = "E:\\agent\\UE4-Anime-Port\\runs\\route_b_ready.txt"
local CMD_PATH    = "E:\\agent\\UE4-Anime-Port\\runs\\route_b_cmd.txt"
local STATUS_PATH = "E:\\agent\\UE4-Anime-Port\\runs\\route_b_status.txt"

local CURRENT_SPEED = 1.0
local LAST_CMD_CONTENT = ""
local TARGET_RES_W = 0
local TARGET_RES_H = 0
local TARGET_FS_MODE = -1
local APPLIED_RES_COUNT = 0

local function write_text(path, text)
    local f = io.open(path, "wb")
    if f then f:write(text); f:close() end
end

local function read_text(path)
    local f = io.open(path, "rb")
    if not f then return nil end
    local data = f:read("*a")
    f:close()
    return data
end

local function apply_resolution()
    pcall(function()
        local engine = FindFirstOf("GameEngine")
        local gus = engine and engine:IsValid() and engine.GameUserSettings or FindFirstOf("GameUserSettings")
        if gus and gus:IsValid() then
            if TARGET_FS_MODE >= 0 then
                gus:SetFullscreenMode(TARGET_FS_MODE)
            end
            if TARGET_RES_W > 0 and TARGET_RES_H > 0 then
                gus:SetScreenResolution({ X = TARGET_RES_W, Y = TARGET_RES_H })
            end
            gus:ApplyResolutionSettings(false)
        end
    end)
end

local function parse_cmd(raw)
    if not raw or raw == "" then return end
    local rw, rh = raw:match("res=(%d+)x(%d+)")
    if rw and rh then
        TARGET_RES_W = tonumber(rw) or 0
        TARGET_RES_H = tonumber(rh) or 0
        APPLIED_RES_COUNT = 0
    elseif raw:find("res720=1") then
        TARGET_RES_W, TARGET_RES_H, TARGET_FS_MODE = 1280, 720, 2
        APPLIED_RES_COUNT = 0
    end
    local fsm = raw:match("fsmode=(%d+)")
    if fsm then
        TARGET_FS_MODE = tonumber(fsm) or -1
        APPLIED_RES_COUNT = 0
    end
    local spd = raw:match("speed=([%d%.]+)")
    if spd and tonumber(spd) then
        CURRENT_SPEED = math.max(0.25, math.min(4.0, tonumber(spd)))
        write_text(STATUS_PATH, string.format("speed=%.2f\ntimestamp=%d\n", CURRENT_SPEED, os.time()))
    end
end

local function step_tick()
    if (TARGET_RES_W > 0 or TARGET_FS_MODE >= 0) and APPLIED_RES_COUNT < 16 then
        apply_resolution()
        APPLIED_RES_COUNT = APPLIED_RES_COUNT + 1
    end

    local ws = FindFirstOf("WorldSettings")
    if ws and ws:IsValid() then
        local ok, td = pcall(function() return ws.TimeDilation end)
        if ok and td and math.abs(td - CURRENT_SPEED) > 0.05 then
            pcall(function() ws.TimeDilation = CURRENT_SPEED end)
        end
    end
end

parse_cmd(read_text(CMD_PATH))
write_text(READY_PATH, string.format("ready=1\ntimestamp=%d\n", os.time()))

RegisterKeyBind(Key.F6, function() CURRENT_SPEED = 1.0 end)
RegisterKeyBind(Key.F7, function() CURRENT_SPEED = 2.0 end)
RegisterKeyBind(Key.F8, function() CURRENT_SPEED = 3.0 end)

LoopAsync(500, function()
    local raw = read_text(CMD_PATH)
    if raw and raw ~= "" and raw ~= LAST_CMD_CONTENT then
        LAST_CMD_CONTENT = raw
        parse_cmd(raw)
    end
    ExecuteInGameThread(step_tick)
    return false
end)
