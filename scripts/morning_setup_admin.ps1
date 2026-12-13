# One-time Windows setup for Jarvis's morning alarm. Needs administrator rights (Windows asks).
# Jarvis itself never runs as administrator: it only needs these two power settings, once.
#   1. Wake timers on (plugged in and on battery), so the "Jarvis wake-up" task can wake the PC.
#   2. No sign-in after waking from sleep, so the sunrise and the briefing appear at once.
#      Anyone at the PC can then use it after it wakes. To undo: run with -Undo.
param([switch]$Undo)

$signIn = if ($Undo) { 1 } else { 0 }

powercfg /SETACVALUEINDEX SCHEME_CURRENT SUB_SLEEP RTCWAKE 1
powercfg /SETDCVALUEINDEX SCHEME_CURRENT SUB_SLEEP RTCWAKE 1
powercfg /SETACVALUEINDEX SCHEME_CURRENT SUB_NONE CONSOLELOCK $signIn
powercfg /SETDCVALUEINDEX SCHEME_CURRENT SUB_NONE CONSOLELOCK $signIn
powercfg /SETACTIVE SCHEME_CURRENT

if ($Undo) { "Sign-in after sleep is back on." } else { "Done: wake timers on, no sign-in after sleep." }
Start-Sleep -Seconds 4
