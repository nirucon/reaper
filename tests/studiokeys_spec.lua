-- Unit tests for scripts/lua/nirux_studiokeys.lua, run by test_autocolor_lua.py
-- with any Lua 5.1+ (lua, luajit, or nvim -l). Prints "ok N" on success.
local here = arg and arg[1] or "."
local M = dofile(here .. "/scripts/lua/nirux_studiokeys.lua")
local AC = dofile(here .. "/scripts/lua/nirux_autocolor.lua")
local n = 0
local function check(cond, msg)
  n = n + 1
  if not cond then error("FAIL: " .. msg, 2) end
end
local function near(a, b) return math.abs(a - b) < 1e-6 end

local rules = AC.load_rules(nil)   -- the built-in defaults

-- Track names from the N dialog.
check(M.track_name("v", rules) == "V: Vocals", "bare prefix gets the group name")
check(M.track_name("V Lead", rules) == "V: Lead", "prefix and name")
check(M.track_name("g: Rhythm", rules) == "G: Rhythm", "lowercase prefix with colon")
check(M.track_name("fx-Delay", rules) == "FX: Delay", "longest prefix first")
check(M.track_name("f Verb", rules) == "F: Verb", "short prefix of the same group")
check(M.track_name("Pad", rules) == "Pad", "no prefix: plain name")
check(M.track_name("Drone", rules) == "Drone", "D followed by a letter is no prefix")
check(M.track_name("   ", rules) == nil, "empty is cancel")
check(M.track_name("k   ", rules) == "K: Keys", "trailing spaces")
check(AC.match(M.track_name("b", rules), rules).prefix == "B", "Auto Color colours the new name")
check(AC.match(M.track_name("D Kick", rules), rules).group == "Drums", "drums")

-- The legend shows one prefix per group.
local legend = M.legend(rules)
check(legend:find("V vocals", 1, true) ~= nil, "legend vocals: " .. legend)
check(legend:find("F fx and returns", 1, true) ~= nil, "legend uses the short FX prefix: " .. legend)
check(select(2, legend:gsub(",", "")) == 7, "8 groups in the legend: " .. legend)

-- Count-in bit (projmetroen 16, verified in REAPER 7.82).
check(M.toggle_bit(6, 16) == 22, "count-in on")
check(M.toggle_bit(22, 16) == 6, "count-in off")
check(M.toggle_bit(7, 16) == 23, "other bits stay")
check(M.has_bit(23, 16) and not M.has_bit(7, 16), "has_bit")

-- Input monitoring: any off -> all on; all on (or auto) -> all off.
check(M.monitor_target({0, 1}) == 1, "one off: all on")
check(M.monitor_target({1, 2}) == 0, "all on: off")
check(M.monitor_target({}) == 0, "none selected")

-- Pedal curve.
check(M.pedal_db(0, -60, 0) == M.SILENT_DB, "heel down is silent")
check(near(M.pedal_db(127, -60, 0), 0), "toe down is unity")
check(M.pedal_db(200, -60, 0) <= 0, "never above unity")
check(near(M.pedal_db(1, -60, 0), -60 + 60 / 127), "just above heel")
check(M.db_to_gain(M.SILENT_DB) == 0, "silent gain")
check(near(M.db_to_gain(0), 1) and near(M.gain_to_db(1), 0), "unity")
check(near(M.gain_to_db(M.db_to_gain(-12)), -12), "round trip")

-- Glide: never more than one step, silence only from the floor.
check(M.glide(-20, 0, 1.5, -60) == -18.5, "up one step")
check(M.glide(-20, -21, 1.5, -60) == -21, "small move arrives")
check(M.glide(-59, M.SILENT_DB, 1.5, -60) == -60, "down to the floor first")
check(M.glide(-60, M.SILENT_DB, 1.5, -60) == M.SILENT_DB, "then silent")
check(M.glide(M.SILENT_DB, 0, 1.5, -60) == -58.5, "from silence: the floor plus one step")
local cur, steps = -60, 0
while cur < 0 and steps < 1000 do cur = M.glide(cur, 0, 1, -60); steps = steps + 1 end
check(steps == 60, "60 dB at 1 dB per step: " .. steps)

print("ok " .. n)
