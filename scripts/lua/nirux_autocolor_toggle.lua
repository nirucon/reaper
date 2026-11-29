-- NIRUX - Auto Color (toggle): turn the automatic track colouring on or off.
-- The choice is remembered across REAPER restarts. Installed by reaper-suite.
local path = reaper.GetResourcePath() .. "/Scripts/NIRUX/nirux_autocolor.lua"
local ok, M = pcall(dofile, path)
if not ok or type(M) ~= "table" then
  reaper.ShowMessageBox("Could not load " .. path .. "\n" .. tostring(M), "NIRUX Auto Color", 0)
  return
end
M.toggle()
