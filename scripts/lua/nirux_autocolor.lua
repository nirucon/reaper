-- NIRUX Auto Color: colours REAPER tracks by a short name prefix.
--
-- Installed by reaper-suite into <resource>/Scripts/NIRUX/ and started with
-- REAPER from Scripts/__startup.lua. "D: Kick", "D Snare" and "d-hat" are
-- drums; "Drone" is not. Each track in a group gets its own shade of the
-- group colour, a track without a prefix inside a prefixed folder belongs to
-- that folder's group, and a colour you set by hand is never touched.
--
-- The rules live in nirux-autocolor.ini next to this file (yours to edit).
-- Written for Lua 5.1 to 5.4: REAPER runs 5.4, the tests run LuaJIT.

local M = {}

M.EXT_SECTION = "NIRUX_AutoColor"   -- ExtState: enabled (persisted), running
M.TRACK_EXT = "P_EXT:nirux_autocolor" -- the colour this script last set
M.RULES_FILE = "nirux-autocolor.ini"
M.TOGGLE_SCRIPT = "NIRUX - Auto Color (toggle).lua"
M.CUSTOM_FLAG = 0x1000000

-- Lightness steps for the shades of one group, by order within the group.
-- Small steps around the base, so a group never drifts into its neighbour
-- (the lightest drums must not look like percussion).
M.SHADE_STEPS = { 0, 0.06, -0.06, 0.11, -0.10, 0.03, -0.03, 0.085, -0.08 }

-- The defaults, used when the rules file is missing or empty.
M.DEFAULT_RULES = [[
D = #C49A3C  Drums
P = #CCC882  Percussion
S = #8063A8  Synths
B = #8F5E3E  Bass
G = #AC4A40  Guitars
V = #4F75A6  Vocals
K = #5F8F5A  Keys
F, FX = #737D87  FX and returns
]]

-- ---------------------------------------------------------------------------
-- Pure helpers (no REAPER needed; unit-tested)
-- ---------------------------------------------------------------------------

local function trim(s)
  return (s:gsub("^%s+", ""):gsub("%s+$", ""))
end

function M.parse_hex(s)
  local h = s and s:match("^#?(%x%x%x%x%x%x)$")
  if not h then return nil end
  return tonumber(h:sub(1, 2), 16), tonumber(h:sub(3, 4), 16), tonumber(h:sub(5, 6), 16)
end

-- "D = #C49A3C  Drums" or "F, FX = #737D87 FX and returns". Lines starting
-- with # or ; are comments. Returns a list of rules, longest prefix first:
-- { prefix = "FX", r =, g =, b =, group = "FX and returns" }.
function M.parse_rules(text)
  local rules = {}
  for line in (text .. "\n"):gmatch("([^\n]*)\n") do
    line = trim(line:gsub("\r", ""))
    if line ~= "" and not line:match("^[#;]") and not line:match("^%[") then
      local lhs, rhs = line:match("^([^=]+)=(.*)$")
      if lhs then
        local hex, name = trim(rhs):match("^(#?%x%x%x%x%x%x)%s*(.*)$")
        local r, g, b = M.parse_hex(hex)
        if r then
          local group = trim(name or "")
          for token in lhs:gmatch("[^,%s]+") do
            local prefix = token:upper()
            rules[#rules + 1] = { prefix = prefix, r = r, g = g, b = b,
                                  group = group ~= "" and group or prefix }
          end
        end
      end
    end
  end
  table.sort(rules, function(a, c)
    if #a.prefix ~= #c.prefix then return #a.prefix > #c.prefix end
    return a.prefix < c.prefix
  end)
  return rules
end

-- The rule whose prefix starts the name, followed by ":", "-" or a space.
-- Case does not matter. "Drone" does not match D; "FX: Delay" matches FX.
function M.match(name, rules)
  if not name then return nil end
  name = name:gsub("^%s+", "")
  local upper = name:upper()
  for _, rule in ipairs(rules) do
    local n = #rule.prefix
    if upper:sub(1, n) == rule.prefix then
      local nextc = name:sub(n + 1, n + 1)
      if nextc ~= "" and nextc:match("[:%s%-]") then return rule end
    end
  end
  return nil
end

local function rgb_to_hsl(r, g, b)
  r, g, b = r / 255, g / 255, b / 255
  local mx, mn = math.max(r, g, b), math.min(r, g, b)
  local l = (mx + mn) / 2
  if mx == mn then return 0, 0, l end
  local d = mx - mn
  local s = l > 0.5 and d / (2 - mx - mn) or d / (mx + mn)
  local h
  if mx == r then h = (g - b) / d + (g < b and 6 or 0)
  elseif mx == g then h = (b - r) / d + 2
  else h = (r - g) / d + 4 end
  return h / 6, s, l
end

