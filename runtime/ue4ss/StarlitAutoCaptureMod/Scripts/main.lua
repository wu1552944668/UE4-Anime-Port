-- StarlitAutoCaptureMod: Pure-memory, ZERO-shell, crash-safe UE4SS controller
-- Handles:
--   1. In-engine resolution / fullscreen mode via UGameUserSettings (never touches GraphicSetting.sav)
--   2. Live TimeDilation (1x/2x/3x via F6/F7/F8 or route_b_cmd.txt)
--   3. Live S4U Song / Stage / 5-Idol Unit preset injection into SaveDataManager.TemporarySystemData.S4USaveData
--      (applied cleanly in memory before entering S4U — zero encrypted save file risk!)

local READY_PATH  = "E:\\agent\\UE4-Anime-Port\\runs\\route_b_ready.txt"
local CMD_PATH    = "E:\\agent\\UE4-Anime-Port\\runs\\route_b_cmd.txt"
local STATUS_PATH = "E:\\agent\\UE4-Anime-Port\\runs\\route_b_status.txt"
local STATE_PATH  = "E:\\agent\\UE4-Anime-Port\\runs\\ue4_stage_state.txt"
local LAST_STAGE_STATE = ""

local CURRENT_SPEED = 1.0
local LAST_CMD_CONTENT = ""
local TARGET_RES_W = 0
local TARGET_RES_H = 0
local TARGET_FS_MODE = -1
local APPLIED_RES_COUNT = 0

local TARGET_S4U_SONG = ""
local TARGET_S4U_STAGE = ""
local TARGET_S4U_IDOLS = {}
local APPLIED_S4U_PRESET = false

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
            if TARGET_FS_MODE >= 0 then gus:SetFullscreenMode(TARGET_FS_MODE) end
            if TARGET_RES_W > 0 and TARGET_RES_H > 0 then
                gus:SetScreenResolution({ X = TARGET_RES_W, Y = TARGET_RES_H })
            end
            gus:ApplyResolutionSettings(false)
        end
    end)
end

local function make_fname(str)
    -- FName_Constructor in StarlitSeason resolves to FName(WIDECHAR*, int32 Number),
    -- so passing 0 (FNAME_Find) sets Number=0 -> exact 'Sng002' / 'Stg101' / 'chr0102' with no '_0' suffix!
    local ok, fn = pcall(function() return FName(str, 0) end)
    if ok and fn then return fn end
    return FName(str)
end

local function patch_s4u_struct(s4u)
    if not s4u then return false, "nil" end
    local patched = false
    local dbg = {}
    pcall(function()
        local uarr = s4u.UnitDataArray
        if not uarr or uarr:GetArrayNum() < 1 then return end
        s4u.UnitType = 0

        if TARGET_S4U_STAGE ~= "" then
            local smap = s4u.StageIDMap
            if smap then
                smap:ForEach(function(k, v)
                    if k:get() == 0 then
                        local fn = make_fname(TARGET_S4U_STAGE)
                        table.insert(dbg, "stage_fn=" .. tostring(fn:ToString()))
                        v:set(fn)
                        table.insert(dbg, "stage_after=" .. tostring(v:get():ToString()))
                        patched = true
                    end
                end)
            end
        end

        uarr:ForEach(function(idx, elem)
            if idx == 1 then
                local u = elem:get()
                if TARGET_S4U_SONG ~= "" then
                    local marr = u.MusicIDArray
                    if marr then
                        marr:ForEach(function(mi, me)
                            if mi == 1 then
                                local fn = make_fname(TARGET_S4U_SONG)
                                table.insert(dbg, "song_fn=" .. tostring(fn:ToString()))
                                me:set(fn)
                                table.insert(dbg, "song_after=" .. tostring(me:get():ToString()))
                                patched = true
                            end
                        end)
                    end
                end
                if #TARGET_S4U_IDOLS > 0 then
                    -- Verified EUnitPosition mapping: key 0 = 1st (Center / C位), 1 = 2nd, 2 = 3rd, 3 = 4th, 4 = 5th
                    local cmap = u.charaIDMap
                    if cmap then
                        cmap:ForEach(function(ck, cv)
                            local pos = tonumber(ck:get())
                            if pos ~= nil and pos >= 0 and pos < #TARGET_S4U_IDOLS then
                                local cid = TARGET_S4U_IDOLS[pos + 1]
                                if cid and cid ~= "" then
                                    local fn = make_fname(cid)
                                    cv:set(fn)
                                    if pos == 0 then
                                        table.insert(dbg, "c_after=" .. tostring(cv:get():ToString()))
                                    end
                                    patched = true
                                end
                            end
                        end)
                    end
                end
            end
        end)
    end)
    return patched, table.concat(dbg, "; ")
