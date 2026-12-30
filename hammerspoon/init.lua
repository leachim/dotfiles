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
-- ignoring case; `app` focuses that app, launching it if needed.
local targets = {
  ["1"] = {tab = "clariden"},
  ["2"] = {tab = "daint"},
  ["3"] = {app = "Safari"},
  ["4"] = {app = "Overleaf"},
  ["5"] = {app = "Zotero"},
  ["6"] = {tab = "darwin"},
  ["7"] = {app = "Google Chrome"},
  ["8"] = {app = "Mail"},
  ["9"] = {app = "Notes"},
}

-- Ghostty's AppleScript interface lists tabs in every window, including fullscreen
-- ones on other desktops, which the accessibility API does not. Windows are
-- addressed by id because their positions are front to back and change as soon as one
-- is raised. The window is activated before the tab is selected because raising a
-- background tab can open it on the current desktop. The plain `activate` is needed
-- when another app is in front: macOS can refuse Ghostty activating itself.
-- Returns false if no tab matches; a script error is shown here.
local function focusGhosttyTab(name)
  local ok, found, err = hs.osascript.applescript(string.format([[
    tell application "Ghostty"
      repeat with windowID in (get id of every window)
        set w to window id (contents of windowID)
        repeat with t in tabs of w
          if name of t contains "%s" then
            activate window w
            activate
            if not (selected of t) then select tab t
            return true
          end if
        end repeat
      end repeat
    end tell
    return false
  ]], name))
  if not ok then
    hs.alert.show("Ghostty script failed: " .. hs.inspect(err), 8)
    return true
  end
  return found
end

local function focusTarget(t)
  if t.tab then
    if not focusGhosttyTab(t.tab) then hs.alert.show("No Ghostty tab: " .. t.tab) end
  else
    hs.application.launchOrFocus(t.app)
  end
end

for key, t in pairs(targets) do
  hs.hotkey.bind({"alt"}, key, function() focusTarget(t) end)
end

-- ctrl+alt+cmd+S: save the window layout of the current screen (the one with the
-- focused window) under a name; ctrl+alt+cmd+L: pick a saved layout and restore it
-- onto the current screen. Layouts are in ~/.hammerspoon/layouts/<name>.json. Each
-- window is saved with its app and title, and either its desktop and frame or, if it
-- is fullscreen, the desktop its fullscreen space follows and its position after it.
-- Windows shown on all desktops are not saved.
-- Restoring launches missing apps, adds desktops until there are enough, then visits
-- each desktop in turn:
--   - windows of the right app already on that desktop (same title first) are reused
--     and placed; the rest are opened with the app's "New Window" menu item, empty,
--     without documents, tabs or shells;
--   - fullscreen windows already following that desktop are reused; missing ones are
--     opened on the desktop and made fullscreen. If any were opened or the order is
--     wrong, the group leaves fullscreen and re-enters it last-first, since macOS puts
--     each new fullscreen space directly after the window's desktop.
-- Windows are never moved between desktops: a window in the wrong place stays there.
local layoutDir = hs.configdir .. "/layouts"
local allSpacesWindows = hs.window.filter.new():setCurrentSpace(nil)

local function pause(seconds)
  if coroutine.isyieldable() then coroutine.applicationYield(seconds) else hs.timer.usleep(seconds * 1e6) end
end

