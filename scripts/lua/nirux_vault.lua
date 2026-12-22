-- NIRUX: NIRUVAULT in REAPER (reaper-suite). Started from
-- Scripts/__startup.lua; 'reaper-suite --vault off' takes it out.
--
-- NIRUVAULT keeps DAW projects the same on several computers. This script
-- tells it what REAPER does with them:
--
-- * a project is opened (a new path in a project tab): `niruvault open`
--   in the background. The answer comes back as a file; if the vault
--   fetched a newer version and the project is unchanged here, the project
--   is opened again so REAPER shows the newest. "Open on HOST since ..."
--   and conflicts are shown as a desktop notification (never a dialog).
-- * a project is saved (its dirty flag goes from changed to clean):
--   `niruvault saved`, so it is sent after a short quiet time.
-- * a project tab is closed or REAPER quits: `niruvault close`.
--
-- It looks twice a second at the open tabs and does nothing else. Without
-- the niruvault program it stops at once.

local M = {}

M.INTERVAL = 0.5     -- seconds between looks at the project tabs
M.OPEN_WAIT = 60     -- how long `open` may wait for the vault

-- A shell word.
function M.quote(s)
  local q = s:gsub("'", "'\\''")
  return "'" .. q .. "'"
end

local function split_path(p)
  local out = {}
  for d in string.gmatch(p or "", "[^:]+") do out[#out + 1] = d end
  return out
end

local function readable(p)
  local f = io.open(p, "r")
  if f then f:close() return true end
  return false
end

-- A program on the PATH (or in ~/.local/bin), or nil.
function M.which(name, path, home, exists)
  exists = exists or readable
  local cands = {}
  for _, d in ipairs(split_path(path)) do cands[#cands + 1] = d .. "/" .. name end
  if home and home ~= "" then cands[#cands + 1] = home .. "/.local/bin/" .. name end
  for _, c in ipairs(cands) do
    if exists(c) then return c end
  end
  return nil
end

-- The vault's JSON answer, read with patterns (the fields are flat).
function M.parse(text)
  if not text then return nil end
  local action = text:match('"action"%s*:%s*"([%w%-]+)"')
  if not action then return nil end
  local a = { action = action }
  local lock = text:match('"locked_by"%s*:%s*(%b{})')
  if lock then
    a.host = lock:match('"host"%s*:%s*"(.-)"')
    a.app = lock:match('"app"%s*:%s*"(.-)"') or ""
    a.since = tonumber(lock:match('"since"%s*:%s*(%-?%d+)') or "0")
  end
  return a
end

-- "19:10" today, else "2026-12-22 19:10".
function M.clock(t, now)
  now = now or os.time()
  if os.date("%Y-%m-%d", t) == os.date("%Y-%m-%d", now) then
    return os.date("%H:%M", t)
  end
  return os.date("%Y-%m-%d %H:%M", t)
end

local APPS = { nirudaw = "NIRUDAW", reaper = "REAPER" }

-- What to show for an answer: text, and whether it is a warning.
function M.text(a, now)
  if a.host and a.host ~= "" then
    local app = (a.app ~= "" and a.app ~= "daw") and (" in " .. (APPS[a.app] or a.app)) or ""
    return "Open on " .. a.host .. app .. " since " .. M.clock(a.since or 0, now), true
  end
  if a.action == "pulled" then return "Fetched the newest version from NIRUVAULT", false end
  if a.action == "conflict" then return "Changed here and elsewhere: both kept, choose in NIRUVAULT", true end
  if a.action == "offline" then return "NIRUVAULT is not reachable: this is the copy on this computer", false end
  if a.action == "busy" then return "NIRUVAULT is still busy: this is the copy on this computer", true end
  return nil
end

-- The project's name for a notification: the .RPP without folder and ending.
function M.title(path)
  local name = path:match("([^/]+)$") or path
  return (name:gsub("%.[Rr][Pp][Pp]$", ""))
end

local W = {}
W.__index = W

-- r: the reaper table (or a fake), env: {prog, notify, tmp, exec(cmd), now()}
function M.new(r, env)
  local w = setmetatable({ r = r, env = env, open = {}, dirty = {}, pending = {}, last = -1e9, n = 0 }, W)
  return w
end

-- Run a shell script in the background (never waits).
function W:spawn(script)
  self.n = self.n + 1
  local file = string.format("%s/run-%d-%d.sh", self.env.tmp, os.time(), self.n)
  local f = io.open(file, "w")
  if not f then return false end
  f:write(script, "\nrm -f ", M.quote(file), "\n")
  f:close()
  self.env.exec("/bin/sh " .. file)
  return true
end

function W:call(what, path)
  self:spawn(M.quote(self.env.prog) .. " " .. what .. " " .. M.quote(path) .. " --app reaper >/dev/null 2>&1")
end

function W:call_open(path)
  self.n = self.n + 1
  local ans = string.format("%s/answer-%d-%d.json", self.env.tmp, os.time(), self.n)
  self:spawn(M.quote(self.env.prog) .. " open " .. M.quote(path) .. " --app reaper --json --wait "
    .. M.OPEN_WAIT .. " > " .. M.quote(ans .. ".part") .. " 2>/dev/null; mv "
    .. M.quote(ans .. ".part") .. " " .. M.quote(ans))
  self.pending[path] = ans
end

function W:say(path, text, warn)
  if self.env.notify then
    self:spawn(M.quote(self.env.notify) .. " -a NIRUVAULT" .. (warn and " -u critical" or "") .. " "
      .. M.quote("REAPER: " .. M.title(path)) .. " " .. M.quote(text) .. " >/dev/null 2>&1")
  elseif self.r.ShowConsoleMsg then
    self.r.ShowConsoleMsg("NIRUVAULT: " .. M.title(path) .. ": " .. text .. "\n")
  end
end

function W:answer(path, text)
  local a = M.parse(text)
  if not a then return end
  local msg, warn = M.text(a, self.env.now and self.env.now() or nil)
  if a.action == "pulled" then
    local cur, cfn = self.r.EnumProjects(-1)
    local playing = self.r.GetPlayState and self.r.GetPlayState() ~= 0
    if cfn == path and self.r.IsProjectDirty(cur) == 0 and not playing then
      -- Just opened, unchanged and silent: show the version the vault fetched.
      self.r.Main_openProject("noprompt:" .. path)
      self.dirty[path] = false
    else
      msg, warn = "NIRUVAULT fetched a newer version: open the project again to load it", true
    end
  end
  if msg then self:say(path, msg, warn) end
end

-- One look: answers that arrived, projects opened, saved and closed.
function W:step(now)
  if now - self.last < M.INTERVAL then return end
  self.last = now
  for path, file in pairs(self.pending) do
    local f = io.open(file, "r")
    if f then
      local text = f:read("*a")
      f:close()
      os.remove(file)
      self.pending[path] = nil
      self:answer(path, text)
    end
  end
  local seen = {}
  local i = 0
  while true do
    local proj, fn = self.r.EnumProjects(i)
    if not proj then break end
    if fn and fn ~= "" then
      seen[fn] = true
      local dirty = self.r.IsProjectDirty(proj) ~= 0
      if not self.open[fn] then
        self.open[fn] = true
        self.dirty[fn] = dirty
        self:call_open(fn)
      else
        if self.dirty[fn] and not dirty then self:call("saved", fn) end
        self.dirty[fn] = dirty
      end
    end
    i = i + 1
  end
  for fn in pairs(self.open) do
    if not seen[fn] then
      self.open[fn] = nil
      self.dirty[fn] = nil
      self.pending[fn] = nil
      self:call("close", fn)
    end
  end
end

function W:close_all()
  for fn in pairs(self.open) do self:call("close", fn) end
  self.open = {}
end

-- In REAPER: find the program, then look at the tabs while REAPER runs.
function M.startup()
  local r = reaper
  local home = os.getenv("HOME") or ""
  local prog = M.which("niruvault", os.getenv("PATH"), home)
  if not prog then return end
  local tmp = (os.getenv("XDG_RUNTIME_DIR") or "/tmp") .. "/niruvault-reaper"
  os.execute("mkdir -p " .. M.quote(tmp))
  local function exec(cmd)
    if r.ExecProcess then
      r.ExecProcess(cmd, -1)
    else
      os.execute(cmd .. " &")
    end
  end
  local w = M.new(r, { prog = prog, notify = M.which("notify-send", os.getenv("PATH"), nil), tmp = tmp, exec = exec })
  local function loop()
    w:step(r.time_precise())
    r.defer(loop)
  end
  r.atexit(function() w:close_all() end)
  loop()
  return w
end

return M
