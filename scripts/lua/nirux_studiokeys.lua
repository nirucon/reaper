-- NIRUX studio keys: the small actions behind reaper-suite's studio keys and
-- the FCB1010 pedal board layout.
--
--   N         a new track named with a NIRUX Auto Color prefix (V, G, D ...)
--   Shift+C   count-in before recording on/off
--   I         input monitoring on/off for the selected tracks
--   pedal A   master volume, smoothed
--   pedal B   metronome volume, smoothed
--
-- Installed by reaper-suite into <resource>/Scripts/NIRUX/. Each action is a
-- one-line script ("NIRUX - New track (named).lua" ...) that loads this file.
-- The expression pedals only store where the pedal is; a small loop started
-- with REAPER (Scripts/__startup.lua, next to Auto Color) glides the volume
-- there, so a pedal can never make the level jump. Without that loop each
-- pedal message moves the volume one limited step.
--
-- Written for Lua 5.1 to 5.4: REAPER runs 5.4, the tests run LuaJIT.

local M = {}

M.EXT_SECTION = "NIRUX_Pedal"   -- ExtState: running, master, metronome (not persisted)
M.COUNTIN_BIT = 16              -- projmetroen: 1 metronome, 8 count-in before playback, 16 before recording
M.MASTER_FLOOR_DB = -60         -- pedal heel down: silent; just above: -60 dB
M.MASTER_TOP_DB = 0             -- toe down: unity, never louder
M.METRO_FLOOR_DB = -40
M.METRO_TOP_DB = 0
M.RATE_DB_PER_S = 30            -- the glide: 30 dB per second at most
M.STEP_DB = 1.5                 -- without the loop: at most this per message
M.SILENT_DB = -150

-- ---------------------------------------------------------------------------
-- Pure helpers (no REAPER needed; unit-tested)
-- ---------------------------------------------------------------------------

local function trim(s)
  return (s:gsub("^%s+", ""):gsub("%s+$", ""))
end

function M.has_bit(n, bit)
  n = math.floor(tonumber(n) or 0)
  return math.floor(n / bit) % 2 == 1
end

function M.toggle_bit(n, bit)
  n = math.floor(tonumber(n) or 0)
  if M.has_bit(n, bit) then return n - bit end
  return n + bit
end

