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
-- `url` selects the Safari or Chrome tab whose URL contains it (both ignore case),
-- and `app` alone focuses that app, launching it if needed.
local targets = {
  ["1"] = {tab = "clariden"},
  ["2"] = {tab = "daint"},
  ["3"] = {app = "Safari"},
  ["4"] = {url = "overleaf.com"},
  ["5"] = {tab = "darwin"},
  ["6"] = {app = "Google Chrome"},
  ["8"] = {app = "Mail"},
  ["9"] = {app = "Notes"},
}

-- The apps' AppleScript interfaces list tabs in every window, including fullscreen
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

local selectTab = {
  ["Safari"] = "set current tab of w to t",
  ["Google Chrome"] = "set active tab index of w to i",
}

local function focusBrowserTab(url)
  for app, select in pairs(selectTab) do
    if hs.application.get(app) then
      local ok, found = hs.osascript.applescript(string.format([[
        tell application "%s"
          repeat with w in windows
            set i to 0
            repeat with t in tabs of w
              set i to i + 1
              try
                if URL of t contains "%s" then
                  %s
                  set index of w to 1
                  activate
                  return true
                end if
              end try
            end repeat
          end repeat
        end tell
        return false
      ]], app, url, select))
      if ok and found then return true end
    end
  end
  return false
end

local function focusTarget(t)
  if t.tab then
    if not focusGhosttyTab(t.tab) then hs.alert.show("No Ghostty tab: " .. t.tab) end
  elseif t.url then
    if not focusBrowserTab(t.url) then hs.alert.show("No browser tab: " .. t.url) end
  else
    hs.application.launchOrFocus(t.app)
  end
end

for key, t in pairs(targets) do
  hs.hotkey.bind({"alt"}, key, function() focusTarget(t) end)
end
