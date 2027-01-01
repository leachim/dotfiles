// Hammerspoon 2 config. Launch at login is set in the app's own settings.

function alert(text, seconds = 2) {
  hs.ui.alert(text).duration(seconds).show()
}

function pause(seconds) {
  return new Promise(resolve => hs.timer.doAfter(seconds, () => resolve()))
}

// Run fn, which may be async, and show its error if it fails.
async function run(fn) {
  try {
    await fn()
  } catch (err) {
    console.error(err.stack || String(err))
    alert("Hammerspoon: " + (err.message || err), 8)
  }
}

function bind(mods, key, fn) {
  hs.hotkey.bind(mods, key, () => { run(fn) })
}

// alt+space: dismiss notifications. Stacks get "Clear All", single alerts "Close".
async function closeNotifications() {
  const nc = hs.application.matchingBundleID("com.apple.notificationcenterui")
  const app = nc && nc.axElement()
  if (!app) return
  let closed = 0

  // A custom action's name is several lines, the first of them "Name:<description>".
  function press(elem, wanted) {
    const action = elem.actionNames().find(
      name => name === wanted || name.split("\n")[0] === "Name:" + wanted)
    if (!action) return false
    try {
      elem.performAction(action)
    } catch (err) {
      return false
    }
    closed++
    return true
  }

  function visit(elem) {
    if (["AXNotificationCenterAlertStack", "AXNotificationCenterAlert"].includes(elem.subrole)) {
      if (press(elem, "Clear All") || press(elem, "Close")) return
    }
    elem.children().forEach(visit)
  }

  // Closing one notification can reveal the next, so repeat until a pass closes nothing.
  for (let i = 0; i < 10; i++) {
    const before = closed
    for (const win of app.attributeValue("AXWindows") || []) visit(win)
    if (closed === before) break
    await pause(0.3)
  }
}

bind(["alt"], "space", closeNotifications)

// alt+<digit>: jump to a window. `tab` selects the Ghostty tab whose name contains it,
// ignoring case; `app` focuses that app, launching it if needed.
const targets = {
  "1": {tab: "clariden"},
  "2": {tab: "daint"},
  "3": {app: "Safari"},
  "4": {app: "Overleaf"},
  "5": {app: "Zotero"},
  "6": {tab: "darwin"},
  "7": {app: "Google Chrome"},
  "8": {app: "Mail"},
  "9": {app: "Notes"},
}

// Ghostty's AppleScript interface lists tabs in every window, including fullscreen
// ones on other desktops, which the accessibility API does not. Windows are
// addressed by id because their positions are front to back and change as soon as one
// is raised. The window is activated before the tab is selected because raising a
// background tab can open it on the current desktop. The plain `activate` is needed
// when another app is in front: macOS can refuse Ghostty activating itself.
// Returns false if no tab matches.
async function focusGhosttyTab(name) {
  const r = await hs.osascript.applescript(`
    tell application "Ghostty"
      repeat with windowID in (get id of every window)
        set w to window id (contents of windowID)
        repeat with t in tabs of w
          if name of t contains "${name}" then
            activate window w
            activate
            if not (selected of t) then select tab t
            return true
          end if
        end repeat
      end repeat
    end tell
    return false
  `)
  if (!r.success) throw new Error("Ghostty script failed: " + r.raw)
  return r.result
}

// `open` takes the app's name; hs.application.launchOrFocus() only a bundle ID.
async function focusTarget(t) {
  if (t.app) {
    await hs.task.runAsync("/usr/bin/open", ["-a", t.app])
  } else if (!await focusGhosttyTab(t.tab)) {
    alert("No Ghostty tab: " + t.tab)
  }
}

for (const [key, t] of Object.entries(targets)) bind(["alt"], key, () => focusTarget(t))

// ctrl+alt+cmd+S: save the window layout of the current screen (the one with the
// focused window) under a name; ctrl+alt+cmd+L: pick a saved layout and restore it
// onto the current screen. Layouts are in ~/.config/Hammerspoon2/layouts/<name>.json.
// Each window is saved with its app and title, and either its desktop and frame or, if
// it is fullscreen, the desktop its fullscreen space follows and its position after it.
// Windows shown on all desktops are not saved.
// Restoring launches missing apps, adds desktops until there are enough, then visits
// each desktop in turn:
//   - windows of the right app already on that desktop (same title first) are reused
//     and placed; the rest are opened with the app's "New Window" menu item, empty,
//     without documents, tabs or shells;
//   - fullscreen windows already following that desktop are reused; missing ones are
//     opened on the desktop and made fullscreen. If any were opened or the order is
//     wrong, the group leaves fullscreen and re-enters it last-first, since macOS puts
//     each new fullscreen space directly after the window's desktop.
// Windows are never moved between desktops: a window in the wrong place stays there.
const layoutDir = hs.appinfo.configDir + "/layouts"

// Hammerspoon only knows all windows on other desktops that were opened after it first
// looked at windows, so look now.
hs.window.allWindows()

