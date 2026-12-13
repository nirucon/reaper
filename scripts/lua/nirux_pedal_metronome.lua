-- NIRUX - Pedal metronome volume: an expression pedal (MIDI CC, absolute) sets the metronome volume, smoothed.
-- Installed by reaper-suite (studio keys); the work is done in nirux_studiokeys.lua.
local path = reaper.GetResourcePath() .. "/Scripts/NIRUX/nirux_studiokeys.lua"
local ok, M = pcall(dofile, path)
if not ok or type(M) ~= "table" then
  reaper.ShowMessageBox("Could not load " .. path .. "\n" .. tostring(M), "NIRUX studio keys", 0)
  return
end
M.pedal("metronome")
