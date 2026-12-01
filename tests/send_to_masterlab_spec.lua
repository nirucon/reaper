-- Unit tests for scripts/lua/nirux_send_to_masterlab.lua, run by
-- test_autocolor_lua.py with any Lua 5.1+ (lua, luajit, or nvim -l). Prints
-- "ok N" on success. A fake `reaper` stands in for REAPER; HOME is a
-- temporary folder, nothing outside it is written.
local here = arg and arg[1] or "."
local M = dofile(here .. "/scripts/lua/nirux_send_to_masterlab.lua")
local n = 0
local function check(cond, msg)
  n = n + 1
  if not cond then error("FAIL: " .. msg, 2) end
end

-- Names.
check(M.sanitize("  My/Album\\x  ", "U") == "My-Album-x", "slashes and trim")
check(M.sanitize("a\tb\nc", "U") == "a b c", "control characters")
check(M.sanitize("../..", "U") == "-..", "no leading dots: " .. M.sanitize("../..", "U"))
check(M.sanitize("   ", "Untitled") == "Untitled", "empty falls back")
check(M.sanitize("Cash $project", "U") == "Cash -project", "no render wildcards")
check(M.sanitize("Höst ä", "U") == "Höst ä", "UTF-8 kept")
check(M.album_from_project("Night Songs.RPP") == "Night Songs", "extension any case")
check(M.album_from_project("a.rpp.rpp") == "a.rpp", "only the last extension")
check(M.album_from_project("") == "", "unsaved")
check(M.one_line("a\t\tb\r\n c ") == "a b c", "one line")

