-- Unit tests for scripts/lua/nirux_nanok2.lua, run by test_autocolor_lua.py
-- with any Lua 5.1+ (lua, luajit, or nvim -l). Prints "ok N" on success.
-- A fake `reaper` table drives the buttons and the deferred loop by hand.
local here = arg and arg[1] or "."
local M = dofile(here .. "/scripts/lua/nirux_nanok2.lua")
local n = 0
local function check(cond, msg)
  n = n + 1
  if not cond then error("FAIL: " .. msg, 2) end
end

-- Volume: measured in REAPER 7.82, "Set volume for track 01 (MIDI CC/OSC
-- only)" with CC value v gives D_VOL = vol[v]; DB2SLIDER of that is
-- v * 1000 / 127. The fake DB2SLIDER interpolates between the measured
-- points, so vol_cc must give v back for each of them.
local measured = {
  { 1, 9.71760078329e-07 }, { 16, 0.0039882865039 }, { 32, 0.0323520053394 },
  { 48, 0.11327107029 }, { 64, 0.28734169444 }, { 80, 0.621902889366 },
  { 91, 1.0016888895 }, { 100, 1.44616287906 }, { 110, 2.13384637332 },
  { 120, 3.09576118468 }, { 127, 3.98107170553 },
}
local function db(v) return 20 * math.log(v) / math.log(10) end
local function fake_db2slider(d)
  if d <= db(measured[1][2]) then return measured[1][1] * 1000 / 127 * (d > -1000 and 1 or 0) end
  for i = 1, #measured - 1 do
    local a, b = measured[i], measured[i + 1]
    local da, dbb = db(a[2]), db(b[2])
    if d >= da and d <= dbb then
      local f = (d - da) / (dbb - da)
      return (a[1] + f * (b[1] - a[1])) * 1000 / 127
    end
  end
  return 1000 * (1 + (d - db(3.98107170553)) / 100)
end
for _, p in ipairs(measured) do
  check(M.vol_cc(p[2], fake_db2slider) == p[1], "volume round trip at CC " .. p[1])
end
check(M.vol_cc(1e-50, fake_db2slider) == 0, "-inf dB is fader down")
check(M.vol_cc(0, fake_db2slider) == 0, "zero volume")
check(M.vol_cc(-1, fake_db2slider) == 0, "nonsense volume")
check(M.vol_cc(1.0, function() return 716.53 end) == 91, "0 dB lands on 91 (REAPER: 716.5 of 1000)")
check(M.vol_cc(10, function() return 1100 end) == 127, "clamped to 127")

-- Pan: measured, v -> D_PAN = 2v/127 - 1 (+1/127000), v 59..68 snap to 0.
check(M.pan_cc(-0.999992125984) == 0, "hard left")
check(M.pan_cc(-0.0866062992126) == 58, "just left of the snap")
check(M.pan_cc(0) == 64, "centre is 64")
check(M.pan_cc(0.0866220472441) == 69, "just right of the snap")
check(M.pan_cc(1) == 127, "hard right")
check(M.pan_cc(0.496070866142) == 95, "a measured point")
check(M.pan_cc(2) == 127 and M.pan_cc(-2) == 0, "clamped")

-- Transport bits: 1 playing, 2 paused, 4 recording.
local function tp(ps) local a, b = M.transport(ps); return (a and "P" or "-") .. (b and "R" or "-") end
check(tp(0) == "--", "stopped")
check(tp(1) == "P-", "playing")
check(tp(2) == "--", "paused counts as not playing")
check(tp(5) == "PR", "recording")
check(tp(6) == "-R", "recording, paused")

-- The file format.
local text = M.state_text({ play = true, rec = false, repeat_on = true, tracks = {
  { vol = 91, pan = 64, solo = false, mute = true, arm = false },
  { vol = 0, pan = 0, solo = true, mute = false, arm = true },
} })
check(text == "v1\ntransport 1 0 1\ntrack 1 91 64 0 1 0\ntrack 2 0 0 1 0 1\n", "state text: " .. text)
check(M.state_text({ tracks = {} }) == "v1\ntransport 0 0 0\n", "no tracks")
local many = {}
for i = 1, 12 do many[i] = { vol = 1, pan = 2 } end
local _, lines = M.state_text({ tracks = many }):gsub("\n", "")
check(lines == 10, "at most 8 track lines")
check(M.state_path("/run/user/1000") == "/run/user/1000/nirunanok2/reaper-state", "state path")
check(M.state_path(nil) == nil and M.state_path("") == nil, "no runtime dir, no file")

-- write_atomic never creates the directory.
local base = os.tmpname()
os.remove(base)
check(M.write_atomic(base .. "/nirunanok2/reaper-state", "x") == false, "missing directory: no write")
local probe = io.open(base .. "/nirunanok2/reaper-state.tmp", "r")
check(probe == nil, "nothing created")

