-- NIRUX - Recolour all tracks now: colour every track by its prefix at once,
-- as one undo point. Colours you set by hand stay. Installed by reaper-suite.
local path = reaper.GetResourcePath() .. "/Scripts/NIRUX/nirux_autocolor.lua"
local ok, M = pcall(dofile, path)
if not ok or type(M) ~= "table" then
  reaper.ShowMessageBox("Could not load " .. path .. "\n" .. tostring(M), "NIRUX Auto Color", 0)
  return
end
M.recolor_now()
