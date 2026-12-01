-- Nudegate (client): jiggle strength / squeeze settings, applied to the client's body resources.
local Physics = Ext.Require("Physics.lua")
Physics.listen()
Ext.Events.SessionLoaded:Subscribe(function()
    pcall(Physics.apply)
end)
