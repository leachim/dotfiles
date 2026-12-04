hs.autoLaunch(true)

-- alt+space: dismiss notifications. Stacks get "Clear All", single alerts "Close".
local function closeNotifications()
  local nc = hs.application.get("com.apple.notificationcenterui")
  if not nc then return end
  local app = hs.axuielement.applicationElement(nc)
  local closed = 0

  local function press(elem, wanted)
    for _, name in ipairs(elem:actionNames() or {}) do
      if elem:actionDescription(name) == wanted then
        elem:performAction(name)
        closed = closed + 1
        return true
      end
    end
    return false
  end

  local function visit(elem)
    local subrole = elem:attributeValue("AXSubrole")
    if subrole == "AXNotificationCenterAlertStack" or subrole == "AXNotificationCenterAlert" then
      if press(elem, "Clear All") or press(elem, "Close") then return end
    end
    for _, child in ipairs(elem:attributeValue("AXChildren") or {}) do visit(child) end
  end

  -- Closing one notification can reveal the next, so repeat until a pass closes nothing.
  for _ = 1, 10 do
    local before = closed
    for _, win in ipairs(app:attributeValue("AXWindows") or {}) do visit(win) end
    if closed == before then break end
    hs.timer.usleep(300000)
  end
end

hs.hotkey.bind({"alt"}, "space", closeNotifications)

-- right option+<digit>: jump to a window. Left option is left alone. An entry with a title focuses the first window (most
-- recently used first) whose title contains it, ignoring case; an entry with only an
-- app focuses that app, launching it if needed.
local targets = {
  ["1"] = {app = "Ghostty", title = "clariden"},
  ["2"] = {app = "Ghostty", title = "daint"},
  ["3"] = {app = "Safari"},
  ["4"] = {title = "overleaf"},
  ["5"] = {app = "Ghostty", title = "darwin"},
  ["6"] = {app = "Google Chrome"},
  ["8"] = {app = "Mail"},
  ["9"] = {app = "Notes"},
}

local windowFilter = hs.window.filter.new{"Ghostty", "Safari", "Google Chrome"}

local function focusTarget(t)
  if not t.title then
    hs.application.launchOrFocus(t.app)
    return
  end
  for _, w in ipairs(windowFilter:getWindows()) do
    local app = w:application()
    if (not t.app or (app and app:name() == t.app))
       and (w:title() or ""):lower():find(t.title, 1, true) then
      w:focus()
      return
    end
  end
  hs.alert.show("No window: " .. (t.app and t.app .. " " or "") .. t.title)
end

local targetsByKeyCode = {}
for key, t in pairs(targets) do targetsByKeyCode[hs.keycodes.map[key]] = t end

-- hs.hotkey cannot tell the two option keys apart, so match on the raw device flags.
-- Global so the tap is not garbage collected.
local masks = hs.eventtap.event.rawFlagMasks
windowHotkeyTap = hs.eventtap.new({hs.eventtap.event.types.keyDown}, function(event)
  local t = targetsByKeyCode[event:getKeyCode()]
  if not t or not event:getFlags():containExactly({"alt"}) then return false end
  local raw = event:rawFlags()
  if raw & masks.deviceRightAlternate == 0 or raw & masks.deviceLeftAlternate ~= 0 then
    return false
  end
  focusTarget(t)
  return true
end):start()