-- Standard windows on all desktops, fullscreen ones included, as far as macOS lists them.
local function layoutWindows()
  local seen, list = {}, {}
  for _, src in ipairs({hs.window.allWindows(), allSpacesWindows:getWindows()}) do
    for _, w in ipairs(src) do
      local id = w:id()
      if id and not seen[id] and w:isStandard() and w:application() then
        seen[id] = true
        list[#list + 1] = w
      end
    end
  end
  return list
end

local function appKey(w)
  local app = w:application()
  return app and (app:bundleID() or app:name())
end

-- The screen's ordinary desktops in order; fullscreen apps' spaces are left out.
local function userSpaces(scr)
  local list = {}
  for _, id in ipairs(hs.spaces.spacesForScreen(scr) or {}) do
    if hs.spaces.spaceType(id) == "user" then list[#list + 1] = id end
  end
  return list
end

-- The window's space, or nil if it is on several or none.
local function onlySpace(w)
  local ok, ids = pcall(hs.spaces.windowSpaces, w)
  if ok and type(ids) == "table" and #ids == 1 then return ids[1] end
end

-- Position of the window's space among all the screen's spaces, and the number of the
-- last ordinary desktop at or before it; nil if it is on no single space there.
local function spacePosition(w, scr)
  local space = onlySpace(w)
  local desktops = 0
  for i, id in ipairs(hs.spaces.spacesForScreen(scr) or {}) do
    if hs.spaces.spaceType(id) == "user" then desktops = desktops + 1 end
    if id == space then return i, desktops end
  end
end

local function saveLayout()
  local button, name = hs.dialog.textPrompt("Save window layout", "Layout name:", "default", "Save", "Cancel")
  name = (name or ""):gsub("[^%w%-_ ]", ""):gsub("^%s+", ""):gsub("%s+$", "")
  if button ~= "Save" or name == "" then return end
  local scr = hs.screen.mainScreen()
  local sf, uuid = scr:frame(), scr:getUUID()

  local entries, skipped = {}, 0
  for _, w in ipairs(layoutWindows()) do
    local app, ws = w:application(), w:screen()
    if ws and ws:getUUID() == uuid and not w:isMinimized() then
      local slot, desktop = spacePosition(w, scr)
      if slot then
        local f = w:frame()
        entries[#entries + 1] = {
          app = app:name(), bundleID = app:bundleID(), title = w:title(),
          desktop = math.max(desktop, 1), fullscreen = w:isFullScreen(), slot = slot,
          frame = {x = f.x - sf.x, y = f.y - sf.y, w = f.w, h = f.h},
        }
      else
        skipped = skipped + 1
      end
    end
  end
  table.sort(entries, function(a, b) return a.slot < b.slot end)
  hs.fs.mkdir(layoutDir)
  hs.json.write(entries, layoutDir .. "/" .. name .. ".json", true, true)
  local msg = string.format("Saved layout %q: %d windows", name, #entries)
  if skipped > 0 then msg = msg .. string.format(", %d on all desktops skipped", skipped) end
  hs.alert.show(msg, 4)
end

-- Switch to the space; a fullscreen space that has since closed is ignored.
local function goTo(space)
  if hs.spaces.focusedSpace() ~= space and pcall(hs.spaces.gotoSpace, space) then pause(1) end
end

-- Open a new window of the entry's app on the current desktop; the window or nil.
-- The app is not activated first: macOS may switch to a desktop where it has windows.
local function createWindow(e, space)
  local app = hs.application.get(e.bundleID or e.app)
  if not app or not app:findMenuItem("New Window") then return nil end
  local before = {}
  for _, w in ipairs(app:allWindows()) do before[w:id()] = true end
  app:selectMenuItem("New Window")
  for _ = 1, 20 do
    pause(0.25)
    for _, w in ipairs(app:allWindows()) do
      if not before[w:id()] and w:isStandard() then
        if onlySpace(w) == space and not w:isFullScreen() then return w end
        return nil
      end
    end
  end
end

-- Pair entries with windows from the pool: same app and title first, then same app.
local function match(entries, pool)
  local chosen = {}
  local function take(e, sameTitle)
    for i, w in ipairs(pool) do
      if appKey(w) == (e.bundleID or e.app) and (not sameTitle or w:title() == e.title) then
        chosen[e] = table.remove(pool, i)
        return
      end
    end
  end
  for _, e in ipairs(entries) do take(e, true) end
  for _, e in ipairs(entries) do if not chosen[e] then take(e, false) end end
  return chosen
end

local function restoreLayout(name, entries)
  local scr = hs.screen.mainScreen()
  local sf = scr:frame()
  local startSpace = hs.spaces.focusedSpace()

  local launched = false
  for _, e in ipairs(entries) do
    if e.bundleID and not hs.application.get(e.bundleID) then
      hs.application.open(e.bundleID)
      launched = true
    end
  end
  if launched then pause(6) end

  local normal, full, needed = {}, {}, 0
  for _, e in ipairs(entries) do
    local group = e.fullscreen and full or normal
    group[e.desktop] = group[e.desktop] or {}
    table.insert(group[e.desktop], e)
    needed = math.max(needed, e.desktop)
  end
  while #userSpaces(scr) < needed do
    if not hs.spaces.addSpaceToScreen(scr, true) then break end
    pause(1)
  end
  local spaces = userSpaces(scr)

  local saved = hs.window.animationDuration
  hs.window.animationDuration = 0
  local reused, created, failed = 0, 0, 0

  local function placeNormal(list, space)
    local here = {}
    for _, w in ipairs(hs.window.allWindows()) do
      if w:isStandard() and not w:isFullScreen() and onlySpace(w) == space then here[#here + 1] = w end
    end
    local chosen = match(list, here)
    for _, e in ipairs(list) do
      local w = chosen[e]
      if w then
        reused = reused + 1
      else
        w = createWindow(e, space)
        if w then created = created + 1 end
      end
      if w then
        local f = e.frame
        w:setFrame(hs.geometry.rect(sf.x + f.x, sf.y + f.y, f.w, f.h))
      else
        failed = failed + 1
      end
    end
  end

  local function placeFullscreen(list, n, space)
    local pool = {}
    for _, w in ipairs(layoutWindows()) do
      if w:isFullScreen() and select(2, spacePosition(w, scr)) == n then pool[#pool + 1] = w end
    end
    local chosen = match(list, pool)
    local inOrder, last = true, 0
    for _, e in ipairs(list) do
      local slot = chosen[e] and spacePosition(chosen[e], scr)
      if not slot or slot <= last then inOrder = false end
      last = slot or last
    end
    if inOrder then
      reused = reused + #list
      return
    end
    for _, e in ipairs(list) do
      local w = chosen[e]
      if w then
        w:setFullScreen(false)
        pause(1.5)
        reused = reused + 1
      end
    end
    goTo(space)
    for _, e in ipairs(list) do
      if not chosen[e] then
        chosen[e] = createWindow(e, space)
        if chosen[e] then created = created + 1 else failed = failed + 1 end
      end
    end
    for i = #list, 1, -1 do
      local w = chosen[list[i]]
      if w then
        goTo(space)
        w:setFullScreen(true)
        pause(1.5)
        if select(2, spacePosition(w, scr)) ~= n then failed = failed + 1 end
      end
    end
  end

  for n = 1, needed do
    local space = spaces[n]
    if not space then
      failed = failed + #(normal[n] or {}) + #(full[n] or {})
    else
      if normal[n] then
        goTo(space)
        placeNormal(normal[n], space)
      end
      if full[n] then placeFullscreen(full[n], n, space) end
    end
  end
  hs.window.animationDuration = saved
  if startSpace then goTo(startSpace) end

  local msg = string.format("Restored %q: %d windows placed", name, reused)
  if created > 0 then msg = msg .. string.format(", %d opened new", created) end
  if failed > 0 then msg = msg .. string.format(", %d failed or misplaced", failed) end
  hs.alert.show(msg, 5)
end

local function startRestore(name)
  local entries = hs.json.read(layoutDir .. "/" .. name .. ".json")
  if not entries then hs.alert.show("Cannot read layout " .. name) return end
  if #entries > 0 and not entries[1].desktop then
    hs.alert.show("Layout " .. name .. " is in an old format; save it again")
    return
  end
  hs.alert.show("Restoring " .. name .. "…")
  -- A coroutine, so the waits let apps, Mission Control and Hammerspoon keep running.
  coroutine.wrap(function()
    local ok, err = xpcall(restoreLayout, debug.traceback, name, entries)
    if not ok then print(err) hs.alert.show("Layout restore failed; see the Hammerspoon console") end
  end)()
end

local function chooseLayout()
  local choices = {}
  if not hs.fs.attributes(layoutDir, "mode") then hs.alert.show("No saved layouts") return end
  for file in hs.fs.dir(layoutDir) do
    local name = file:match("^(.+)%.json$")
    if name then choices[#choices + 1] = {text = name} end
  end
  if #choices == 0 then hs.alert.show("No saved layouts") return end
  table.sort(choices, function(a, b) return a.text < b.text end)
  hs.chooser.new(function(c) if c then startRestore(c.text) end end):choices(choices):show()
end

hs.hotkey.bind({"ctrl", "alt", "cmd"}, "s", saveLayout)
hs.hotkey.bind({"ctrl", "alt", "cmd"}, "l", chooseLayout)

-- ctrl+alt+cmd+M: toggle whether the menu bar stays visible in native fullscreen, on
-- all screens. Same setting as "Automatically hide and show the menu bar" in System
-- Settings; the notification tells running apps to reread it.
local function toggleFullscreenMenuBar()
  local key = "AppleMenuBarVisibleInFullscreen"
  local show = (hs.execute("/usr/bin/defaults read -g " .. key .. " 2>/dev/null") or ""):match("1") == nil
  local _, ok = hs.execute("/usr/bin/defaults write -g " .. key .. " -bool " .. tostring(show))
  if not ok then hs.alert.show("Cannot change the menu bar setting") return end
  hs.distributednotifications.post("AppleInterfaceFullScreenMenuBarVisibilityChangedNotification")
  hs.alert.show("Menu bar in fullscreen: " .. (show and "visible" or "hidden"))
end

hs.hotkey.bind({"ctrl", "alt", "cmd"}, "m", toggleFullscreenMenuBar)

-- The key left of 1 on ISO keyboards types ` and ~, as on a US keyboard, instead of
-- § and ±. ANSI keyboards have no key with this code. Password fields, where macOS
-- hides keystrokes from other apps, still get § and ±. Global, so that it is not
-- garbage-collected.
local isoSection, grave = 10, 50
isoSectionTap = hs.eventtap.new({hs.eventtap.event.types.keyDown, hs.eventtap.event.types.keyUp}, function(e)
  if e:getKeyCode() == isoSection then e:setKeyCode(grave) end
  return false
end):start()