// Standard windows on all desktops, fullscreen ones included, as far as macOS lists them.
function layoutWindows() {
  return hs.window.allWindows().filter(w => w.id > 0 && w.isStandard && w.application)
}

function appKey(w) {
  const app = w.application
  return app && (app.bundleID || app.name)
}

function findApp(e) {
  return e.bundleID ? hs.application.matchingBundleID(e.bundleID) : hs.application.matchingName(e.app)
}

// The screen's ordinary desktops in order; fullscreen apps' spaces are left out.
function desktopsOf(scr) {
  return scr.spaces.filter(s => s.type === "desktop")
}

// The ID of the window's space, or null if it is on several or none.
function onlySpace(w) {
  const spaces = w.spaces
  return spaces.length === 1 ? spaces[0].id : null
}

// `slot`: position of the window's space among all the screen's spaces, from 1;
// `desktop`: number of the last ordinary desktop at or before it. Null if the window is
// on no single space there.
function spacePosition(w, scr) {
  const id = onlySpace(w)
  const spaces = scr.spaces
  const i = spaces.findIndex(s => s.id === id)
  if (i < 0) return null
  return {slot: i + 1, desktop: spaces.slice(0, i + 1).filter(s => s.type === "desktop").length}
}

function saveLayout() {
  const scr = hs.screen.main()
  hs.ui.textPrompt("Save window layout")
    .informativeText("Layout name:")
    .defaultText("default")
    .buttons(["Save", "Cancel"])
    .onButton((button, text) => {
      const name = text.replace(/[^A-Za-z0-9_ -]/g, "").trim()
      if (button === 0 && name) run(() => writeLayout(name, scr))
    })
    .show()
}

function writeLayout(name, scr) {
  const sf = scr.frame
  const entries = []
  let skipped = 0
  for (const w of layoutWindows()) {
    if (!w.screen || w.screen.uuid !== scr.uuid || w.isMinimized) continue
    const pos = spacePosition(w, scr)
    if (!pos) {
      skipped++
      continue
    }
    const app = w.application, f = w.frame
    entries.push({
      app: app.name, bundleID: app.bundleID, title: w.title,
      desktop: Math.max(pos.desktop, 1), fullscreen: w.isFullscreen, slot: pos.slot,
      frame: {x: f.x - sf.x, y: f.y - sf.y, w: f.w, h: f.h},
    })
  }
  entries.sort((a, b) => a.slot - b.slot)
  hs.fs.mkdir(layoutDir)
  if (!hs.fs.write(`${layoutDir}/${name}.json`, JSON.stringify(entries, null, 2) + "\n")) {
    throw new Error("cannot write layout " + name)
  }
  let msg = `Saved layout "${name}": ${entries.length} windows`
  if (skipped > 0) msg += `, ${skipped} on all desktops skipped`
  alert(msg, 4)
}

// Switch to the space; a fullscreen space that has since closed is ignored.
async function goTo(space) {
  if (!space.exists || space.isFocused) return
  try {
    await space.goto()
  } catch (err) {
    console.warn(String(err))
    return
  }
  await pause(1)
}

// Open a new window of the entry's app on the current desktop; the window or null.
// The app is not activated first: macOS may switch to a desktop where it has windows.
async function createWindow(e, space) {
  const app = findApp(e)
  if (!app) return null
  const before = new Set(app.allWindows.map(w => w.id))
  if (!app.selectMenuItemByName("New Window")) return null
  for (let i = 0; i < 20; i++) {
    await pause(0.25)
    const w = app.allWindows.find(w => !before.has(w.id) && w.isStandard)
    if (w) return onlySpace(w) === space.id && !w.isFullscreen ? w : null
  }
  return null
}

// Pair entries with windows from the pool: same app and title first, then same app.
function match(entries, pool) {
  const chosen = new Map()
  for (const sameTitle of [true, false]) {
    for (const e of entries) {
      if (chosen.has(e)) continue
      const i = pool.findIndex(
        w => appKey(w) === (e.bundleID || e.app) && (!sameTitle || w.title === e.title))
      if (i >= 0) chosen.set(e, pool.splice(i, 1)[0])
    }
  }
  return chosen
}