-- Regions in timeline order, unique file names.
local regions = {
  { pos = 30, rgnend = 40, name = "Outro", index = 1 },
  { pos = 0, rgnend = 10, name = "Intro", index = 3 },
  { pos = 10, rgnend = 20, name = "intro", index = 2 },
  { pos = 20, rgnend = 30, name = "", index = 4 },
  { pos = 10, rgnend = 15, name = "Bit/Part", index = 5 },
}
local plan = M.plan_tracks(regions, "Album")
check(#plan == 5, "five tracks")
check(plan[1].title == "Intro" and plan[1].file == "Intro", "first by position")
check(plan[2].title == "Bit/Part" and plan[2].file == "Bit-Part", "same start: shorter first")
check(plan[3].title == "intro" and plan[3].file == "intro (2)", "duplicate name made unique")
check(plan[4].title == "Track 4" and plan[4].file == "Track 4", "unnamed region")
check(plan[5].title == "Outro" and plan[5].pos == 30 and plan[5].rgnend == 40, "bounds kept")
local whole = M.plan_tracks({}, "Night Songs")
check(#whole == 1 and whole[1].title == "Night Songs" and whole[1].pos == nil, "no regions: whole project")
check(regions[1].name == "Outro", "input not reordered")

-- Master FX names.
for _, name in ipairs({ "VST: ReaLimit (Cockos)", "JS: Master Limiter", "VST3: FabFilter Pro-L 2 (FabFilter)",
  "VST3: Ozone 11 Maximizer (iZotope)", "CLAP: NIRUMASTERLAB (nirux)", "VST: LoudMax (Thomas Mundt)",
  "JS: Soft Clipper", "VST: L2 Stereo (Waves)", "VST: L1 limiter", "VST3: L316 (Waves)",
  "VST: Elevate (Newfangled)", "JS: brickwall", "VST3: Youlean Loudness Meter 2" }) do
  check(M.is_limiter(name), "limiter: " .. name)
end
for _, name in ipairs({ "VST: ReaEQ (Cockos)", "VST: ReaComp (Cockos)", "JS: Lowpass L1x", "VST3: Pro-Q 3",
  "VST: TDR Nova", "" }) do
  check(not M.is_limiter(name), "not a limiter: " .. name)
end

-- Versions.
check(M.version_ok("nirumasterlab 0.14.0\n"), "0.14.0 is enough")
check(M.version_ok("nirumasterlab 0.15.2"), "0.15.2")
check(M.version_ok("1.0"), "1.0")
check(not M.version_ok("nirumasterlab 0.13.9"), "0.13.9 is too old")
check(not M.version_ok(""), "no version")
check(M.compare_versions({ 0, 14, 0 }, { 0, 9, 9 }) == 1, "numeric, not text")

-- Shell quoting, checked by a real /bin/sh.
check(M.shell_quote("a b") == "'a b'", "spaces")
local tricky = "it's $HOME `x` \"q\""
local p = io.popen("printf '%s' " .. M.shell_quote(tricky))
local echoed = p:read("*a")
p:close()
check(echoed == tricky, "quoted word survives the shell: " .. echoed)
local cmd = M.launch_command("/b/nirumasterlab", "/m/A'B/send-to-masterlab.txt")
check(cmd:find("setsid '/b/nirumasterlab' --send '/m/A'\\''B/send-to-masterlab.txt' >/dev/null 2>&1 &", 1, true),
  "detached launch: " .. cmd)

-- Finding the binary.
local present = { ["/opt/bin/nirumasterlab"] = true, ["/h/.local/bin/nirumasterlab"] = true }
local function ex(path) return present[path] == true end
check(M.find_binary("/usr/bin:/opt/bin/", "/h", ex) == "/opt/bin/nirumasterlab", "on PATH")
check(M.find_binary("/usr/bin", "/h", ex) == "/h/.local/bin/nirumasterlab", "~/.local/bin fallback")
check(M.find_binary("", "/x", ex) == nil, "missing")

-- The send list.
local text = M.format_list({
  project = "/h/Music/Masters/A/A.nmlab", album = "A", artist = "Niru\tCon", rate = 48000.0,
  tracks = { { title = "One\ttwo", path = "/p/One.wav" }, { title = "Three", path = "/p/Three.wav" } },
  notes = { "Master FX bypassed for the render: ReaLimit" },
})
check(text == "nirumasterlab-send 1\nproject\t/h/Music/Masters/A/A.nmlab\nalbum\tA\nartist\tNiru Con\n"
  .. "rate\t48000\ntrack\tOne two\t/p/One.wav\ntrack\tThree\t/p/Three.wav\n"
  .. "note\tMaster FX bypassed for the render: ReaLimit\n", "list format:\n" .. text)
check(not M.format_list({ project = "/x", album = "A", rate = 44100, tracks = {} }):find("artist"),
  "no artist line without an artist")

-- Render settings bookkeeping.
local store = { RENDER_SRATE = 44100, RENDER_DITHER = 3, RENDER_FILE = "Renders", RENDER_FORMAT = "bDNwbQ==" }
local saved = M.save_render(function(k) return store[k] or 0 end, function(k) return store[k] or "" end)
store.RENDER_SRATE, store.RENDER_FILE, store.RENDER_DITHER = 1, "x", 0
local failed = M.restore_render(saved,
  function(k, v) if k == "RENDER_DITHER" then error("no") end store[k] = v end,
  function(k, v) store[k] = v end)
check(store.RENDER_SRATE == 44100 and store.RENDER_FILE == "Renders", "restored")
check(#failed == 1 and failed[1] == "RENDER_DITHER", "a failed key is reported, the rest restored")
local num, str = M.render_settings("/d", "Intro", 48000, 1.5, 9)
check(num.RENDER_BOUNDSFLAG == 0 and num.RENDER_STARTPOS == 1.5 and num.RENDER_ENDPOS == 9, "region bounds")
check(num.RENDER_DITHER == 0 and num.RENDER_NORMALIZE == 0 and num.RENDER_SETTINGS == 0, "plain master mix")
check(str.RENDER_FORMAT == M.WAV24 and str.RENDER_FORMAT2 == "", "24-bit WAV only")
for k in pairs(num) do
  local known = false
  for _, s in ipairs(M.RENDER_NUM_KEYS) do known = known or s == k end
  check(known, "every changed number is saved: " .. k)
end
for k in pairs(str) do
  local known = false
  for _, s in ipairs(M.RENDER_STR_KEYS) do known = known or s == k end
  check(known, "every changed string is saved: " .. k)
end
check(math.abs(M.peak_db(10 ^ (3 / 20)) - (-3)) < 1e-9, "peak from gain")

-- ---------------------------------------------------------------------------
-- The whole action against a fake REAPER
-- ---------------------------------------------------------------------------

local base = os.tmpname()
os.remove(base)
os.execute("mkdir -p '" .. base .. "'")
local real_getenv = os.getenv
os.getenv = function(k)
  if k == "HOME" then return base end
  if k == "PATH" then return "/nonexistent" end
  return real_getenv(k)
end

local function exists(path)
  local f = io.open(path, "rb")
  if f then f:close() return true end
  return false
end
local function slurp(path)
  local f = io.open(path, "rb")
  local t = f:read("*a")
  f:close()
  return t
end

local ORIGINAL = {
  RENDER_SETTINGS = 1, RENDER_BOUNDSFLAG = 2, RENDER_CHANNELS = 1, RENDER_SRATE = 96000,
  RENDER_STARTPOS = 5, RENDER_ENDPOS = 7, RENDER_DITHER = 3, RENDER_NORMALIZE = 1,
  RENDER_ADDTOPROJ = 1, RENDER_FILE = "Renders", RENDER_PATTERN = "$project",
  RENDER_FORMAT = "bDNwbQ==", RENDER_FORMAT2 = "Z2dvYw==",
  PROJECT_SRATE_USE = 1, PROJECT_SRATE = 44100, PROJECT_AUTHOR = "Niru",
}

local function fake(opts)
  local st = {}
  for k, v in pairs(ORIGINAL) do st[k] = v end
  local fx = {
    { name = "VST: ReaEQ (Cockos)", on = true },
    { name = "VST: ReaLimit (Cockos)", on = true },
    { name = "VST3: FabFilter Pro-L 2 (FabFilter)", on = false },
    { name = "JS: Stuck Clipper", on = true, stuck = true },
  }
  local f = { st = st, fx = fx, renders = {}, boxes = {}, console = {}, renders_seen = {} }
  reaper = {
    GetProjectName = function() return opts.project_name or "" end,
    GetUserInputs = function(_, _, _, default)
      f.asked = default
      if opts.cancel then return false, "" end
      return true, opts.typed or default
    end,
    EnumProjectMarkers3 = function(_, i)
      local r = (opts.markers or {})[i + 1]
      if not r then return 0 end
      return i + 1, r[1], r[2], r[3], r[4], i + 1, 0
    end,
    GetSetProjectInfo = function(_, k, v, set)
      if set then st[k] = v end
      return st[k] or 0
    end,
    GetSetProjectInfo_String = function(_, k, v, set)
      if set then
        if opts.refuse_restore and k == "RENDER_PATTERN" and v == "$project" then error("refused") end
        st[k] = v
        return true, v
      end
      return st[k] ~= nil, st[k] or ""
    end,
    GetMasterTrack = function() return "master" end,
    TrackFX_GetCount = function() return #fx end,
    TrackFX_GetFXName = function(_, i) return true, fx[i + 1].name end,
    TrackFX_GetEnabled = function(_, i) return fx[i + 1].on end,
    TrackFX_SetEnabled = function(_, i, on) if not fx[i + 1].stuck then fx[i + 1].on = on end end,
    TrackFX_GetOffline = function() return false end,
    RecursiveCreateDirectory = function(path) os.execute("mkdir -p '" .. path .. "'"); return 1 end,
    file_exists = exists,
    Main_OnCommand = function(id)
      assert(id == M.RENDER_ACTION, "the render action")
      local snap = {}
      for k, v in pairs(st) do snap[k] = v end
      for _, x in ipairs(fx) do snap[x.name] = x.on end
      f.renders_seen[#f.renders_seen + 1] = snap
      if opts.fail_at == #f.renders_seen then error("render crashed") end
      if opts.skip_at == #f.renders_seen then return end
      local out = io.open(st.RENDER_FILE .. "/" .. st.RENDER_PATTERN .. ".wav", "wb")
      out:write("RIFF")
      out:close()
    end,
    ShowMessageBox = function(msg) f.boxes[#f.boxes + 1] = msg; return 1 end,
    ShowConsoleMsg = function(msg) f.console[#f.console + 1] = msg end,
  }
  M.run_capture = function(c)
    f.version_cmd = c
    return opts.version or "nirumasterlab 0.14.0\n"
  end
  M.execute = function(c) f.launched = c end
  return f
end

local function same_as_original(f, label)
  for _, k in ipairs(M.RENDER_NUM_KEYS) do check(f.st[k] == ORIGINAL[k], label .. ": " .. k .. " restored") end
  for _, k in ipairs(M.RENDER_STR_KEYS) do check(f.st[k] == ORIGINAL[k], label .. ": " .. k .. " restored") end
  check(f.fx[1].on and f.fx[2].on and not f.fx[3].on and f.fx[4].on, label .. ": master FX as before")
end

-- Regions, a bypassed limiter, one that will not bypass, NIRUMASTERLAB found.
os.execute("mkdir -p '" .. base .. "/.local/bin'")
io.open(base .. "/.local/bin/nirumasterlab", "w"):close()
local f = fake({
  project_name = "Night/Songs.rpp",
  markers = { { true, 60, 120, "Second\tSong" }, { false, 5, 0, "a marker" }, { true, 0, 60, "First" } },
})
local res = M.main()
local root = base .. "/Music/Masters/Night-Songs"
local dir = root .. "/Premasters"
check(#f.renders_seen == 2, "two renders")
local r1 = f.renders_seen[1]
check(r1.RENDER_PATTERN == "First" and r1.RENDER_STARTPOS == 0 and r1.RENDER_ENDPOS == 60, "first region first")
check(r1.RENDER_FILE == dir and r1.RENDER_BOUNDSFLAG == 0, "into Premasters, custom bounds")
check(r1.RENDER_SRATE == 44100 and r1.RENDER_CHANNELS == 2 and r1.RENDER_FORMAT == M.WAV24, "rate, stereo, WAV24")
check(r1.RENDER_DITHER == 0 and r1.RENDER_NORMALIZE == 0 and r1.RENDER_SETTINGS == 0 and r1.RENDER_FORMAT2 == "",
  "no dither, no normalising, master mix, no second format")
check(r1.RENDER_ADDTOPROJ == 0, "not added to the project")
check(r1["VST: ReaLimit (Cockos)"] == false and r1["VST: ReaEQ (Cockos)"] == true, "limiter bypassed, EQ not")
check(f.renders_seen[2].RENDER_PATTERN == "Second Song", "second region")
same_as_original(f, "after a good run")
check(exists(dir .. "/First.wav") and exists(dir .. "/Second Song.wav"), "premasters on disk")
local list = slurp(root .. "/send-to-masterlab.txt")
local want = "nirumasterlab-send 1\n"
  .. "project\t" .. root .. "/Night-Songs.nmlab\n"
  .. "album\tNight-Songs\n"
  .. "artist\tNiru\n"
  .. "rate\t44100\n"
  .. "track\tFirst\t" .. dir .. "/First.wav\n"
  .. "track\tSecond Song\t" .. dir .. "/Second Song.wav\n"
check(list:sub(1, #want) == want, "send list:\n" .. list)
check(list:find("note\tMaster FX bypassed for the render: VST: ReaLimit (Cockos)\n", 1, true), "bypass note")
check(list:find("note\tCould not bypass master FX JS: Stuck Clipper", 1, true), "stuck FX note")
check(list:find("note\tPremasters should peak around -3 dBFS", 1, true), "peak advice")
check(not list:find("\t\t"), "no empty fields")
check(f.version_cmd == M.shell_quote(base .. "/.local/bin/nirumasterlab") .. " --version", "version asked")
check(f.launched and f.launched:find(M.shell_quote(root .. "/send-to-masterlab.txt"), 1, true), "launched")
check(#f.boxes == 1 and f.boxes[1]:find("Stuck Clipper", 1, true), "the stuck FX is shown")
check(res.launched and #res.rendered == 2, "result")

-- Again: the old premasters are replaced, no question asked.
f = fake({ project_name = "Night/Songs.rpp", markers = { { true, 0, 60, "First" } } })
f.fx[4].stuck = false
M.main()
check(#f.boxes == 0 and #f.console == 1 and f.console[1]:find("sent to NIRUMASTERLAB", 1, true), "quiet success")
check(f.console[1]:find("1 of 1", 1, true), "console summary")

-- No regions, unsaved project: asked for a name, the whole project.
f = fake({ typed = " Demo  ", version = "nirumasterlab 0.13.2" })
f.fx[4].stuck = false
ORIGINAL.PROJECT_AUTHOR = nil
f.st.PROJECT_AUTHOR = nil
res = M.main()
ORIGINAL.PROJECT_AUTHOR = "Niru"
check(f.asked == "Untitled", "asked for the album name")
check(#f.renders_seen == 1 and f.renders_seen[1].RENDER_BOUNDSFLAG == 1, "whole project")
check(f.renders_seen[1].RENDER_PATTERN == "Demo", "named after the album")
list = slurp(base .. "/Music/Masters/Demo/send-to-masterlab.txt")
check(list:find("\ntrack\tDemo\t" .. base .. "/Music/Masters/Demo/Premasters/Demo.wav\n", 1, true), "one track")
check(not list:find("\nartist\t"), "no artist")
check(not f.launched, "too old: not launched")
check(#f.boxes == 1 and f.boxes[1]:find("0.14.0 or newer", 1, true), "explains the version")
same_as_original(f, "after the old-version run")

-- Cancelled name: nothing at all.
f = fake({ cancel = true })
check(M.main() == nil and #f.renders_seen == 0 and #f.boxes == 0, "cancel does nothing")

-- A render that crashes: settings and master FX are still restored.
f = fake({ project_name = "Crash.rpp", markers = { { true, 0, 1, "A" }, { true, 1, 2, "B" } }, fail_at = 2 })
f.fx[4].stuck = false
res = M.main()
same_as_original(f, "after a crash")
check(not f.launched, "not launched after a crash")
check(#f.boxes == 1 and f.boxes[1]:find("render crashed", 1, true), "the crash is shown")
check(#res.rendered == 1, "the first file is kept")

-- A render that leaves no file: shown, not launched.
f = fake({ project_name = "Gap.rpp", skip_at = 1 })
f.fx[4].stuck = false
os.remove(base .. "/Music/Masters/Gap/Premasters/Gap.wav")
M.main()
check(not f.launched and f.boxes[1]:find("Not rendered", 1, true), "missing file reported")

-- A setting REAPER refuses to take back is reported, the rest restored.
f = fake({ project_name = "Refuse.rpp", refuse_restore = true })
f.fx[4].stuck = false
M.main()
check(f.boxes[1] and f.boxes[1]:find("RENDER_PATTERN", 1, true), "restore failure reported")
check(f.st.RENDER_FILE == ORIGINAL.RENDER_FILE and f.st.RENDER_SRATE == ORIGINAL.RENDER_SRATE, "others restored")

-- Not found anywhere.
os.remove(base .. "/.local/bin/nirumasterlab")
f = fake({ project_name = "Lost.rpp" })
f.fx[4].stuck = false
M.main()
check(not f.launched and f.boxes[1]:find("was not found", 1, true), "missing binary explained")
check(exists(base .. "/Music/Masters/Lost/send-to-masterlab.txt"), "list still written")

-- Auto Color registers the action in REAPER's action list at startup.
local AC = dofile(here .. "/scripts/lua/nirux_autocolor.lua")
local calls = {}
reaper = {
  GetResourcePath = function() return "/res" end,
  file_exists = function() return true end,
  AddRemoveReaScript = function(add, section, path, commit)
    calls[#calls + 1] = { add = add, section = section, path = path, commit = commit }
    return 4242
  end,
}
check(AC.register_actions() == 4242, "toggle id")
check(#calls == 3, "three actions")
check(calls[3].path == "/res/Scripts/NIRUX/NIRUX - Send to MASTERLAB.lua" and calls[3].add and calls[3].section == 0,
  "send action registered in the main section")
check(not calls[1].commit and not calls[2].commit and calls[3].commit, "committed once, at the end")
calls = {}
reaper.file_exists = function(path) return not path:find("MASTERLAB", 1, true) end
AC.register_actions()
check(#calls == 2 and calls[2].commit, "a missing script is skipped and the rest still committed")

os.getenv = real_getenv
os.execute("rm -rf '" .. base .. "'")
print("ok " .. n)