-- The prefixes of the Auto Color rules, one per group (the shortest prefix
-- names it), sorted by prefix: { {prefix = "B", group = "Bass"}, ... }.
-- `rules` is what nirux_autocolor.lua's load_rules returns.
function M.groups(rules)
  local seen, out = {}, {}
  for _, r in ipairs(rules or {}) do
    local key = r.group
    if not seen[key] then
      seen[key] = #out + 1
      out[#out + 1] = { prefix = r.prefix, group = r.group }
    elseif #r.prefix < #out[seen[key]].prefix then
      out[seen[key]].prefix = r.prefix   -- the shortest prefix names the group
    end
  end
  table.sort(out, function(a, b) return a.prefix < b.prefix end)
  return out
end

-- "V vocal, G guitar, D drums ..." for the dialog.
function M.legend(rules)
  local parts = {}
  for _, g in ipairs(M.groups(rules)) do
    parts[#parts + 1] = g.prefix .. " " .. g.group:lower()
  end
  return table.concat(parts, ", ")
end

-- What the user typed into the dialog -> the track name.
--   "v"          -> "V: Vocals"     (the group name when nothing follows)
--   "V Lead"     -> "V: Lead"
--   "g: Rhythm"  -> "G: Rhythm"
--   "fx-Delay"   -> "FX: Delay"
--   "Pad"        -> "Pad"           (no prefix: a plain name, no colour)
--   ""           -> nil             (cancel)
function M.track_name(text, rules)
  text = trim(text or "")
  if text == "" then return nil end
  local upper = text:upper()
  for _, r in ipairs(rules or {}) do   -- longest prefix first
    local n = #r.prefix
    if upper:sub(1, n) == r.prefix then
      local rest = text:sub(n + 1)
      if rest == "" then return r.prefix .. ": " .. r.group end
      local sep = rest:sub(1, 1)
      if sep:match("[:%s%-]") then
        rest = trim(rest:gsub("^[:%s%-]+", ""))
        if rest == "" then rest = r.group end
        return r.prefix .. ": " .. rest
      end
    end
  end
  return text
end

-- Input monitoring for a set of tracks: when any is off, all go on (1);
-- when all are on (1 or auto/tape 2), all go off (0).
function M.monitor_target(values)
  for _, v in ipairs(values) do
    if (tonumber(v) or 0) == 0 then return 1 end
  end
  return 0
end

-- Pedal position 0..127 -> dB. 0 is silence; 1..127 runs from floor to top.
function M.pedal_db(val, floor_db, top_db)
  val = math.max(0, math.min(127, tonumber(val) or 0))
  if val <= 0 then return M.SILENT_DB end
  return floor_db + (top_db - floor_db) * (val / 127)
end

function M.db_to_gain(db)
  if db <= M.SILENT_DB + 0.001 then return 0 end
  return 10 ^ (db / 20)
end

function M.gain_to_db(gain)
  gain = tonumber(gain) or 0
  if gain <= 0 then return M.SILENT_DB end
  return 20 * math.log(gain) / math.log(10)
end

-- One glide step from `cur` toward `target` (dB), at most `max_step` dB.
-- Below the floor the level goes straight to silence only from the floor,
-- so the last step down is from floor_db to silent (inaudible at -60 dB).
function M.glide(cur, target, max_step, floor_db)
  if cur == target then return cur end
  if target <= M.SILENT_DB then
    if cur <= floor_db then return M.SILENT_DB end
    return math.max(cur - max_step, floor_db)
  end
  if cur <= M.SILENT_DB then cur = floor_db end
  if target > cur then return math.min(cur + max_step, target) end
  return math.max(cur - max_step, target)
end

-- ---------------------------------------------------------------------------
-- REAPER side
-- ---------------------------------------------------------------------------

function M.dir()
  return reaper.GetResourcePath() .. "/Scripts/NIRUX/"
end

local function autocolor_rules()
  local ok, AC = pcall(dofile, M.dir() .. "nirux_autocolor.lua")
  if ok and type(AC) == "table" then
    local text = AC.read_rules_text and AC.read_rules_text() or nil
    return AC.load_rules(text)
  end
  return {}
end

-- N: ask for the type and name, insert the track below the selection.
function M.new_track()
  local rules = autocolor_rules()
  local legend = M.legend(rules)
  local ok, answer = reaper.GetUserInputs("NIRUX: new track", 1,
    "Type and name (" .. legend .. "),extrawidth=260", "")
  if not ok then return end
  local name = M.track_name(answer, rules)
  if not name then return end
  local proj = 0
  local idx = reaper.CountTracks(proj)
  local n = reaper.CountSelectedTracks(proj)
  if n > 0 then
    local last = reaper.GetSelectedTrack(proj, n - 1)
    idx = math.floor(reaper.GetMediaTrackInfo_Value(last, "IP_TRACKNUMBER"))
  end
  reaper.Undo_BeginBlock()
  reaper.InsertTrackAtIndex(idx, true)
  local tr = reaper.GetTrack(proj, idx)
  reaper.GetSetMediaTrackInfo_String(tr, "P_NAME", name, true)
  reaper.SetOnlyTrackSelected(tr)
  reaper.TrackList_AdjustWindows(false)
  reaper.Undo_EndBlock("NIRUX: new track " .. name, -1)
end

-- Shift+C: count-in before recording on/off (Metronome settings).
function M.toggle_countin()
  local _, cur = reaper.get_config_var_string("projmetroen")
  local new = M.toggle_bit(cur, M.COUNTIN_BIT)
  reaper.set_config_var_string("projmetroen", tostring(new), 0)
  local on = M.has_bit(new, M.COUNTIN_BIT)
  local _, _, sec, cmd = reaper.get_action_context()
  if cmd and cmd > 0 then
    reaper.SetToggleCommandState(sec or 0, cmd, on and 1 or 0)
    reaper.RefreshToolbar2(sec or 0, cmd)
  end
  return on
end

-- I: input monitoring on/off for the selected tracks.
function M.toggle_input_monitor()
  local proj = 0
  local n = reaper.CountSelectedTracks(proj)
  if n == 0 then return end
  local values = {}
  for i = 0, n - 1 do
    values[#values + 1] = reaper.GetMediaTrackInfo_Value(reaper.GetSelectedTrack(proj, i), "I_RECMON")
  end
  local want = M.monitor_target(values)
  reaper.Undo_BeginBlock()
  for i = 0, n - 1 do
    reaper.SetMediaTrackInfo_Value(reaper.GetSelectedTrack(proj, i), "I_RECMON", want)
  end
  reaper.Undo_EndBlock(want == 0 and "NIRUX: input monitoring off" or "NIRUX: input monitoring on", -1)
end

-- The two expression pedals: where the level is now, and how to set it.
M.TARGETS = {
  master = {
    floor = M.MASTER_FLOOR_DB, top = M.MASTER_TOP_DB,
    get = function()
      return M.gain_to_db(reaper.GetMediaTrackInfo_Value(reaper.GetMasterTrack(0), "D_VOL"))
    end,
    set = function(db)
      reaper.SetMediaTrackInfo_Value(reaper.GetMasterTrack(0), "D_VOL", M.db_to_gain(db))
    end,
  },
  metronome = {
    floor = M.METRO_FLOOR_DB, top = M.METRO_TOP_DB,
    get = function()
      local _, v = reaper.get_config_var_string("projmetrov1")
      return M.gain_to_db(tonumber(v) or 0)
    end,
    set = function(db)
      reaper.set_config_var_string("projmetrov1", string.format("%.6f", M.db_to_gain(db)), 0)
    end,
  },
}

-- A pedal action (bound to the pedal's CC in absolute mode).
function M.pedal(kind)
  local t = M.TARGETS[kind]
  if not t then return end
  local is_new, _, _, _, _, res, val = reaper.get_action_context()
  if not is_new or not val or val < 0 then return end
  if res and res > 0 and res ~= 127 then val = val * 127 / res end
  local target = M.pedal_db(val, t.floor, t.top)
  if reaper.GetExtState(M.EXT_SECTION, "running") == "1" then
    reaper.SetExtState(M.EXT_SECTION, kind, tostring(target), false)
  else
    t.set(M.glide(t.get(), target, M.STEP_DB, t.floor))
  end
end

-- The glide loop, started with REAPER. Idle until a pedal moves.
function M.startup()
  if reaper.GetExtState(M.EXT_SECTION, "running") == "1" then return end
  reaper.SetExtState(M.EXT_SECTION, "running", "1", false)
  reaper.atexit(function() reaper.SetExtState(M.EXT_SECTION, "running", "", false) end)
  local last = reaper.time_precise()
  local function loop()
    local now = reaper.time_precise()
    local step = M.RATE_DB_PER_S * math.min(now - last, 0.1)
    last = now
    for kind, t in pairs(M.TARGETS) do
      local want = tonumber(reaper.GetExtState(M.EXT_SECTION, kind))
      if want then
        local cur = t.get()
        local nxt = M.glide(cur, want, step, t.floor)
        if math.abs(nxt - cur) > 0.0001 then t.set(nxt) end
        if math.abs(nxt - want) < 0.01 then reaper.DeleteExtState(M.EXT_SECTION, kind, false) end
      end
    end
    reaper.defer(loop)
  end
  loop()
end

return M