end

local function try_apply_s4u_preset()
    if APPLIED_S4U_PRESET then return end
    if TARGET_S4U_SONG == "" and TARGET_S4U_STAGE == "" and #TARGET_S4U_IDOLS == 0 then return end
    -- Wait until TOP MENU (BP_TitleStateMain_C) so System.sav has 100% finished loading from disk!
    local main_st = FindFirstOf("BP_TitleStateMain_C")
    if not main_st or not main_st:IsValid() then return end
    local mgr = FindFirstOf("S4UMenuManager")
    if mgr and mgr:IsValid() then return end

    local gi = FindFirstOf("SysGameInstance")
    if not gi or not gi:IsValid() or not gi.SaveDataManager or not gi.SaveDataManager:IsValid() then return end
    local sdm = gi.SaveDataManager
    local ok1, dbg1 = false, ""
    local ok2, dbg2 = false, ""
    pcall(function() ok1, dbg1 = patch_s4u_struct(sdm.TemporarySystemData.S4USaveData) end)
    pcall(function() ok2, dbg2 = patch_s4u_struct(sdm.SystemSaveDataObject.SystemSaveData.S4USaveData) end)
    if ok1 or ok2 then
        APPLIED_S4U_PRESET = true
        write_text(
            STATUS_PATH,
            string.format(
                "applied_s4u_preset=1\nsong=%s\nstage=%s\nidols=%s\ndbg1=%s\ndbg2=%s\n",
                TARGET_S4U_SONG,
                TARGET_S4U_STAGE,
                table.concat(TARGET_S4U_IDOLS, ","),
                tostring(dbg1),
                tostring(dbg2)
            )
        )
    end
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
    local spd = raw:match("speed=([%d%.]+)")
    if spd and tonumber(spd) then
        CURRENT_SPEED = math.max(0.25, math.min(4.0, tonumber(spd)))
    end
    local sng = raw:match("s4u_song=([A-Za-z0-9_]+)")
    if sng then
        TARGET_S4U_SONG = sng
        APPLIED_S4U_PRESET = false
    end
    local stg = raw:match("s4u_stage=([A-Za-z0-9_]+)")
    if stg then
        TARGET_S4U_STAGE = stg
        APPLIED_S4U_PRESET = false
    end
    local idols_str = raw:match("s4u_idols=([A-Za-z0-9_,]+)")
    if idols_str then
        TARGET_S4U_IDOLS = {}
        for cid in idols_str:gmatch("[^,]+") do
            table.insert(TARGET_S4U_IDOLS, cid)
        end
        APPLIED_S4U_PRESET = false
    end
end

local function publish_stage_state()
    local st = "boot"
    local live_cam = FindFirstOf("LiveCameraActor")
    if live_cam and live_cam:IsValid() then
        st = "live_stage"
    else
        local s4u = FindFirstOf("S4UMenuManager")
        if s4u and s4u:IsValid() then
            st = "s4u_menu"
        else
            local sm = FindFirstOf("BPS_TitleStateManager_C")
            if sm and sm:IsValid() then
                pcall(function()
                    if sm.CurState and sm.CurState:IsValid() then
                        local cname = tostring(sm.CurState:GetClass():GetFName():ToString())
                        if cname == "BP_TitleStateMain_C" then
                            st = "top_menu"
                        elseif cname == "BP_TitleStateTop_C" then
                            st = "title_top"
                        end
                    end
                end)
            end
        end
    end
    if st ~= LAST_STAGE_STATE then
        LAST_STAGE_STATE = st
        write_text(STATE_PATH, st .. "\n")
    end
end

local function step_tick()
    if (TARGET_RES_W > 0 or TARGET_FS_MODE >= 0) and APPLIED_RES_COUNT < 16 then
        apply_resolution()
        APPLIED_RES_COUNT = APPLIED_RES_COUNT + 1
    end

    publish_stage_state()
    try_apply_s4u_preset()

    local ws = FindFirstOf("WorldSettings")
    if ws and ws:IsValid() then
        local ok, td = pcall(function() return ws.TimeDilation end)
        if ok and td and math.abs(td - CURRENT_SPEED) > 0.05 then
            pcall(function() ws.TimeDilation = CURRENT_SPEED end)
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
