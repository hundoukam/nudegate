-- Nudegate jiggle strength and squeeze toggle (experimental).
-- Edits the cloth settings of Nudegate's own body resources at runtime. Bodies that are already
-- on screen keep the settings they loaded with; save and reload to see a change everywhere.
-- Every access is guarded: if this Script Extender build does not expose a field, nothing happens.

local Data = Ext.Require("SizeData.lua")

local PRESETS = {
    Off = { spring = 20000, damping = 0.6 },
    Soft = { spring = 900, damping = 0.12 },
    Normal = { spring = 550, damping = 0.08 },
    Strong = { spring = 350, damping = 0.06 },
    Extreme = { spring = 220, damping = 0.04 },
}

local Physics = {}

local function setting(id, default)
    local ok, value = pcall(function() return MCM.Get(id) end)
    if ok and value ~= nil then return value end
    return default
end
Physics.setting = setting

local function eachCloth(resource, fn)
    local ok, params = pcall(function() return resource.Cloth.Params end)
    if not ok or not params then return 0 end
    local n = 0
    for _, entry in pairs(params) do
        if pcall(fn, entry) then n = n + 1 end
    end
    return n
end

function Physics.apply()
    local preset = PRESETS[setting("jiggle_strength", "Normal")] or PRESETS.Normal
    local squeeze = setting("squeeze_enabled", true)
    local resources, cloth = 0, 0
    for rid, collider in pairs(Data.bodies or {}) do
        local ok, resource = pcall(Ext.Resource.Get, rid, "Visual")
        if ok and resource then
            resources = resources + 1
            cloth = cloth + eachCloth(resource, function(p)
                p.AnimDriveSpringForce = preset.spring
                p.Damping = { preset.damping, preset.damping, preset.damping }
            end)
            pcall(function() resource.Cloth.ClothColliderResourceID = squeeze and collider or "" end)
        end
    end
    Ext.Utils.Print(string.format("[Nudegate] physics: %d body resources, %d cloth settings edited", resources, cloth))
end

-- Re-apply when the jiggle/squeeze settings change. Polled (every ~2 s) rather than relying on
-- MCM's mod events, so it works however the setting was changed.
function Physics.listen()
    local last, ticks = nil, 0
    Ext.Events.Tick:Subscribe(function()
        ticks = ticks + 1
        if ticks % 120 ~= 0 then return end
        local key = tostring(setting("jiggle_strength", "Normal")) .. "/" .. tostring(setting("squeeze_enabled", true))
        if key ~= last then
            last = key
            pcall(Physics.apply)
        end
    end)
    return true
end

return Physics