async function restoreLayout(name, entries) {
  const scr = hs.screen.main()
  const sf = scr.frame
  const startSpace = hs.screen.focusedSpace()

  let launched = false
  for (const e of entries) {
    if (e.bundleID && !findApp(e)) {
      await hs.application.launchOrFocus(e.bundleID)
      launched = true
    }
  }
  if (launched) await pause(6)

  const needed = Math.max(0, ...entries.map(e => e.desktop))
  while (desktopsOf(scr).length < needed) {
    try {
      await scr.addSpace()
    } catch (err) {
      console.warn(String(err))
      break
    }
  }
  const desktops = desktopsOf(scr)
  let reused = 0, created = 0, failed = 0

  async function placeNormal(list, space) {
    const here = hs.window.allWindows().filter(
      w => w.isStandard && !w.isFullscreen && onlySpace(w) === space.id)
    const chosen = match(list, here)
    for (const e of list) {
      let w = chosen.get(e)
      if (w) {
        reused++
      } else {
        w = await createWindow(e, space)
        if (w) created++
      }
      if (w) {
        const f = e.frame
        w.moveAndResize(new HSRect(sf.x + f.x, sf.y + f.y, f.w, f.h), 0)
      } else {
        failed++
      }
    }
  }

  async function placeFullscreen(list, n, space) {
    const follows = w => {
      const pos = spacePosition(w, scr)
      return pos !== null && pos.desktop === n
    }
    const chosen = match(list, layoutWindows().filter(w => w.isFullscreen && follows(w)))
    let inOrder = true, last = 0
    for (const e of list) {
      const pos = chosen.has(e) ? spacePosition(chosen.get(e), scr) : null
      if (!pos || pos.slot <= last) inOrder = false
      if (pos) last = pos.slot
    }
    if (inOrder) {
      reused += list.length
      return
    }
    for (const w of chosen.values()) {
      w.isFullscreen = false
      await pause(1.5)
      reused++
    }
    await goTo(space)
    for (const e of list) {
      if (chosen.has(e)) continue
      const w = await createWindow(e, space)
      if (w) {
        chosen.set(e, w)
        created++
      } else {
        failed++
      }
    }
    for (const e of [...list].reverse()) {
      const w = chosen.get(e)
      if (!w) continue
      await goTo(space)
      w.isFullscreen = true
      await pause(1.5)
      if (!follows(w)) failed++
    }
  }

  for (let n = 1; n <= needed; n++) {
    const group = entries.filter(e => e.desktop === n)
    const normal = group.filter(e => !e.fullscreen)
    const full = group.filter(e => e.fullscreen)
    const space = desktops[n - 1]
    if (!space) {
      failed += group.length
      continue
    }
    if (normal.length > 0) {
      await goTo(space)
      await placeNormal(normal, space)
    }
    if (full.length > 0) await placeFullscreen(full, n, space)
  }
  if (startSpace) await goTo(startSpace)

  let msg = `Restored "${name}": ${reused} windows placed`
  if (created > 0) msg += `, ${created} opened new`
  if (failed > 0) msg += `, ${failed} failed or misplaced`
  alert(msg, 5)
}

async function startRestore(name) {
  const text = hs.fs.read(`${layoutDir}/${name}.json`)
  if (text === null) throw new Error("cannot read layout " + name)
  const entries = JSON.parse(text)
  if (entries.length > 0 && !entries[0].desktop) {
    alert(`Layout ${name} is in an old format; save it again`)
    return
  }
  alert(`Restoring ${name}…`)
  await restoreLayout(name, entries)
}

function chooseLayout() {
  const files = hs.fs.isDirectory(layoutDir) ? hs.fs.list(layoutDir) || [] : []
  const choices = files.filter(f => f.endsWith(".json")).map(f => ({text: f.slice(0, -5)}))
  if (choices.length === 0) {
    alert("No saved layouts")
    return
  }
  const chooser = hs.chooser.create()
  chooser.onSelect = c => { if (c) run(() => startRestore(c.text)) }
  chooser.setChoices(choices).show()
}

bind(["ctrl", "alt", "cmd"], "s", saveLayout)
bind(["ctrl", "alt", "cmd"], "l", chooseLayout)

// ctrl+alt+cmd+M: toggle whether the menu bar stays visible in native fullscreen, on
// all screens. Same setting as "Automatically hide and show the menu bar" in System
// Settings; the notification tells running apps to reread it.
async function toggleFullscreenMenuBar() {
  const key = "AppleMenuBarVisibleInFullscreen"
  const current = await hs.task.shell(`/usr/bin/defaults read -g ${key} 2>/dev/null || true`)
  const show = !current.stdout.includes("1")
  await hs.task.shell(`/usr/bin/defaults write -g ${key} -bool ${show}`)
  hs.distributednotifications.post("AppleInterfaceFullScreenMenuBarVisibilityChangedNotification")
  alert("Menu bar in fullscreen: " + (show ? "visible" : "hidden"))
}

bind(["ctrl", "alt", "cmd"], "m", toggleFullscreenMenuBar)

// The key left of 1 on ISO keyboards types ` and ~, as on a US keyboard, instead of
// § and ±. ANSI keyboards have no key with this code. Password fields, where macOS
// hides keystrokes from other apps, still get § and ±.
const isoSection = 10, grave = 50
const keyTypes = hs.eventtap.eventTypes
const isoSectionTap = hs.eventtap.addWatcher([keyTypes.keyDown, keyTypes.keyUp], event => {
  if (event.keyCode === isoSection) event.keyCode = grave
  return hs.eventtap.emit
})
if (isoSectionTap) isoSectionTap.start()
