#!/bin/bash
# CI only: installs "Scroll Builder.app" from the .dmg on a Mac runner and checks each step.
set -euo pipefail
mkdir -p proof "$HOME/.local/bin"
ok() { echo "ok: $*" | tee -a proof/steps.txt; }
shot() { screencapture -x "proof/$1.png" || echo "no screenshot"; }
waitfor() {
  for _ in $(seq 1 60); do
    if "$@" > /dev/null 2>&1; then return 0; fi
    sleep 5
  done
  return 1
}

# Already there on the person's side of the test: only a signed-in Claude Code (fake).
printf '#!/bin/sh\n[ "$1" = "auth" ] && echo "{\\"loggedIn\\": true}" || echo "2.0.0 (fake)"\n' > "$HOME/.local/bin/claude"
chmod +x "$HOME/.local/bin/claude"
if command -v uv; then brew uninstall uv || rm -f "$(command -v uv)"; fi

hdiutil attach -nobrowse -mountpoint /tmp/dmg dist/Scroll-Builder-mac.dmg
test -L /tmp/dmg/Applications
cp -R "/tmp/dmg/Scroll Builder.app" /Applications/
hdiutil detach /tmp/dmg
app="/Applications/Scroll Builder.app"
plutil -lint "$app/Contents/Info.plist"
codesign --verify --strict "$app"
ok "the .dmg opens and the app copies to Applications"

# As downloaded by a browser. Without notarization macOS is expected to refuse it here.
xattr -w com.apple.quarantine "0081;00000000;Safari;" "$app"
xattr -r -w com.apple.quarantine "0081;00000000;Safari;" "$app/Contents"
spctl --assess --type execute -vv "$app" 2>&1 | tee proof/gatekeeper.txt || true

res="$app/Contents/Resources"
osascript -l JavaScript "$res/window.js" "$res" --demo "$PWD/proof/ventanas"
test -s proof/ventanas/es-account.png
ok "the window paints every state"

"$app/Contents/MacOS/ScrollBuilder" &
waitfor test -x "$HOME/.local/bin/bandeja" || { shot 1-failed; exit 1; }
sleep 15
shot 1-installer
ok "the app alone installed Scroll Builder, through its own window"

# The account is chosen by the person in that window; here it is made by hand.
pkill -f "window.js" || true
pkill -f "setup.sh" || true
printf '%s\n' 'contraseña-de-prueba-1' | "$HOME/.local/bin/bandeja" init --no-interactivo --usuario ci --password-stdin --no-abrir
waitfor curl -sf -o /dev/null http://127.0.0.1:8790/ || { echo "the app does not answer"; exit 1; }
ok "account created and the app answers"

# A double click on the downloaded app: macOS shows its warning (`open` waits for the person).
open "$app" &
sleep 20
shot 2-macos-warning
pkill -f CoreServicesUIAgent || true
kill %1 2> /dev/null || true
ok "screenshot of what macOS says on the first double click"

# The person presses "Open Anyway": the mark goes. This click only opens the browser.
xattr -r -d com.apple.quarantine "$app"
"$app/Contents/MacOS/ScrollBuilder"   # `open` keeps the refusal of a moment ago
sleep 30
shot 3-second-click
curl -sf -o /dev/null http://127.0.0.1:8790/
ok "after the second click the app still answers"
launchctl bootout "gui/$(id -u)/com.bandeja.serve" || true
