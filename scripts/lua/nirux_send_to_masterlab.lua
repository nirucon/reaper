-- NIRUX: Send to MASTERLAB. Renders the open project's premasters and hands
-- them to NIRUMASTERLAB (nirux-audio 0.14.0 or newer) as an album.
--
-- Installed by reaper-suite into <resource>/Scripts/NIRUX/ next to NIRUX Auto
-- Color; the action "NIRUX - Send to MASTERLAB.lua" loads this file and calls
-- M.main(). What it does:
--
--   * album name = the project's file name without .rpp (asked for when the
--     project is unsaved);
--   * renders ~/Music/Masters/<Album>/Premasters/<region>.wav, one file per
--     region in timeline order, or <Album>.wav for the whole project when it
--     has no regions: 24-bit WAV, the project's sample rate, stereo master
--     mix, no dither, no normalisation;
--   * bypasses enabled limiters, maximizers, clippers and loudness tools on
--     the master for the render, and turns them back on afterwards;
--   * writes ~/Music/Masters/<Album>/send-to-masterlab.txt and starts
--     `nirumasterlab --send <that file>` without waiting for it.
--
-- The project's own render settings are saved first and put back exactly
-- afterwards, also when something fails. These are settings of the project;
-- reaper.ini is never touched.
--
-- Written for Lua 5.1 to 5.4: REAPER runs 5.4, the tests run LuaJIT.

local M = {}

M.TITLE = "NIRUX: Send to MASTERLAB"
M.MIN_VERSION = { 0, 14, 0 }
M.RENDER_ACTION = 42230 -- File: Render project, using the most recent render settings, auto-close render dialog
M.WAV24 = "ZXZhdxgAAQ=="  -- REAPER's WAV sink config: "evaw", 24 bit, default options
M.LIST_NAME = "send-to-masterlab.txt"
M.HOT_PEAK_DB = -1.0     -- a premaster that peaks above this gets a note
M.TARGET_PEAK_DB = -3

-- Every render setting this script changes, saved before and restored after.
M.RENDER_NUM_KEYS = {
  "RENDER_SETTINGS", "RENDER_BOUNDSFLAG", "RENDER_CHANNELS", "RENDER_SRATE",
  "RENDER_STARTPOS", "RENDER_ENDPOS", "RENDER_DITHER", "RENDER_NORMALIZE",
  "RENDER_ADDTOPROJ",
}
M.RENDER_STR_KEYS = { "RENDER_FILE", "RENDER_PATTERN", "RENDER_FORMAT", "RENDER_FORMAT2" }

-- ---------------------------------------------------------------------------
-- Pure helpers (no REAPER needed; unit-tested)
-- ---------------------------------------------------------------------------

local function trim(s)
  return (s:gsub("^%s+", ""):gsub("%s+$", ""))
end

-- One line of text: tabs, newlines and other control characters become
-- spaces, runs of spaces become one, and the ends are trimmed.
function M.one_line(s)
  s = tostring(s or ""):gsub("[%c]", " "):gsub("  +", " ")
  return trim(s)
end

-- A name that is safe as a file or folder name: no "/" or "\" (they become
-- "-"), no "$" (a REAPER render wildcard), no control characters, no
-- leading dots, trimmed. FALLBACK when nothing is left.
function M.sanitize(name, fallback)
  local s = M.one_line(name):gsub("[/\\]", "-"):gsub("%$", "-")
  s = trim(s:gsub("^[%.%s]+", ""))
  if s == "" then return fallback end
  return s
end

-- "Album.rpp" -> "Album" (any case of the extension).
function M.album_from_project(name)
  name = tostring(name or "")
  return (name:gsub("%.[rR][pP][pP]$", ""))
end

-- Regions in timeline order: by start, then end, then REAPER's number.
function M.order_regions(regions)
  local out = {}
  for i, r in ipairs(regions) do out[i] = r end
  table.sort(out, function(a, b)
    if a.pos ~= b.pos then return a.pos < b.pos end
    if a.rgnend ~= b.rgnend then return a.rgnend < b.rgnend end
    return (a.index or 0) < (b.index or 0)
  end)
  return out
end