local function hue(p, q, t)
  if t < 0 then t = t + 1 end
  if t > 1 then t = t - 1 end
  if t < 1 / 6 then return p + (q - p) * 6 * t end
  if t < 1 / 2 then return q end
  if t < 2 / 3 then return p + (q - p) * (2 / 3 - t) * 6 end
  return p
end

local function hsl_to_rgb(h, s, l)
  local r, g, b
  if s == 0 then
    r, g, b = l, l, l
  else
    local q = l < 0.5 and l * (1 + s) or l + s - l * s
    local p = 2 * l - q
    r, g, b = hue(p, q, h + 1 / 3), hue(p, q, h), hue(p, q, h - 1 / 3)
  end
  local function byte(x) return math.floor(x * 255 + 0.5) end
  return byte(r), byte(g), byte(b)
end

-- The shade for the index-th track (0-based) of a group: the base colour,
-- then small lightness steps, repeating after #SHADE_STEPS tracks.
function M.shade(r, g, b, index)
  local step = M.SHADE_STEPS[(index % #M.SHADE_STEPS) + 1]
  if step == 0 then return r, g, b end
  local h, s, l = rgb_to_hsl(r, g, b)
  l = math.max(0.12, math.min(0.88, l + step))
  return hsl_to_rgb(h, s, l)
end

-- Plan the colours for a list of tracks, in project order:
--   tracks[i] = { name = "D: Kick", parent = <index of the parent or nil> }
-- Returns plan[i] = { r, g, b, group } or false (no group). A track without
-- its own prefix takes the group of its nearest prefixed ancestor.
function M.plan(tracks, rules)
  local plan, count = {}, {}
  for i, t in ipairs(tracks) do
    local rule = M.match(t.name, rules)
    if not rule and t.parent then
      local p = plan[t.parent]
      rule = p and p.rule or nil
    end
    if rule then
      local n = count[rule.group] or 0
      count[rule.group] = n + 1
      local r, g, b = M.shade(rule.r, rule.g, rule.b, n)
      plan[i] = { r = r, g = g, b = b, group = rule.group, rule = rule }
    else
      plan[i] = false
    end
  end
  return plan
end

-- Whether this script may change a track's colour, and what to do:
-- current = I_CUSTOMCOLOR, ours = the value recorded in the track's P_EXT
-- (nil when none), want = the wanted I_CUSTOMCOLOR or nil (no group).
-- Returns new_colour (nil = leave), new_ext ("" clears, nil = leave).
function M.decide(current, ours, want)
  local custom = math.floor(current / M.CUSTOM_FLAG) % 2 == 1
  local owned = (not custom) or (ours ~= nil and current == ours)
  if not owned then
    -- Set by hand: never touch it, and forget that it was once ours.
    if ours ~= nil then return nil, "" end
    return nil, nil
  end
  if want then
    local colour = (current ~= want) and want or nil
    local ext = (ours ~= want) and string.format("%d", want) or nil
    return colour, ext
  end
  -- No group any more: take back our colour, leave "no colour" alone.
  local colour = custom and 0 or nil
  return colour, (ours ~= nil) and "" or nil
end

-- ---------------------------------------------------------------------------
-- REAPER glue
-- ---------------------------------------------------------------------------

function M.dir()
  return reaper.GetResourcePath() .. "/Scripts/NIRUX/"
end

function M.read_rules_text()
  local f = io.open(M.dir() .. M.RULES_FILE, "r")
  if not f then return nil end
  local text = f:read("*a")
  f:close()
  return text
end

function M.load_rules(text)
  local rules = text and M.parse_rules(text) or {}
  if #rules == 0 then rules = M.parse_rules(M.DEFAULT_RULES) end
  return rules
end

function M.enabled()
  return reaper.GetExtState(M.EXT_SECTION, "enabled") ~= "0"
end

-- One pass over the project. Returns the number of tracks whose colour
-- changes; with dry, only counts and changes nothing.
function M.pass(proj, rules, dry)
  local n = reaper.CountTracks(proj)
  if n == 0 then return 0 end
  local tracks, index = {}, {}
  for i = 0, n - 1 do
    local tr = reaper.GetTrack(proj, i)
    local _, name = reaper.GetSetMediaTrackInfo_String(tr, "P_NAME", "", false)
    local parent = reaper.GetParentTrack(tr)
    tracks[i + 1] = { tr = tr, name = name, parent = parent and index[parent] or nil }
    index[tr] = i + 1
  end
  local plan = M.plan(tracks, rules)
  local changed, began = 0, false
  for i, t in ipairs(tracks) do
    local p = plan[i]
    local want = p and (reaper.ColorToNative(p.r, p.g, p.b) + M.CUSTOM_FLAG) or nil
    local current = reaper.GetMediaTrackInfo_Value(t.tr, "I_CUSTOMCOLOR")
    local _, ext = reaper.GetSetMediaTrackInfo_String(t.tr, M.TRACK_EXT, "", false)
    local colour, new_ext = M.decide(current, tonumber(ext), want)
    if dry then
      if colour then changed = changed + 1 end
    elseif colour or new_ext then
      if not began then reaper.PreventUIRefresh(1); began = true end
      if colour then
        reaper.SetMediaTrackInfo_Value(t.tr, "I_CUSTOMCOLOR", colour)
        changed = changed + 1
      end
      if new_ext then
        reaper.GetSetMediaTrackInfo_String(t.tr, M.TRACK_EXT, new_ext, true)
      end
    end
  end
  if began then
    reaper.PreventUIRefresh(-1)
    if changed > 0 then reaper.UpdateArrange() end
  end
  return changed
end

-- The other NIRUX actions installed next to this script, registered in the
-- action list when REAPER starts.
M.ACTION_SCRIPTS = { "NIRUX - Recolour all tracks now.lua", "NIRUX - Send to MASTERLAB.lua" }

-- The toggle action's command ID (registering the scripts in the action list
-- on the way, which REAPER does once and then returns the same ID). Only the
-- last call commits reaper-kb.ini, and REAPER writes it itself.
function M.register_actions()
  local dir = M.dir()
  local present = {}
  for _, name in ipairs(M.ACTION_SCRIPTS) do
    if reaper.file_exists(dir .. name) then present[#present + 1] = name end
  end
  local id = reaper.AddRemoveReaScript(true, 0, dir .. M.TOGGLE_SCRIPT, #present == 0)
  for i, name in ipairs(present) do
    reaper.AddRemoveReaScript(true, 0, dir .. name, i == #present)
  end
  return id
end

function M.show_toggle(id, on)
  if id and id ~= 0 then
    reaper.SetToggleCommandState(0, id, on and 1 or 0)
    reaper.RefreshToolbar2(0, id)
  end
end

-- The background loop: does nothing until the project state change count,
-- the project tab, the rules file or the on/off switch changes.
function M.startup()
  if reaper.GetExtState(M.EXT_SECTION, "running") == "1" then return end
  reaper.SetExtState(M.EXT_SECTION, "running", "1", false)
  local ok, id = pcall(M.register_actions)
  M.show_toggle(ok and id or nil, M.enabled())

  local rules_text = M.read_rules_text()
  local rules = M.load_rules(rules_text)
  local last_proj, last_count, last_pass = nil, -1, 0
  local next_rules = 0
  local on, was_on = M.enabled(), false

  local function loop()
    local now = reaper.time_precise()
    on = M.enabled()
    if on then
      if now >= next_rules then
        next_rules = now + 2
        local text = M.read_rules_text()
        if text ~= rules_text then
          rules_text, rules = text, M.load_rules(text)
          last_count = -1
        end
      end
      local proj = reaper.EnumProjects(-1)
      local count = reaper.GetProjectStateChangeCount(proj)
      if (proj ~= last_proj or count ~= last_count or not was_on) and now - last_pass >= 0.15 then
        M.pass(proj, rules)
        last_proj, last_pass = proj, now
        last_count = reaper.GetProjectStateChangeCount(proj)
      end
    end
    was_on = on
    reaper.defer(loop)
  end
  reaper.atexit(function() reaper.DeleteExtState(M.EXT_SECTION, "running", false) end)
  reaper.defer(loop)
end

-- "NIRUX - Auto Color (toggle)"
function M.toggle()
  local on = not M.enabled()
  reaper.SetExtState(M.EXT_SECTION, "enabled", on and "1" or "0", true)
  local _, _, section, id = reaper.get_action_context()
  if section == 0 then M.show_toggle(id, on) end
  if on and reaper.GetExtState(M.EXT_SECTION, "running") ~= "1" then
    reaper.ShowMessageBox("NIRUX Auto Color is on, but its background part is not running.\n"
      .. "It starts with REAPER from Scripts/__startup.lua: run 'reaper-suite --autocolor' "
      .. "and restart REAPER.", "NIRUX Auto Color", 0)
  end
end

-- "NIRUX - Recolour all tracks now": one pass with one undo point, whether
-- the automatic colouring is on or not. Hand-set colours still stay.
function M.recolor_now()
  local proj = reaper.EnumProjects(-1)
  local rules = M.load_rules(M.read_rules_text())
  if M.pass(proj, rules, true) == 0 then
    -- Nothing to do. Without this REAPER would still add a "ReaScript: Run"
    -- undo point; an empty deferred call is the usual way to avoid that.
    -- Options 1+2 (REAPER 7.03+): a second run within that moment simply
    -- restarts the script instead of asking what to do.
    if reaper.set_action_options then reaper.set_action_options(3) end
    reaper.defer(function() end)
    return 0
  end
  reaper.Undo_BeginBlock2(proj)
  local changed = M.pass(proj, rules)
  reaper.Undo_EndBlock2(proj, "NIRUX: Recolour all tracks", 1)
  return changed
end

return M
