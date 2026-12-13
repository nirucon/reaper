-- NIRUX - New track (named): a new track with an Auto Color prefix (V, G, D ...), so it is coloured at once.
-- Installed by reaper-suite (studio keys); the work is done in nirux_studiokeys.lua.
local path = reaper.GetResourcePath() .. "/Scripts/NIRUX/nirux_studiokeys.lua"
local ok, M = pcall(dofile, path)
if not ok or type(M) ~= "table" then
  reaper.ShowMessageBox("Could not load " .. path .. "\n" .. tostring(M), "NIRUX studio keys", 0)
  return
end
M.new_track()