-- The tracks to render: { title, file } in timeline order. With no regions
-- the whole project is one track named after the album. File names are
-- unique (without regard to case): a second "Intro" becomes "Intro (2)".
function M.plan_tracks(regions, album)
  local tracks = {}
  local ordered = M.order_regions(regions or {})
  if #ordered == 0 then
    tracks[1] = { title = M.one_line(album), file = M.sanitize(album, "Untitled") }
    return tracks
  end
  local used = {}
  for i, r in ipairs(ordered) do
    local title = M.one_line(r.name)
    if title == "" then title = "Track " .. i end
    local base = M.sanitize(title, "Track " .. i)
    local file, n = base, 1
    while used[file:lower()] do
      n = n + 1
      file = base .. " (" .. n .. ")"
    end
    used[file:lower()] = true
    tracks[#tracks + 1] = { title = title, file = file, pos = r.pos, rgnend = r.rgnend }
  end
  return tracks
end

-- Does an FX name look like a limiter, maximizer, clipper or loudness tool?
M.LIMITER_WORDS = {
  "limit", "maxim", "clip", "loudmax", "loudness", "pro%-l", "ozone", "nirumaster",
  "brickwall", "elevate",
}
function M.is_limiter(name)
  local s = tostring(name or ""):lower()
  for _, w in ipairs(M.LIMITER_WORDS) do
    if s:find(w) then return true end
  end
  -- Waves L1, L2, L3 (and L316), as a word of their own.
  if (" " .. s .. " "):find("[^%w]l[123]%d*[^%w]") then return true end
  return false
end

-- "nirumasterlab 0.14.2" -> { 0, 14, 2 }; nil without a version.
function M.parse_version(text)
  local a, b, c = tostring(text or ""):match("(%d+)%.(%d+)%.?(%d*)")
  if not a then return nil end
  return { tonumber(a), tonumber(b), tonumber(c) or 0 }
end

-- -1, 0 or 1.
function M.compare_versions(a, b)
  for i = 1, 3 do
    local x, y = a[i] or 0, b[i] or 0
    if x ~= y then return x < y and -1 or 1 end
  end
  return 0
end

function M.version_ok(text)
  local v = M.parse_version(text)
  return v ~= nil and M.compare_versions(v, M.MIN_VERSION) >= 0, v
end

-- A word for /bin/sh: single quotes, with ' written as '\''.
function M.shell_quote(s)
  return "'" .. tostring(s):gsub("'", "'\\''") .. "'"
end

-- The command that starts NIRUMASTERLAB in its own session, not waiting.
function M.launch_command(bin, list)
  local q, l = M.shell_quote(bin), M.shell_quote(list)
  return "if command -v setsid >/dev/null 2>&1; then setsid " .. q .. " --send " .. l
    .. " >/dev/null 2>&1 & else nohup " .. q .. " --send " .. l .. " >/dev/null 2>&1 & fi"
end

-- Where nirumasterlab is: the first executable on PATH, else
-- ~/.local/bin/nirumasterlab (REAPER started from a menu may have a short
-- PATH). EXISTS(path) says whether a file is there.
function M.find_binary(path_env, home, exists)
  for dir in tostring(path_env or ""):gmatch("[^:]+") do
    local p = dir:gsub("/+$", "") .. "/nirumasterlab"
    if exists(p) then return p end
  end
  if home and home ~= "" then
    local p = home .. "/.local/bin/nirumasterlab"
    if exists(p) then return p end
  end
  return nil
end

-- The send list. INFO = { project, album, artist?, rate, tracks = {{title,
-- path}}, notes = {...} }.
function M.format_list(info)
  local out = { "nirumasterlab-send 1" }
  local function add(key, ...)
    local parts = { key }
    for _, v in ipairs({ ... }) do parts[#parts + 1] = M.one_line(v) end
    out[#out + 1] = table.concat(parts, "\t")
  end
  add("project", info.project)
  add("album", info.album)
  if info.artist and M.one_line(info.artist) ~= "" then add("artist", info.artist) end
  add("rate", tostring(math.floor((tonumber(info.rate) or 0) + 0.5)))
  for _, t in ipairs(info.tracks or {}) do add("track", t.title, t.path) end
  for _, n in ipairs(info.notes or {}) do add("note", n) end
  return table.concat(out, "\n") .. "\n"
end

-- Render settings bookkeeping. GET_NUM(key) and GET_STR(key) read the
-- project; SET_NUM(key, v) and SET_STR(key, v) write it.
function M.save_render(get_num, get_str)
  local saved = { num = {}, str = {} }
  for _, k in ipairs(M.RENDER_NUM_KEYS) do saved.num[k] = get_num(k) end
  for _, k in ipairs(M.RENDER_STR_KEYS) do saved.str[k] = get_str(k) end
  return saved
end

-- Puts every saved value back, each on its own (one failure does not stop
-- the rest). Returns the keys that could not be restored.
function M.restore_render(saved, set_num, set_str)
  local failed = {}
  for _, k in ipairs(M.RENDER_STR_KEYS) do
    if saved.str[k] ~= nil and not pcall(set_str, k, saved.str[k]) then failed[#failed + 1] = k end
  end
  for _, k in ipairs(M.RENDER_NUM_KEYS) do
    if saved.num[k] ~= nil and not pcall(set_num, k, saved.num[k]) then failed[#failed + 1] = k end
  end
  return failed
end

-- The settings for one render: master mix, WAV 24-bit, no dither, no
-- normalising, not added to the project. START/STOP nil: the whole project.
function M.render_settings(dir, pattern, rate, start, stop)
  local num = {
    RENDER_SETTINGS = 0, RENDER_CHANNELS = 2, RENDER_SRATE = rate,
    RENDER_DITHER = 0, RENDER_NORMALIZE = 0, RENDER_ADDTOPROJ = 0,
    RENDER_BOUNDSFLAG = start and 0 or 1,
  }
  if start then
    num.RENDER_STARTPOS = start
    num.RENDER_ENDPOS = stop
  end
  local str = { RENDER_FILE = dir, RENDER_PATTERN = pattern, RENDER_FORMAT = M.WAV24, RENDER_FORMAT2 = "" }
  return num, str
end

function M.peak_db(gain)
  gain = tonumber(gain)
  if not gain or gain <= 0 then return nil end
  return -20 * math.log(gain) / math.log(10)
end

-- ---------------------------------------------------------------------------
-- REAPER part
-- ---------------------------------------------------------------------------

local function file_exists(path)
  if reaper.file_exists then return reaper.file_exists(path) end
  local f = io.open(path, "rb")
  if f then f:close() return true end
  return false
end

-- Overridable in tests.
function M.exists(path) return file_exists(path) end

function M.run_capture(cmd)
  local p = io.popen(cmd .. " 2>/dev/null")
  if not p then return "" end
  local out = p:read("*a") or ""
  p:close()
  return out
end

function M.execute(cmd) return os.execute(cmd) end

function M.write_file(path, text)
  local tmp = path .. ".tmp"
  local f = io.open(tmp, "wb")
  if not f then return false end
  local ok = f:write(text)
  f:close()
  if not ok then os.remove(tmp) return false end
  if not os.rename(tmp, path) then os.remove(tmp) return false end
  return true
end

function M.regions(proj)
  local out, i = {}, 0
  while true do
    local ret, isrgn, pos, rgnend, name, idx = reaper.EnumProjectMarkers3(proj, i)
    if not ret or ret == 0 then break end
    if isrgn and rgnend > pos then
      out[#out + 1] = { pos = pos, rgnend = rgnend, name = name, index = idx }
    end
    i = i + 1
  end
  return out
end

function M.sample_rate(proj)
  if reaper.GetSetProjectInfo(proj, "PROJECT_SRATE_USE", 0, false) == 1 then
    local r = reaper.GetSetProjectInfo(proj, "PROJECT_SRATE", 0, false)
    if r and r > 0 then return math.floor(r + 0.5) end
  end
  if reaper.GetAudioDeviceInfo then
    local ok, v = reaper.GetAudioDeviceInfo("SRATE", "")
    if ok and tonumber(v) and tonumber(v) > 0 then return math.floor(tonumber(v) + 0.5) end
  end
  return 48000
end

function M.artist(proj)
  local ok, _, a = pcall(reaper.GetSetProjectInfo_String, proj, "PROJECT_AUTHOR", "", false)
  if ok and a and M.one_line(a) ~= "" then return M.one_line(a) end
  local ok2, _, t = pcall(reaper.GetSetProjectInfo_String, proj, "RENDER_METADATA", "ID3:TPE1", false)
  if ok2 and t and M.one_line(t) ~= "" and t ~= "ID3:TPE1" then return M.one_line(t) end
  return nil
end

-- Bypass the master's enabled limiters. Returns the bypassed FX
-- ({ index, name }) and notes about any that could not be bypassed.
function M.bypass_master_limiters(proj)
  local master = reaper.GetMasterTrack(proj)
  local bypassed, notes = {}, {}
  for i = 0, reaper.TrackFX_GetCount(master) - 1 do
    local _, name = reaper.TrackFX_GetFXName(master, i, "")
    local offline = reaper.TrackFX_GetOffline and reaper.TrackFX_GetOffline(master, i)
    if M.is_limiter(name) and reaper.TrackFX_GetEnabled(master, i) and not offline then
      pcall(reaper.TrackFX_SetEnabled, master, i, false)
      if reaper.TrackFX_GetEnabled(master, i) then
        notes[#notes + 1] = "Could not bypass master FX " .. name .. ": the premasters include it"
      else
        bypassed[#bypassed + 1] = { index = i, name = name }
      end
    end
  end
  return bypassed, notes
end

function M.restore_master_fx(proj, bypassed)
  local master = reaper.GetMasterTrack(proj)
  local failed = {}
  for _, fx in ipairs(bypassed) do
    pcall(reaper.TrackFX_SetEnabled, master, fx.index, true)
    if not reaper.TrackFX_GetEnabled(master, fx.index) then failed[#failed + 1] = fx.name end
  end
  return failed
end

function M.measure_peak(path)
  if not (reaper.CalculateNormalization and reaper.PCM_Source_CreateFromFile) then return nil end
  local ok, db = pcall(function()
    local src = reaper.PCM_Source_CreateFromFile(path)
    if not src then return nil end
    local gain = reaper.CalculateNormalization(src, 2, 0, 0, 0) -- 2: peak, to 0 dBFS
    reaper.PCM_Source_Destroy(src)
    return M.peak_db(gain)
  end)
  return ok and db or nil
end

-- The album name: the project's, or asked for. nil when cancelled.
function M.album_name(proj)
  local name = M.album_from_project(reaper.GetProjectName(proj))
  if M.one_line(name) == "" then
    local ok, v = reaper.GetUserInputs(M.TITLE, 1, "Album name (project is unsaved):,extrawidth=150", "Untitled")
    if not ok then return nil end
    name = v
  end
  return M.sanitize(name, "Untitled")
end

-- Render every planned track, with the project's settings saved before and
-- restored after. Returns rendered { title, path }, notes, problems.
function M.render(proj, dir, tracks, rate)
  local function get_num(k) return reaper.GetSetProjectInfo(proj, k, 0, false) end
  local function get_str(k)
    local _, v = reaper.GetSetProjectInfo_String(proj, k, "", false)
    return v
  end
  local function set_num(k, v) reaper.GetSetProjectInfo(proj, k, v, true) end
  local function set_str(k, v) reaper.GetSetProjectInfo_String(proj, k, v, true) end

  local saved = M.save_render(get_num, get_str)
  local bypassed, notes = {}, {}
  local rendered, problems = {}, {}
  local ok, err = pcall(function()
    local fx_notes
    bypassed, fx_notes = M.bypass_master_limiters(proj)
    for _, n in ipairs(fx_notes) do notes[#notes + 1] = n; problems[#problems + 1] = n end
    if #bypassed > 0 then
      local names = {}
      for _, fx in ipairs(bypassed) do names[#names + 1] = fx.name end
      notes[#notes + 1] = "Master FX bypassed for the render: " .. table.concat(names, ", ")
    end
    for _, t in ipairs(tracks) do
      local path = dir .. "/" .. t.file .. ".wav"
      os.remove(path) -- an earlier premaster of ours: no "overwrite?" question
      local num, str = M.render_settings(dir, t.file, rate, t.pos, t.rgnend)
      for _, k in ipairs(M.RENDER_STR_KEYS) do
        if str[k] ~= nil then set_str(k, str[k]) end
      end
      for _, k in ipairs(M.RENDER_NUM_KEYS) do
        if num[k] ~= nil then set_num(k, num[k]) end
      end
      reaper.Main_OnCommand(M.RENDER_ACTION, 0)
      if M.exists(path) then
        rendered[#rendered + 1] = { title = t.title, path = path }
      else
        problems[#problems + 1] = "Not rendered: " .. path
      end
    end
  end)
  -- Always: master FX back on, render settings back as they were.
  local fx_failed = M.restore_master_fx(proj, bypassed)
  if #fx_failed > 0 then
    problems[#problems + 1] = "Turn these master FX on again by hand: " .. table.concat(fx_failed, ", ")
  end
  local keys = M.restore_render(saved, set_num, set_str)
  if #keys > 0 then
    problems[#problems + 1] = "Could not restore the render settings " .. table.concat(keys, ", ")
  end
  if not ok then problems[#problems + 1] = "Render failed: " .. tostring(err) end
  return rendered, notes, problems
end

function M.main()
  local proj = 0
  local album = M.album_name(proj)
  if not album then return end
  local home = os.getenv("HOME") or ""
  if home == "" then
    reaper.ShowMessageBox("HOME is not set: nowhere to put the premasters.", M.TITLE, 0)
    return
  end
  local root = home .. "/Music/Masters/" .. album
  local dir = root .. "/Premasters"
  reaper.RecursiveCreateDirectory(dir, 0)
  local rate = M.sample_rate(proj)
  local tracks = M.plan_tracks(M.regions(proj), album)

  local rendered, notes, problems = M.render(proj, dir, tracks, rate)

  local hot = {}
  local measured = false
  for _, t in ipairs(rendered) do
    local db = M.measure_peak(t.path)
    if db then
      measured = true
      if db > M.HOT_PEAK_DB then hot[#hot + 1] = string.format("%s (%.1f dBFS)", t.title, db) end
    end
  end
  if #hot > 0 then
    notes[#notes + 1] = "Peaks above " .. M.HOT_PEAK_DB .. " dBFS: " .. table.concat(hot, ", ")
      .. ". Premasters should peak around " .. M.TARGET_PEAK_DB .. " dBFS with no master limiter"
  elseif not measured then
    notes[#notes + 1] = "Premasters should peak around " .. M.TARGET_PEAK_DB
      .. " dBFS with no master limiter (not measured here)"
  end

  local list = root .. "/" .. M.LIST_NAME
  local text = M.format_list({
    project = root .. "/" .. album .. ".nmlab",
    album = album,
    artist = M.artist(proj),
    rate = rate,
    tracks = rendered,
    notes = notes,
  })
  local listed = M.write_file(list, text)
  if not listed then
    problems[#problems + 1] = "Could not write " .. list
  end

  -- Master FX that stayed on is a note, not a reason to stop: the user
  -- decides in NIRUMASTERLAB. Missing files or no list are.
  local launched = false
  if #rendered == #tracks and listed then
    local bin = M.find_binary(os.getenv("PATH"), home, M.exists)
    local good = bin and M.version_ok(M.run_capture(M.shell_quote(bin) .. " --version"))
    if good then
      M.execute(M.launch_command(bin, list))
      launched = true
    else
      problems[#problems + 1] = (bin and "NIRUMASTERLAB at " .. bin .. " is too old (or gave no version)." or "NIRUMASTERLAB was not found.")
        .. " NIRUMASTERLAB 0.14.0 or newer (nirux-audio) is needed. The premasters and "
        .. list .. " are ready: open them with 'nirumasterlab --send' once it is installed"
    end
  end

  local summary = string.format("%d of %d premaster(s) in %s", #rendered, #tracks, dir)
  if #problems > 0 then
    local lines = { summary, "" }
    for _, p in ipairs(problems) do lines[#lines + 1] = "- " .. p end
    for _, n in ipairs(notes) do lines[#lines + 1] = "- " .. n end
    reaper.ShowMessageBox(table.concat(lines, "\n"), M.TITLE, 0)
  else
    local lines = { M.TITLE .. ": " .. summary .. (launched and ", sent to NIRUMASTERLAB" or "") }
    for _, n in ipairs(notes) do lines[#lines + 1] = "  " .. n end
    reaper.ShowConsoleMsg(table.concat(lines, "\n") .. "\n")
  end
  return { rendered = rendered, notes = notes, problems = problems, list = list, launched = launched }
end

return M
