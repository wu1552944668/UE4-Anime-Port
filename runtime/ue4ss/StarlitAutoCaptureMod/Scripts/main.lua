-- StarlitAutoCaptureMod: Pure-memory, ZERO-shell, crash-safe UE4SS controller
local READY_PATH  = "E:\\agent\\UE4-Anime-Port\\runs\\route_b_ready.txt"
local CMD_PATH    = "E:\\agent\\UE4-Anime-Port\\runs\\route_b_cmd.txt"
local STATUS_PATH = "E:\\agent\\UE4-Anime-Port\\runs\\route_b_status.txt"
local REFL_PATH   = "E:\\agent\\UE4-Anime-Port\\runs\\ue4_menu_reflection.txt"

local CURRENT_SPEED = 1.0
local LAST_CMD_CONTENT = ""
local TARGET_RES_W = 0
local TARGET_RES_H = 0
local TARGET_FS_MODE = -1
local APPLIED_RES_COUNT = 0
local AUTO_S4U_ACTIVE = false

local TOP_READY_TICKS = 0
local MAIN_READY_TICKS = 0
local PUSHED_TOP = false
local DECIDED_MAIN = false
local DUMPED_S4U = false

local function write_text(path, text)
    local f = io.open(path, "wb")
    if f then f:write(text); f:close() end
end

local function append_text(path, text)
    local f = io.open(path, "ab")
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
            if TARGET_FS_MODE >= 0 then gus:SetFullscreenMode(TARGET_FS_MODE) end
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
        TARGET_RES_W, TARGET_RES_H = tonumber(rw) or 0, tonumber(rh) or 0
        APPLIED_RES_COUNT = 0
    end
    local fsm = raw:match("fsmode=(%d+)")
    if fsm then
        TARGET_FS_MODE = tonumber(fsm) or -1
        APPLIED_RES_COUNT = 0
    end
    if raw:find("autos4u=1") then AUTO_S4U_ACTIVE = true end
    local spd = raw:match("speed=([%d%.]+)")
    if spd and tonumber(spd) then
        CURRENT_SPEED = math.max(0.25, math.min(4.0, tonumber(spd)))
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

    if not AUTO_S4U_ACTIVE then return end

    local sm = FindFirstOf("BPS_TitleStateManager_C")
    if sm and sm:IsValid() then
        local cur_name = ""
        local moving = true
        pcall(function()
            if sm.CurState and sm.CurState:IsValid() then
                cur_name = tostring(sm.CurState:GetClass():GetFName():ToString())
                moving = sm.CurState:IsMoveAnimation()
            end
        end)

        if cur_name == "BP_TitleStateTop_C" and not moving then
            TOP_READY_TICKS = TOP_READY_TICKS + 1
            -- Wait 4 ticks (2s) AFTER Top animation finishes so PRESS ANY BUTTON is 100% ready!
            if TOP_READY_TICKS == 4 and not PUSHED_TOP then
                PUSHED_TOP = true
                append_text(STATUS_PATH, "calling_InputAnyButton_on_Top=1\n")
                pcall(function() sm.CurState:InputAnyButton() end)
                pcall(function() sm:PushStart() end)
            end
        elseif cur_name == "BP_TitleStateMain_C" and not moving then
            MAIN_READY_TICKS = MAIN_READY_TICKS + 1
            append_text(STATUS_PATH, string.format("in_Main_ready_tick=%d\n", MAIN_READY_TICKS))
        end
    end
end

parse_cmd(read_text(CMD_PATH))
write_text(READY_PATH, "ready=1\n")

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
