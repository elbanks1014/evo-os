#!/bin/bash
# Evo OS kiosk session
xset s off; xset s noblank; xset -dpms
# Boot options: evo.res=WxH (screen size), evo.tz=Area/City (time zone override)
RES=$(sed -n 's/.*evo\.res=\([0-9]*x[0-9]*\).*/\1/p' /proc/cmdline)
TZV=$(sed -n 's/.*evo\.tz=\([^ ]*\).*/\1/p' /proc/cmdline)
[ -n "$TZV" ] && export TZ="$TZV"
for m in $RES 1920x1080 1680x1050 1600x900 1440x900 1366x768 1280x800 1280x720; do
  xrandr -s "$m" 2>/dev/null && break
done
SIZE=$(xrandr 2>/dev/null | sed -n 's/.*current \([0-9]*\) x \([0-9]*\).*/\1,\2/p' | head -1)
command -v spice-vdagent >/dev/null && spice-vdagent >/dev/null 2>&1 &
# Evo Manager: the Evo OS window manager (restarts itself if it ever stops)
(while true; do evo-manager; sleep 1; done) &
# wait for the Evo service (first start shows Evo Setup, later starts show Evo OS)
for i in $(seq 1 60); do (exec 3<>/dev/tcp/127.0.0.1/8088) 2>/dev/null && break; sleep 0.5; done
# Restart Evo OS if the browser is closed (Alt+F4)
while true; do
  chromium --kiosk --start-fullscreen --window-position=0,0 --window-size="${SIZE:-1920,1080}" \
    --no-first-run --noerrdialogs --disable-infobars \
    --disable-features=TranslateUI --password-store=basic --check-for-update-interval=31536000 \
    --user-data-dir="$HOME/.evo" http://127.0.0.1:8088/
  sleep 1
done
