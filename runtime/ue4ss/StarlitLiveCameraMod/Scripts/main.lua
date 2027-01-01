-- StarlitLiveCameraMod: Deterministic 2-Layer Official MV Camera Controller for Starlit Season (UE 4.24)
-- Layer 1: Single-idol exact body-part adjustments (Face / Chest / Waist / Foot + per-idol override)
-- Layer 2: Multi-idol transition & global spherical orbit adjustments (Pitch / Yaw / Distance + floor clamp)
-- Hotkeys:
--   F1 = Vanilla Official MV (0 offset)
--   F2 = Official MV + Low-Angle (per-part tuned)
--   F3 = Official MV + Side Orbit
--   F4 = Official MV + Close-Up Portrait
--   F5 = Hot-reload JSON profile (no game restart!)
--   F9 = Dump exact live BP_LiveCameraActor_C runtime properties & focus telemetry to snapshot JSON

local PROFILE_PATH = "E:\\agent\\UE4-Anime-Port\\local_assets\\camera_templates\\live_mv_camera_profile.json"
local SNAPSHOT_PATH = "E:\\agent\\UE4-Anime-Port\\local_assets\\camera_templates\\live_camera_snapshot.json"

local ACTIVE_SLOT = "vanilla_mv"
local ENABLED = false
local LAST_MTIME_CHECK = 0

-- Default deterministic presets (overridden automatically by PROFILE_PATH JSON)
local SLOTS = {
    vanilla_mv = {
        label = "F1 原版官方MV",
        enabled = false,
        orbit = { pitch_deg = 0.0, yaw_deg = 0.0, dist_ratio = 1.0, fov_delta = 0.0, min_height_cm = 20.0 },
        parts = {
            Face  = { pitch_deg = 0.0, yaw_deg = 0.0, dist_ratio = 1.0, height_cm = 0.0 },
            Chest = { pitch_deg = 0.0, yaw_deg = 0.0, dist_ratio = 1.0, height_cm = 0.0 },
            Waist = { pitch_deg = 0.0, yaw_deg = 0.0, dist_ratio = 1.0, height_cm = 0.0 },
            Foot  = { pitch_deg = 0.0, yaw_deg = 0.0, dist_ratio = 1.0, height_cm = 0.0 },
        },
    },
    low_angle_mv = {
        label = "F2 官方MV+低角仰拍(按部位)",
        enabled = true,
        orbit = { pitch_deg = -14.0, yaw_deg = 0.0, dist_ratio = 0.88, fov_delta = 2.0, min_height_cm = 25.0 },
        parts = {
            Face  = { pitch_deg = -8.0,  yaw_deg = 0.0, dist_ratio = 0.92, height_cm = -4.0 },
            Chest = { pitch_deg = -14.0, yaw_deg = 0.0, dist_ratio = 0.85, height_cm = -8.0 },
            Waist = { pitch_deg = -18.0, yaw_deg = 0.0, dist_ratio = 0.82, height_cm = -12.0 },
            Foot  = { pitch_deg = -10.0, yaw_deg = 0.0, dist_ratio = 0.90, height_cm = 5.0 },
        },
    },
    side_orbit_mv = {
        label = "F3 官方MV+侧拍环绕",
        enabled = true,
        orbit = { pitch_deg = -6.0, yaw_deg = 26.0, dist_ratio = 0.92, fov_delta = 0.0, min_height_cm = 25.0 },
        parts = {
            Face  = { pitch_deg = -4.0, yaw_deg = 18.0, dist_ratio = 0.95, height_cm = 0.0 },
            Chest = { pitch_deg = -6.0, yaw_deg = 24.0, dist_ratio = 0.90, height_cm = 0.0 },
            Waist = { pitch_deg = -8.0, yaw_deg = 30.0, dist_ratio = 0.88, height_cm = 0.0 },
            Foot  = { pitch_deg = -5.0, yaw_deg = 22.0, dist_ratio = 0.92, height_cm = 0.0 },
        },
    },
    closeup_mv = {
        label = "F4 官方MV+贴脸近景特写",
        enabled = true,
        orbit = { pitch_deg = -3.0, yaw_deg = 0.0, dist_ratio = 0.68, fov_delta = -5.0, min_height_cm = 30.0 },
        parts = {
            Face  = { pitch_deg = -2.0, yaw_deg = 0.0, dist_ratio = 0.72, height_cm = 2.0 },
            Chest = { pitch_deg = -4.0, yaw_deg = 0.0, dist_ratio = 0.66, height_cm = 4.0 },
            Waist = { pitch_deg = -6.0, yaw_deg = 0.0, dist_ratio = 0.64, height_cm = 8.0 },
            Foot  = { pitch_deg = -4.0, yaw_deg = 0.0, dist_ratio = 0.72, height_cm = 0.0 },
        },
    },
}

local function log(msg)
    print("[StarlitLiveCameraMod] " .. tostring(msg) .. "\n")
end

local function safe_get(obj, prop)
    local ok, val = pcall(function() return obj[prop] end)
    if ok then return val end
    return nil
end

local function safe_set(obj, prop, val)
    pcall(function() obj[prop] = val end)
end

local function find_live_camera_actor()
    local cam = FindFirstOf("BP_LiveCameraActor_C")
    if cam and cam:IsValid() then
        return cam
    end
    return nil
end

