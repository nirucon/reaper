-- NIRUX status lamp: tells NIRUX whether REAPER is recording or has a track
-- armed, so a Keychron keyboard can show a recording lamp (`nirux keyboard`).
--
-- Installed by reaper-suite into <resource>/Scripts/NIRUX/ and started with
-- REAPER from Scripts/__startup.lua, next to NIRUX Auto Color. It writes one
-- tiny file, and only when the state changes:
--
--   $XDG_RUNTIME_DIR/nirux-reaper-<uid>.state   (or /tmp/... without it)
--   "recording <pid>", "armed <pid>" or "idle <pid>"
--
-- The file is replaced atomically (written next to it, then renamed). When
-- REAPER exits it writes "idle"; after a crash NIRUX sees that the process
-- is gone. Nothing is ever written into a project or into reaper.ini.
--
-- Written for Lua 5.1 to 5.4: REAPER runs 5.4, the tests run LuaJIT.

local M = {}

M.EXT_SECTION = "NIRUX_Status"  -- ExtState: running (not persisted)
M.ARMED_EVERY = 0.3             -- seconds between looks at the armed tracks
M.REC_BIT = 4                   -- GetPlayState(): 1 playing, 2 paused, 4 recording

-- ---------------------------------------------------------------------------
-- Pure helpers (no REAPER needed; unit-tested)
-- ---------------------------------------------------------------------------

-- Is BIT (a power of two) set in N? Lua 5.1 has no bitwise operators.
function M.has_bit(n, bit)
  n = math.floor(tonumber(n) or 0)
  return math.floor(n / bit) % 2 == 1
end

function M.state_from(playstate, armed)
  if M.has_bit(playstate, M.REC_BIT) then return "recording" end
  if armed then return "armed" end
  return "idle"
end

-- The state file for a runtime directory (may be nil or "") and a uid.
function M.state_path(runtime, uid)
  local dir = (runtime and runtime ~= "") and runtime or "/tmp"
  return dir .. "/nirux-reaper-" .. tostring(uid) .. ".state"
end

-- The first number on the "Uid:" line of /proc/self/status text.
function M.uid_from_status(text)
  return tonumber((text or ""):match("\nUid:%s*(%d+)") or (text or ""):match("^Uid:%s*(%d+)"))
end

-- The pid, the first field of /proc/self/stat text.
function M.pid_from_stat(text)
  return tonumber((text or ""):match("^(%d+)"))
end

local function slurp(path)
  local f = io.open(path, "r")
  if not f then return nil end
  local text = f:read("*a")
  f:close()
  return text
end

-- Write TEXT to PATH atomically; true on success.
function M.write_atomic(path, text)
  local tmp = path .. ".tmp"
  local f = io.open(tmp, "w")
  if not f then return false end
  local ok = f:write(text)
  f:close()
  if not ok then
    os.remove(tmp)
    return false
  end
  local renamed = os.rename(tmp, path)
  if not renamed then os.remove(tmp) end
  return renamed and true or false
end

-- ---------------------------------------------------------------------------
-- REAPER part
-- ---------------------------------------------------------------------------

function M.any_armed(proj)
  local n = reaper.CountTracks(proj)
  for i = 0, n - 1 do
    local tr = reaper.GetTrack(proj, i)
    if tr and reaper.GetMediaTrackInfo_Value(tr, "I_RECARM") >= 1 then return true end
  end
  return false
end

-- The background loop: one GetPlayState() per deferred call, the armed tracks
-- a few times a second, and a write only when the state changes.
function M.startup()
  if reaper.GetExtState(M.EXT_SECTION, "running") == "1" then return end
  local uid = M.uid_from_status(slurp("/proc/self/status"))
  local pid = M.pid_from_stat(slurp("/proc/self/stat"))
  if not uid or not pid then return end  -- not Linux: nothing to tell
  reaper.SetExtState(M.EXT_SECTION, "running", "1", false)
  local path = M.state_path(os.getenv("XDG_RUNTIME_DIR"), uid)
  local last, armed, next_armed = nil, false, 0

  local function put(state)
    if state ~= last then
      -- A failed write is not retried 30 times a second; the next change
      -- tries again.
      M.write_atomic(path, state .. " " .. pid .. "\n")
      last = state
    end
  end

  local function loop()
    local ps = reaper.GetPlayState()
    if not M.has_bit(ps, M.REC_BIT) then
      local now = reaper.time_precise()
      if now >= next_armed then
        next_armed = now + M.ARMED_EVERY
        armed = M.any_armed(0)
      end
    end
    put(M.state_from(ps, armed))
    reaper.defer(loop)
  end
  reaper.atexit(function()
    reaper.DeleteExtState(M.EXT_SECTION, "running", false)
    M.write_atomic(path, "idle " .. pid .. "\n")
  end)
  reaper.defer(loop)
end

return M
