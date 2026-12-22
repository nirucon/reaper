-- Unit tests for scripts/lua/nirux_vault.lua, run by test_autocolor_lua.py
-- with any Lua 5.1+ (lua, luajit, or nvim -l). Prints "ok N" on success.
-- A fake `reaper` table with project tabs drives the look by hand; the
-- background commands are collected instead of run.
local here = arg and arg[1] or "."
local M = dofile(here .. "/scripts/lua/nirux_vault.lua")
local n = 0
local function check(cond, msg)
  n = n + 1
  if not cond then error("FAIL: " .. msg, 2) end
end

-- Words for the shell.
check(M.quote("a b") == "'a b'", "spaces quoted")
check(M.quote("it's") == "'it'\\''s'", "a single quote survives")

-- Finding the program.
local have = { ["/opt/x/niruvault"] = true, ["/home/u/.local/bin/notify-send"] = true }
local function exists(p) return have[p] == true end
check(M.which("niruvault", "/usr/bin:/opt/x", "/home/u", exists) == "/opt/x/niruvault", "found on the PATH")
check(M.which("notify-send", "/usr/bin", "/home/u", exists) == "/home/u/.local/bin/notify-send", "found in ~/.local/bin")
check(M.which("nothing", "/usr/bin", "/home/u", exists) == nil, "not there")

-- Answers.
local a = M.parse('{"ok":true,"project":"reaper/TFO","action":"newest","locked_by":{"host":"niruxwork","app":"nirudaw","since":1766426400,"expires":1766470000},"message":"open on niruxwork"}')
check(a.action == "newest" and a.host == "niruxwork" and a.app == "nirudaw" and a.since == 1766426400, "lock parsed")
local t, warn = M.text(a, 1766426400 + 60)
check(t == "Open on niruxwork in NIRUDAW since " .. os.date("%H:%M", 1766426400) and warn, "lock text: " .. tostring(t))
check(M.text({ action = "pulled" }) == "Fetched the newest version from NIRUVAULT", "pulled text")
check(select(2, M.text({ action = "conflict" })) == true, "conflict warns")
check(M.text({ action = "newest" }) == nil and M.text({ action = "no-agent" }) == nil, "quiet answers")
check(M.parse("garbage") == nil and M.parse(nil) == nil, "garbage")
check(M.title("/home/u/Music/Reaper-projects/TFO 2027/TFO 2027.RPP") == "TFO 2027", "title")

-- The look over the tabs, with a fake REAPER.
local tmp = os.getenv("TMPDIR") or "/tmp"
tmp = tmp .. "/nirux-vault-spec-" .. tostring(os.time()) .. "-" .. tostring(math.random(1000000))
os.execute("mkdir -p '" .. tmp .. "'")
local tabs = {}
local opened = {}
local fake = {
  EnumProjects = function(i)
    if i == -1 then
      local t1 = tabs[1]
      if t1 then return t1, t1.path end
      return nil
    end
    local t1 = tabs[i + 1]
    if t1 then return t1, t1.path end
    return nil
  end,
  IsProjectDirty = function(p) return p.dirty and 1 or 0 end,
  Main_openProject = function(name) opened[#opened + 1] = name end,
  ShowConsoleMsg = function() end,
}
local runs = {}
local w = M.new(fake, { prog = "/opt/x/niruvault", notify = "/usr/bin/notify-send", tmp = tmp,
  exec = function(cmd) runs[#runs + 1] = cmd end, now = function() return 1766426400 + 60 end })
local function scripts()
  -- What the background scripts would run (their first line).
  local out = {}
  for _, cmd in ipairs(runs) do
    local f = io.open(cmd:match("^/bin/sh (.*)$"), "r")
    out[#out + 1] = f:read("*l")
    f:close()
  end
  runs = {}
  return out
end
local P = "/home/u/Music/Reaper-projects/TFO 2027/TFO 2027.RPP"
local Q = "/home/u/Music/Reaper-projects/Other/Other.RPP"

-- An unsaved new project (no path): nothing.
tabs = { { path = "" } }
w:step(0)
check(#runs == 0, "an unsaved project is not asked about")

-- Opened: one `open` in the background, nothing more on the next looks.
tabs = { { path = P, dirty = false } }
w:step(1)
local s = scripts()
check(#s == 1 and s[1]:find("'/opt/x/niruvault' open '" .. P .. "' --app reaper --json --wait 60", 1, true), "open: " .. tostring(s[1]))
w:step(1.1)
check(#runs == 0, "the interval is kept")
w:step(2)
check(#runs == 0, "asked once")

-- The answer: pulled and locked elsewhere -> opened again, a warning.
local ans = w.pending[P]
check(ans ~= nil, "an answer is awaited")
local f = io.open(ans, "w")
f:write('{"ok":true,"action":"pulled","locked_by":{"host":"niruxwork","app":"reaper","since":1766426400,"expires":1}}\n')
f:close()
w:step(3)
check(opened[1] == "noprompt:" .. P, "the fetched version is opened")
s = scripts()
check(#s == 1 and s[1]:find("notify-send' -a NIRUVAULT -u critical 'REAPER: TFO 2027' 'Open on niruxwork in REAPER since", 1, true), "lock warning: " .. tostring(s[1]))
check(w.pending[P] == nil, "answer consumed")

-- Edited and saved: `saved` once.
tabs[1].dirty = true
w:step(4)
check(#runs == 0, "editing says nothing")
tabs[1].dirty = false
w:step(5)
s = scripts()
check(#s == 1 and s[1]:find("saved '" .. P .. "' --app reaper", 1, true), "saved: " .. tostring(s[1]))

-- A second tab, then the first closed: open the new, close the old.
tabs = { { path = P }, { path = Q, dirty = true } }
w:step(6)
s = scripts()
check(#s == 1 and s[1]:find("open '" .. Q .. "'", 1, true), "second tab opened")
-- A pulled answer for a changed project: not reopened, told instead.
f = io.open(w.pending[Q], "w")
f:write('{"ok":true,"action":"pulled"}')
f:close()
tabs = { { path = Q, dirty = true } }
local before = #opened
w:step(7)
check(#opened == before, "a changed project is never reopened")
s = scripts()
local joined = table.concat(s, "\n")
check(joined:find("close '" .. P .. "'", 1, true), "closed tab: " .. joined)
check(joined:find("open the project again", 1, true), "told to reopen: " .. joined)

-- REAPER quits: everything open is closed.
w:close_all()
s = scripts()
check(#s == 1 and s[1]:find("close '" .. Q .. "'", 1, true), "close at exit")

os.execute("rm -rf '" .. tmp .. "'")
print("ok " .. n)