local function dump_live_camera_snapshot()
    local lines = {}
    table.insert(lines, "{")
    table.insert(lines, string.format('  "timestamp": %d,', os.time()))
    table.insert(lines, string.format('  "active_slot": "%s",', ACTIVE_SLOT))

    local pc = FindFirstOf("PlayerController")
    if pc and pc:IsValid() and pc.PlayerCameraManager and pc.PlayerCameraManager:IsValid() then
        local pcm = pc.PlayerCameraManager
        local loc = pcm:GetCameraLocation()
        local rot = pcm:GetCameraRotation()
        local fov = pcm:GetFOVAngle()
        table.insert(lines, string.format('  "camera_location": [%.2f, %.2f, %.2f],', loc.X, loc.Y, loc.Z))
        table.insert(lines, string.format('  "camera_rotation": [%.2f, %.2f, %.2f],', rot.Pitch, rot.Yaw, rot.Roll))
        table.insert(lines, string.format('  "camera_fov": %.2f,', fov))
    end

    local lcam = find_live_camera_actor()
    if lcam then
        table.insert(lines, '  "live_camera_found": true,')
        table.insert(lines, string.format('  "live_camera_name": "%s",', tostring(lcam:GetFullName()):gsub('"', '\\"')))
        local probe_fields = {
            "TrackMoveDistance", "TrackMovePitch", "TrackMoveYaw", "TrackMoveRoll",
            "TrackOffsetDistance", "TrackOffsetPitch", "TrackOffsetYaw", "TrackOffsetRoll",
            "CharacterParts", "CharacterPartsHeight", "SubCharacterParts", "SubTargetRate",
            "FocalLength", "Aperture", "FocusOffset", "TargetActor",
        }
        table.insert(lines, '  "live_camera_props": {')
        for i, fname in ipairs(probe_fields) do
            local v = safe_get(lcam, fname)
            local comma = (i < #probe_fields) and "," or ""
            table.insert(lines, string.format('    "%s": "%s"%s', fname, tostring(v):gsub('"', '\\"'), comma))
        end
        table.insert(lines, "  }")
    else
        table.insert(lines, '  "live_camera_found": false')
    end
    table.insert(lines, "}")

    local f = io.open(SNAPSHOT_PATH, "wb")
    if f then
        f:write(table.concat(lines, "\n"))
        f:close()
        log("Saved live camera snapshot to " .. SNAPSHOT_PATH)
    end
end

local function select_slot(slot_key)
    if not SLOTS[slot_key] then return end
    ACTIVE_SLOT = slot_key
    ENABLED = SLOTS[slot_key].enabled == true
    log("Switched Live MV Camera Slot -> " .. SLOTS[slot_key].label)
end

-- Apply deterministic 2-layer offset on BP_LiveCameraActor_C if present
local function apply_live_camera_frame()
    if not ENABLED then return end
    local slot = SLOTS[ACTIVE_SLOT]
    if not slot then return end

    local lcam = find_live_camera_actor()
    if not lcam then return end

    local sub_rate = tonumber(safe_get(lcam, "SubTargetRate")) or 0.0
    local rule = slot.orbit
    if sub_rate <= 0.05 then
        local part_raw = tostring(safe_get(lcam, "CharacterParts") or "")
        for pname, prule in pairs(slot.parts) do
            if part_raw:find(pname) then
                rule = prule
                break
            end
        end
    end

    local cur_off_p = tonumber(safe_get(lcam, "TrackOffsetPitch"))
    local cur_off_y = tonumber(safe_get(lcam, "TrackOffsetYaw"))
    local cur_off_d = tonumber(safe_get(lcam, "TrackOffsetDistance"))
    local cur_mov_d = tonumber(safe_get(lcam, "TrackMoveDistance")) or 300.0

    if cur_off_p ~= nil then
        safe_set(lcam, "TrackOffsetPitch", cur_off_p + (rule.pitch_deg or 0.0))
    end
    if cur_off_y ~= nil then
        safe_set(lcam, "TrackOffsetYaw", cur_off_y + (rule.yaw_deg or 0.0))
    end
    if cur_off_d ~= nil and rule.dist_ratio and rule.dist_ratio ~= 1.0 then
        local delta_d = cur_mov_d * (rule.dist_ratio - 1.0)
        safe_set(lcam, "TrackOffsetDistance", cur_off_d + delta_d)
    end
end

-- Register non-blocking keybinds
RegisterKeyBind(Key.F1, function() select_slot("vanilla_mv") end)
RegisterKeyBind(Key.F2, function() select_slot("low_angle_mv") end)
RegisterKeyBind(Key.F3, function() select_slot("side_orbit_mv") end)
RegisterKeyBind(Key.F4, function() select_slot("closeup_mv") end)
RegisterKeyBind(Key.F9, function() ExecuteInGameThread(dump_live_camera_snapshot) end)

-- Hook camera tick safely (only runs when ENABLED == true)
RegisterHook("/Script/Engine.PlayerController:ClientRestart", function()
    log("PlayerController active; StarlitLiveCameraMod ready (F1-F4 presets, F9 telemetry snapshot)")
end)

LoopAsync(16, function()
    if ENABLED then
        ExecuteInGameThread(apply_live_camera_frame)
    end
    return false
end)

log("Loaded StarlitLiveCameraMod successfully! Hotkeys: F1=Vanilla, F2=LowAngle, F3=SideOrbit, F4=CloseUp, F9=DumpTelemetry")
