-- Mark as read every unread message in Mail's trash (all accounts) that has
-- no sender, no subject and no content. Does nothing when Mail is not running.

on isBlank(v)
	if v is missing value then return true
	repeat with c in (characters of (v as text))
		if (contents of c) is not in {" ", tab, return, linefeed, character id 160} then return false
	end repeat
	return true
end isBlank

if application "Mail" is not running then return

set marked to 0
tell application "Mail"
	repeat with m in (get every message of trash mailbox whose read status is false)
		-- A message whose fields cannot be read is left alone.
		try
			if my isBlank(sender of m) and my isBlank(subject of m) and my isBlank(content of m) then
				set read status of m to true
				set marked to marked + 1
			end if
		end try
	end repeat
end tell

if marked > 0 then return ((current date) as text) & ": marked " & marked & " empty trash message(s) as read"
