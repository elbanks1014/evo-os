# Evo OS: start the desktop on the first console
if [ -z "$DISPLAY" ] && [ "$(tty)" = /dev/tty1 ]; then
  exec startx -- -keeptty >"$HOME/.evo-x.log" 2>&1
fi