-- The buttons, against a fake REAPER.
local calls = {}
local ctx = { mode = 1, val = -1 }
local tracks_n = 3
reaper = {
  get_action_context = function() return true, "x.lua", 0, 0, ctx.mode, 127, ctx.val, "midi:bf:20" end,
  Main_OnCommand = function(cmd, flag) calls[#calls + 1] = "cmd " .. cmd end,
  GetTrack = function(_, i) if i < tracks_n then return i + 1 end end,
  CSurf_OnSoloChange = function(tr, v) calls[#calls + 1] = "solo " .. tr .. " " .. v end,
  CSurf_OnMuteChange = function(tr, v) calls[#calls + 1] = "mute " .. tr .. " " .. v end,
  CSurf_OnRecArmChange = function(tr, v) calls[#calls + 1] = "arm " .. tr .. " " .. v end,
}
local function press(cc) calls = {}; local r = M.press(cc); return r, table.concat(calls, ",") end
local ok, c = press(41)
check(ok and c == "cmd 1007", "PLAY: " .. c)
ok, c = press(43)
check(c == "cmd 40084", "REW: " .. c)
ok, c = press(46)
check(c == "cmd 1068", "CYCLE: " .. c)
ok, c = press(32)
check(c == "solo 1 -1", "S1 toggles solo of track 1: " .. c)
ok, c = press(49)
check(c == "mute 2 -1", "M2: " .. c)
ok, c = press(66)
check(c == "arm 3 -1", "R3: " .. c)
ok, c = press(71)
check(not ok and c == "", "R8 without track 8 does nothing")
ok, c = press(99)
check(not ok and c == "", "unknown CC does nothing")
ctx.mode, ctx.val = 0, 0
ok, c = press(41)
check(not ok and c == "", "an absolute release (value 0) does nothing")
ctx.mode, ctx.val = 0, 127
ok, c = press(41)
check(ok and c == "cmd 1007", "an absolute press works")

-- Every button CC of the contract has exactly one job.
local buttons = {}
for cc = 32, 39 do buttons[#buttons + 1] = cc end
for cc = 48, 55 do buttons[#buttons + 1] = cc end
for cc = 64, 71 do buttons[#buttons + 1] = cc end
for _, cc in ipairs({ 41, 42, 43, 44, 45, 46, 58, 59, 60, 61, 62 }) do buttons[#buttons + 1] = cc end
for _, cc in ipairs(buttons) do
  local count = (M.BUTTONS[cc] and 1 or 0) + (M.TRACK_BUTTONS[cc] and 1 or 0)
  check(count == 1, "button CC " .. cc)
end

-- The loop: writes on change only, nothing without the directory, retries
-- after RETRY_SECONDS once the service made it.
local runtime = os.tmpname()
os.remove(runtime)
local deferred, at_exit, ext = nil, nil, {}
local play, rep, clock = 0, 0, 0
local trs = { { vol = 1.0, pan = 0, solo = 0, mute = 0, arm = 0 } }
local writes = 0
local real_write = M.write_atomic
M.write_atomic = function(path, t)
  local r = real_write(path, t)
  if r then writes = writes + 1 end
  return r
end
reaper = {
  GetExtState = function(s, k) return ext[s .. k] or "" end,
  SetExtState = function(s, k, v) ext[s .. k] = v end,
  DeleteExtState = function(s, k) ext[s .. k] = nil end,
  GetPlayState = function() return play end,
  GetSetRepeat = function() return rep end,
  CountTracks = function() return #trs end,
  GetTrack = function(_, i) return trs[i + 1] end,
  GetMediaTrackInfo_Value = function(tr, key)
    return ({ D_VOL = tr.vol, D_PAN = tr.pan, I_SOLO = tr.solo, B_MUTE = tr.mute, I_RECARM = tr.arm })[key]
  end,
  DB2SLIDER = function(d) return d == 0 and 716.535 or fake_db2slider(d) end,
  time_precise = function() return clock end,
  defer = function(f) deferred = f end,
  atexit = function(f) at_exit = f end,
}
local real_getenv = os.getenv
os.getenv = function(k) if k == "XDG_RUNTIME_DIR" then return runtime end return real_getenv(k) end
M.startup()
os.getenv = real_getenv
check(ext["NIRUX_NanoK2running"] == "1", "running flag")
local function tick() clock = clock + 0.03; local f = deferred; deferred = nil; f() end
tick(); tick()
check(writes == 0, "no service directory: nothing written")
local d = io.open(runtime, "r")
check(d == nil, "the runtime dir itself was not created")
os.execute("mkdir -p '" .. runtime .. "/nirunanok2'")
tick()
check(writes == 0, "waits before trying again")
clock = clock + M.RETRY_SECONDS
tick()
check(writes == 1, "written once the directory is there")
local function read()
  local f = io.open(runtime .. "/nirunanok2/reaper-state", "r")
  local t = f:read("*a")
  f:close()
  return t
end
check(read() == "v1\ntransport 0 0 0\ntrack 1 91 64 0 0 0\n", "file: " .. read())
tick(); tick(); tick()
check(writes == 1, "no change, no write")
play, rep = 1, 1
trs[1].mute = 1
tick()
check(writes == 2, "a change is written at once")
check(read() == "v1\ntransport 1 0 1\ntrack 1 91 64 0 1 0\n", "file after change: " .. read())
local tmpleft = io.open(runtime .. "/nirunanok2/reaper-state.tmp", "r")
check(tmpleft == nil, "no .tmp left behind")
M.startup()
check(deferred ~= nil, "a second start does not start a second loop (the first keeps running)")
at_exit()
check(ext["NIRUX_NanoK2running"] == nil, "flag cleared at exit")
os.remove(runtime .. "/nirunanok2/reaper-state")
os.remove(runtime .. "/nirunanok2")
os.remove(runtime)

print("ok " .. n)
