-- NIRUX - Send to MASTERLAB: render the project's premasters (one per region,
-- or the whole project) and open them as an album in NIRUMASTERLAB.
-- Installed by reaper-suite; the work is done in nirux_send_to_masterlab.lua.
local path = reaper.GetResourcePath() .. "/Scripts/NIRUX/nirux_send_to_masterlab.lua"
local ok, M = pcall(dofile, path)
if not ok or type(M) ~= "table" then
  reaper.ShowMessageBox("Could not load " .. path .. "\n" .. tostring(M), "NIRUX: Send to MASTERLAB", 0)
  return
end
M.main()
