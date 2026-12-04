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

-- alt+<digit>: jump to a window. `tab` selects the Ghostty tab whose name contains it,
-- `title` focuses the first browser window whose title contains it (both ignore case),
-- and `app` alone focuses that app, launching it if needed.
local targets = {
  ["1"] = {tab = "clariden"},
  ["2"] = {tab = "daint"},
  ["3"] = {app = "Safari"},
  ["4"] = {title = "overleaf"},
  ["5"] = {tab = "darwin"},
  ["6"] = {app = "Google Chrome"},
  ["8"] = {app = "Mail"},
  ["9"] = {app = "Notes"},
}

local browserWindows = hs.window.filter.new{"Safari", "Google Chrome"}

-- Ghostty's AppleScript interface lists tabs in every window, including fullscreen
-- ones on other desktops, which the accessibility API does not.
local function focusGhosttyTab(name)
  local ok, found = hs.osascript.applescript(string.format([[
    tell application "Ghostty"
      repeat with w in windows
        repeat with t in tabs of w
          if name of t contains "%s" then
            select tab t
            activate window w
            activate
            return true
          end if
        end repeat
      end repeat
    end tell
    return false
  ]], name))
  return ok and found
end

local function focusBrowserWindow(title)
  for _, w in ipairs(browserWindows:getWindows()) do
    if (w:title() or ""):lower():find(title, 1, true) then
      w:focus()
      return true
    end
  end
  return false
end

local function focusTarget(t)
  if t.tab then
    if not focusGhosttyTab(t.tab) then hs.alert.show("No Ghostty tab: " .. t.tab) end
  elseif t.title then
    if not focusBrowserWindow(t.title) then hs.alert.show("No window: " .. t.title) end
  else
    hs.application.launchOrFocus(t.app)
  end
end

for key, t in pairs(targets) do
  hs.hotkey.bind({"alt"}, key, function() focusTarget(t) end)
end
