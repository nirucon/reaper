-- Unit tests for scripts/lua/nirux_status.lua, run by test_autocolor_lua.py
-- with any Lua 5.1+ (lua, luajit, or nvim -l). Prints "ok N" on success.
-- A fake `reaper` table drives the deferred loop by hand.
local here = arg and arg[1] or "."
local M = dofile(here .. "/scripts/lua/nirux_status.lua")
local n = 0
local function check(cond, msg)
  n = n + 1
  if not cond then error("FAIL: " .. msg, 2) end
end

-- Pure helpers.
check(M.has_bit(4, 4) and M.has_bit(5, 4) and M.has_bit(6, 4), "record bit set")
check(not M.has_bit(1, 4) and not M.has_bit(2, 4) and not M.has_bit(0, 4), "record bit clear")
check(M.state_from(5, false) == "recording", "recording")
check(M.state_from(4, true) == "recording", "recording wins over armed")
check(M.state_from(1, true) == "armed", "armed while playing")
check(M.state_from(0, false) == "idle", "idle")
check(M.state_path("/run/user/1000", 1000) == "/run/user/1000/nirux-reaper-1000.state", "runtime path")
check(M.state_path(nil, 1001) == "/tmp/nirux-reaper-1001.state", "no runtime dir")
check(M.state_path("", 7) == "/tmp/nirux-reaper-7.state", "empty runtime dir")
check(M.uid_from_status("Name:\treaper\nUid:\t1000\t1000\t1000\t1000\n") == 1000, "uid")
check(M.uid_from_status("") == nil, "no uid")
check(M.pid_from_stat("4242 (reaper) S 1 2 3") == 4242, "pid")

-- The loop, against a fake REAPER.
local tmp = os.tmpname()
os.remove(tmp)
local deferred, at_exit, ext = nil, nil, {}
local play, tracks, clock = 0, { 0, 0 }, 0
local writes = 0
local real_write = M.write_atomic
M.write_atomic = function(path, text)
  writes = writes + 1
  return real_write(path, text)
end
reaper = {
  GetExtState = function(s, k) return ext[s .. k] or "" end,
  SetExtState = function(s, k, v) ext[s .. k] = v end,
  DeleteExtState = function(s, k) ext[s .. k] = nil end,
  GetPlayState = function() return play end,
  time_precise = function() return clock end,
  CountTracks = function() return #tracks end,
  GetTrack = function(_, i) return i + 1 end,
  GetMediaTrackInfo_Value = function(tr, key) assert(key == "I_RECARM"); return tracks[tr] end,
  defer = function(f) deferred = f end,
  atexit = function(f) at_exit = f end,
}
-- /proc/self is the test's own; point the state file at a temp path.
local real_getenv = os.getenv
os.getenv = function(k) if k == "XDG_RUNTIME_DIR" then return "" end return real_getenv(k) end
local real_state_path = M.state_path
M.state_path = function() return tmp end

local function read()
  local f = io.open(tmp, "r")
  if not f then return nil end
  local t = f:read("*a")
  f:close()
  return t:match("^(%a+) %d+\n$")
end
local function step(dt) clock = clock + (dt or 0.05); deferred() end

M.startup()
local proc = io.open("/proc/self/stat", "r")
if proc then
  proc:close()
  check(deferred ~= nil, "the loop is deferred")
  step()
  check(read() == "idle", "idle at start")
  local w = writes
  for _ = 1, 20 do step() end
  check(writes == w, "no writes while nothing changes")
  tracks[2] = 1
  step(0.4)
  check(read() == "armed", "a track armed")
  play = 5
  step()
  check(read() == "recording", "recording at once")
  play = 0
  tracks[2] = 0
  step(0.4)
  check(read() == "idle", "idle again")
  -- A second start (REAPER runs __startup.lua once, but be safe) does nothing.
  local first = deferred
  M.startup()
  check(deferred == first, "started once")
  tracks[1] = 1
  step(0.4)
  check(read() == "armed", "armed before exit")
  at_exit()
  check(read() == "idle", "idle when REAPER exits")
  check(ext["NIRUX_Statusrunning"] == nil, "running flag cleared")
else
  print("(no /proc: loop part skipped)")
end
os.remove(tmp)
M.state_path = real_state_path
os.getenv = real_getenv
print("ok " .. n)
