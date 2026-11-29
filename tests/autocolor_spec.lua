-- Unit tests for scripts/lua/nirux_autocolor.lua, run by test_autocolor.py
-- with any Lua 5.1+ (lua, luajit, or nvim -l). Prints "ok N" on success.
local here = arg and arg[1] or "."
local M = dofile(here .. "/scripts/lua/nirux_autocolor.lua")
local n = 0
local function check(cond, msg)
  n = n + 1
  if not cond then error("FAIL: " .. msg, 2) end
end

local rules = M.parse_rules(M.DEFAULT_RULES)
local function m(name) local r = M.match(name, rules); return r and r.prefix end

-- prefix matching
check(m("D: Snare") == "D", "D: Snare")
check(m("D Tom") == "D", "D Tom")
check(m("D-hihat") == "D", "D-hihat")
check(m("d: kick") == "D", "lower case")
check(m("  D: Kick") == "D", "leading space")
check(m("D:Kick") == "D", "no space after colon")
check(m("Drone") == nil, "Drone")
check(m("Delay") == nil, "Delay")
check(m("D") == nil, "bare letter")
check(m("") == nil, "empty")
check(m("FX: Delay") == "FX", "FX: Delay")
check(m("fx-Rev") == "FX", "fx-Rev")
check(m("F: Return") == "F", "F: Return")
check(m("Fuzz") == nil, "Fuzz")
check(m("G - Riff") == "G", "G - Riff")
check(m("K: Rhodes") == "K", "K")
check(m("V\tLead") == "V", "tab")

-- rules parsing
local r = M.parse_rules("# comment\n; also\n[section]\nx = #112233 Ex\nY,Z=#AABBCC\nbad = red\nW = #12345 short\n")
check(#r == 3, "three rules, got " .. #r)
check(r[1].prefix == "X" and r[1].r == 0x11 and r[1].g == 0x22 and r[1].b == 0x33 and r[1].group == "Ex", "X rule")
check(r[2].prefix == "Y" and r[2].group == "Y" and r[3].prefix == "Z", "Y,Z rule")
check(M.parse_rules("") and #M.parse_rules("") == 0, "empty rules")
check(rules[1].prefix == "FX", "longest prefix first")
local fx, f = M.match("FX: a", rules), M.match("F: a", rules)
check(fx.group == f.group, "F and FX share a group")

-- shades
local br, bg, bb = 0xC4, 0x9A, 0x3C
local r0, g0, b0 = M.shade(br, bg, bb, 0)
check(r0 == br and g0 == bg and b0 == bb, "first shade is the base")
local seen = {}
for i = 0, #M.SHADE_STEPS - 1 do
  local sr, sg, sb = M.shade(br, bg, bb, i)
  local key = sr .. "," .. sg .. "," .. sb
  check(not seen[key], "shade " .. i .. " distinct")
  seen[key] = true
  check(sr >= 0 and sr <= 255 and sg >= 0 and sg <= 255 and sb >= 0 and sb <= 255, "byte range")
  check(sr >= sb, "hue kept (warm stays warm) " .. i)
end
local a1, a2, a3 = M.shade(br, bg, bb, 3)
local c1, c2, c3 = M.shade(br, bg, bb, 3 + #M.SHADE_STEPS)
check(a1 == c1 and a2 == c2 and a3 == c3, "shades repeat after the step list")
local l1 = select(1, M.shade(br, bg, bb, 1))
check(l1 > br, "step 1 is lighter")

-- plan: groups, order, folders
local tracks = {
  { name = "D: Drums" },             -- 1 folder
  { name = "Kick", parent = 1 },     -- 2 inherits D
  { name = "S: Pad", parent = 1 },   -- 3 own prefix wins
  { name = "Room", parent = 1 },     -- 4 inherits D
  { name = "Sub", parent = 4 },      -- 5 nearest prefixed ancestor (via 4 -> 1)
  { name = "Drone" },                -- 6 nothing
  { name = "Bus" },                  -- 7 plain folder
  { name = "Child", parent = 7 },    -- 8 nothing
  { name = "D Snare" },              -- 9 D again
}
local plan = M.plan(tracks, rules)
check(plan[1].group == "Drums" and plan[2].group == "Drums", "folder and child")
check(plan[3].group == "Synths", "own prefix inside a folder")
check(plan[4].group == "Drums" and plan[5].group == "Drums", "nested inheritance")
check(plan[6] == false and plan[7] == false and plan[8] == false, "no group")
local s0 = { M.shade(0xC4, 0x9A, 0x3C, 0) }
local s1 = { M.shade(0xC4, 0x9A, 0x3C, 1) }
local s4 = { M.shade(0xC4, 0x9A, 0x3C, 4) }
check(plan[1].r == s0[1] and plan[1].g == s0[2], "first in group gets base")
check(plan[2].r == s1[1] and plan[2].b == s1[3], "second gets shade 1")
check(plan[9].r == s4[1] and plan[9].g == s4[2], "fifth D track gets shade 4")

-- ownership
local FLAG = M.CUSTOM_FLAG
local ours = FLAG + 0x3C9AC4
local other = FLAG + 0x123456
local newc = FLAG + 0x404040
local c, e = M.decide(0, nil, ours)
check(c == ours and e == string.format("%d", ours), "uncoloured track gets colour")
c, e = M.decide(ours, ours, ours)
check(c == nil and e == nil, "already ours: nothing")
c, e = M.decide(ours, ours, newc)
check(c == newc and e == string.format("%d", newc), "rename recolours")
c, e = M.decide(other, nil, ours)
check(c == nil and e == nil, "hand-set colour stays")
c, e = M.decide(other, ours, newc)
check(c == nil and e == "", "user recoloured ours: leave and forget")
c, e = M.decide(ours, ours, nil)
check(c == 0 and e == "", "prefix removed: colour taken back")
c, e = M.decide(other, ours, nil)
check(c == nil and e == "", "prefix removed, hand colour stays")
c, e = M.decide(0, nil, nil)
check(c == nil and e == nil, "nothing to do")
c, e = M.decide(0, ours, nil)
check(c == nil and e == "", "stale ext cleared")

print("ok " .. n)
