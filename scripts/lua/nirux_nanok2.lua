-- NIRUX nanoKONTROL2: the REAPER side of a KORG nanoKONTROL2 in NIRUX.
--
-- The NIRUX service nirunanok2d owns the box. While REAPER has the focus it
-- forwards the box on MIDI channel 16 through an ALSA sequencer client
-- named "NIRUX nanoKONTROL2" (factory CC numbers, every button press sent as
-- CC 127 then CC 0). reaper-suite binds those messages in reaper-kb.ini:
--
--   faders 1-8 (CC 0-7)     "Track: Set volume for track 0N (MIDI CC/OSC only)"
--   knobs 1-8 (CC 16-23)    "Track: Set pan for track 0N (MIDI CC/OSC only)"
--   S/M/R 1-8, transport,   one small script per button ("NIRUX -
--   track and marker keys   nanoKONTROL2 S1 - Solo track 1.lua" ...) that calls
--                           M.press(cc) here
--
-- Why a script per button: REAPER runs a native action for every CC message
-- of a binding, the release (value 0) included, so 127 + 0 would toggle
-- twice. A script bound in relative mode is not run for value 0, and REAPER
-- runs one script at most once per moment, so each button has its own.
--
-- Feedback (the LEDs): REAPER cannot be given a MIDI output for this without
-- device numbers, so a small loop started with REAPER (Scripts/__startup.lua)
-- writes the state into a file the service reads:
--
--   $XDG_RUNTIME_DIR/nirunanok2/reaper-state
--     v1
--     transport PLAY REC REPEAT
--     track N VOL PAN SOLO MUTE ARM        (N = 1..8, tracks that exist)
--
-- VOL and PAN are the CC values the fader and knob would need for the
-- current volume and pan (checked against REAPER 7.82, see the README).
-- The file is only written when something changed, atomically (NAME.tmp,
-- then rename), and only when the directory exists: the service creates
-- it, this script never does. No service, no writes.
--
-- Installed by reaper-suite into <resource>/Scripts/NIRUX/.
-- Written for Lua 5.1 to 5.4: REAPER runs 5.4, the tests run LuaJIT.

local M = {}

M.EXT_SECTION = "NIRUX_NanoK2"   -- ExtState: running (not persisted)
M.STATE_DIR = "nirunanok2"
M.STATE_FILE = "reaper-state"
M.RETRY_SECONDS = 2              -- after a failed write (no service): wait this long
M.TRACKS = 8

-- The transport, track and marker buttons: CC number -> REAPER command ID
-- (Main section), run with Main_OnCommand. Every ID was checked in REAPER
-- 7.82's action list and run there.
M.BUTTONS = {
  [41] = 1007,    -- PLAY        Transport: Play
  [42] = 1016,    -- STOP        Transport: Stop
  [43] = 40084,   -- REW         Transport: Rewind a little bit
  [44] = 40085,   -- FF          Transport: Fast forward a little bit
  [45] = 1013,    -- REC         Transport: Record
  [46] = 1068,    -- CYCLE       Transport: Toggle repeat
  [58] = 40286,   -- TRACK <     Track: Go to previous track
  [59] = 40285,   -- TRACK >     Track: Go to next track
  [60] = 40157,   -- MARKER SET  Markers: Insert marker at current position
  [61] = 40172,   -- MARKER <    Markers: Go to previous marker/project start
  [62] = 40173,   -- MARKER >    Markers: Go to next marker/project end
}
-- S, M and R 1-8: CC number -> { what, track number }. REAPER's "Track:
-- Toggle solo/mute/record arm for track 0N" actions only work as MIDI
-- shortcuts themselves (run from a script they do nothing), so the script
-- toggles through REAPER's control surface API, the same calls a mixer
-- surface makes (with REAPER's own undo points and solo mode).
M.TRACK_BUTTONS = {}
for n = 1, 8 do
  M.TRACK_BUTTONS[31 + n] = { "solo", n }   -- S1-8
  M.TRACK_BUTTONS[47 + n] = { "mute", n }   -- M1-8
  M.TRACK_BUTTONS[63 + n] = { "arm", n }    -- R1-8
end

-- ---------------------------------------------------------------------------
-- Pure helpers (no REAPER needed; unit-tested)
-- ---------------------------------------------------------------------------

function M.has_bit(n, bit)
  n = math.floor(tonumber(n) or 0)
  return math.floor(n / bit) % 2 == 1
end

local function clamp_cc(x)
  if x ~= x then return 0 end            -- NaN
  if x < 0 then return 0 end
  if x > 127 then return 127 end
  return x
end

local function log10(x)
  return math.log(x) / math.log(10)
end

-- The fader value for a track volume (D_VOL, 1 = 0 dB). REAPER's
-- "Set volume for track 0N (MIDI CC/OSC only)" puts CC value v on the volume
-- slider at v/127 of its travel: slider position (0-1000, DB2SLIDER) =
-- v * 1000 / 127, so v = DB2SLIDER(dB) * 127 / 1000, rounded. `db2slider`
-- is reaper.DB2SLIDER (passed in, so the tests can give their own).
function M.vol_cc(vol, db2slider)
  vol = tonumber(vol) or 0
  if not (vol > 0) or vol == math.huge then return vol == math.huge and 127 or 0 end
  local pos = db2slider(20 * log10(vol))
  return clamp_cc(math.floor((tonumber(pos) or 0) * 127 / 1000 + 0.5))
end

-- The knob value for a pan (D_PAN, -1 left .. 1 right). REAPER's "Set pan
-- for track 0N (MIDI CC/OSC only)" maps v to 2v/127 - 1 and snaps the
-- middle (v 59-68) to centre, so centre is 64 and any other pan p is
-- (p + 1) * 63.5, rounded.
function M.pan_cc(pan)
  pan = tonumber(pan) or 0
  if pan ~= pan or math.abs(pan) < 1e-9 then return 64 end
  return clamp_cc(math.floor((pan + 1) * 63.5 + 0.5))
end

local function b(x) return x and 1 or 0 end

-- The file contents for a snapshot:
--   { play = bool, rec = bool, repeat_on = bool,
--     tracks = { { vol = cc, pan = cc, solo = bool, mute = bool, arm = bool }, ... } }
function M.state_text(s)
  local out = { "v1", string.format("transport %d %d %d", b(s.play), b(s.rec), b(s.repeat_on)) }
  for n, t in ipairs(s.tracks or {}) do
    if n > M.TRACKS then break end
    out[#out + 1] = string.format("track %d %d %d %d %d %d", n, t.vol, t.pan, b(t.solo), b(t.mute), b(t.arm))
  end
  return table.concat(out, "\n") .. "\n"
end

-- GetPlayState(): 1 playing, 2 paused, 4 recording. Paused counts as not
-- playing; recording (also paused) counts as recording.
function M.transport(playstate)
  local playing = M.has_bit(playstate, 1) and not M.has_bit(playstate, 2)
  return playing, M.has_bit(playstate, 4)
end

-- The state file for a runtime directory; nil without one.
function M.state_path(runtime)
  if not runtime or runtime == "" then return nil end
  return runtime .. "/" .. M.STATE_DIR .. "/" .. M.STATE_FILE
end

-- Write TEXT to PATH atomically; true on success. Fails (and creates
-- nothing) when the directory is missing.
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

-- One button. A value of 0 (a release) does nothing; REAPER does not even
-- run the script for it when the binding is relative, as reaper-suite
-- writes it.
function M.press(cc)
  local _, _, _, _, mode, _, val = reaper.get_action_context()
  if mode == 0 and val == 0 then return false end
  local tb = M.TRACK_BUTTONS[cc]
  if tb then
    local tr = reaper.GetTrack(0, tb[2] - 1)
    if not tr then return false end
    if tb[1] == "solo" then
      reaper.CSurf_OnSoloChange(tr, -1)       -- -1 toggles
    elseif tb[1] == "mute" then
      reaper.CSurf_OnMuteChange(tr, -1)
    else
      reaper.CSurf_OnRecArmChange(tr, -1)
    end
    return true
  end
  local cmd = M.BUTTONS[cc]
  if not cmd then return false end
  reaper.Main_OnCommand(cmd, 0)
  return true
end

-- The current state as the file text.
function M.read_state(proj)
  proj = proj or 0
  local playing, recording = M.transport(reaper.GetPlayState())
  local s = { play = playing, rec = recording, repeat_on = reaper.GetSetRepeat(-1) == 1, tracks = {} }
  local n = reaper.CountTracks(proj)
  if n > M.TRACKS then n = M.TRACKS end
  for i = 0, n - 1 do
    local tr = reaper.GetTrack(proj, i)
    if tr then
      s.tracks[#s.tracks + 1] = {
        vol = M.vol_cc(reaper.GetMediaTrackInfo_Value(tr, "D_VOL"), reaper.DB2SLIDER),
        pan = M.pan_cc(reaper.GetMediaTrackInfo_Value(tr, "D_PAN")),
        solo = reaper.GetMediaTrackInfo_Value(tr, "I_SOLO") > 0,
        mute = reaper.GetMediaTrackInfo_Value(tr, "B_MUTE") > 0,
        arm = reaper.GetMediaTrackInfo_Value(tr, "I_RECARM") > 0,
      }
    end
  end
  return M.state_text(s)
end

-- The background loop: build the small state text each deferred call and
-- write it only when it changed. When a write fails (the service is not
-- running, so its directory is missing) nothing is tried again for a
-- couple of seconds.
function M.startup()
  if reaper.GetExtState(M.EXT_SECTION, "running") == "1" then return end
  local path = M.state_path(os.getenv("XDG_RUNTIME_DIR"))
  if not path then return end
  reaper.SetExtState(M.EXT_SECTION, "running", "1", false)
  local written, retry_at = nil, 0

  local function loop()
    local text = M.read_state(0)
    if text ~= written then
      local now = reaper.time_precise()
      if now >= retry_at then
        if M.write_atomic(path, text) then
          written = text
        else
          written, retry_at = nil, now + M.RETRY_SECONDS
        end
      end
    end
    reaper.defer(loop)
  end
  reaper.atexit(function() reaper.DeleteExtState(M.EXT_SECTION, "running", false) end)
  reaper.defer(loop)
end

return M
