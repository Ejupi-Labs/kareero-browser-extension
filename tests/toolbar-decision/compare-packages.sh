#!/usr/bin/env bash
# Called only by the explicit packaged toolbar check on a clean hosted runner.
set -euo pipefail
umask 077
test "$RUNNER_ENVIRONMENT" = github-hosted
test "$(id -u)" -ne 0
test "$GITHUB_REPOSITORY" = Ejupi-Labs/kareero-browser-extension
test "$GITHUB_EVENT_NAME" = workflow_dispatch
test "$GITHUB_RUN_ATTEMPT" = 1
test "$GITHUB_REF" = refs/heads/review-a-public-posting-and-check-its-receipt
before=ecac59e0ff92a88ddde30b94bdc04d70b9c086da
before_tree=aa3ed3622e68e748626022d592158ee7bdcf3c26
[[ $GITHUB_SHA =~ ^[0-9a-f]{40}$ ]]
after_tree=$(git -C after rev-parse 'HEAD^{tree}')
lab=$(mktemp -d "$RUNNER_TEMP/toolbar.XXXXXXXX")
trap 'rm -rf -- "$lab"' EXIT
destination="$RUNNER_TEMP/verified-toolbar-comparison"
test ! -e "$destination" && test ! -L "$destination" || exit 1

build() {
  local name=$1 sha=$2 tree=$3
  local root="$lab/$name"
  test "$(git -C "$name" log -1 --format='%H %T')" = "$sha $tree"
  test -z "$(git -C "$name" status --porcelain --ignored)"
  mkdir -m 700 "$root"
  git -C "$name" archive "$sha" -- LICENSE tools/package.ps1 src | tar -xf - -C "$root"
  if [[ $name == after ]]; then
    git -C after archive "$sha" -- tests/toolbar-decision | tar -xf - -C "$root"
  fi
  pwsh -NoLogo -NoProfile -File "$root/tools/package.ps1" -OutputDirectory "$root/packages" >/dev/null
  rm -- "$root/packages/kareero-firefox.xpi"
  pwsh -NoLogo -NoProfile -File "$root/tools/package.ps1" -OutputDirectory "$root/packages" -FirefoxDelivery >/dev/null
  test "$(find "$root/packages" -mindepth 1 -maxdepth 1 -printf '%f\n' | LC_ALL=C sort)" \
    = $'kareero-chromium.zip\nkareero-firefox-paired.xpi'
  test -z "$(find "$root" -type l -print -quit)"
}
build before "$before" "$before_tree"
build after "$GITHUB_SHA" "$after_tree"
mkdir -m 700 "$lab/home" "$lab/runtime"

# Limit administrative work to setting up private namespaces and loopback.
# Drop credentials and groups before running any test or graphical process.
cd "$lab"
sudo -n /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin \
  /usr/bin/unshare --net --pid --fork --kill-child --mount-proc /usr/bin/bash -euc '
    /usr/sbin/ip link set lo up
    exec /usr/bin/setpriv --reuid="$1" --regid="$2" --clear-groups --no-new-privs \
      /usr/bin/env -i PATH=/usr/bin:/bin LANG=C.UTF-8 HOME="$3/home" XDG_RUNTIME_DIR="$3/runtime" \
      GDK_BACKEND=x11 NO_AT_BRIDGE=1 LIBGL_ALWAYS_SOFTWARE=1 WEBKIT_DISABLE_DMABUF_RENDERER=1 \
      /usr/bin/timeout --kill-after=5s 480s /usr/bin/dbus-run-session -- \
      /usr/bin/xvfb-run -a -s "-screen 0 1024x768x24 -nolisten tcp" \
      /usr/bin/python3 -Bs "$3/after/tests/toolbar-decision/compare_toolbar.py" "$4" "$5" "$6" "$7"
  ' toolbar "$(id -u)" "$(id -g)" "$lab" "$before" "$before_tree" "$GITHUB_SHA" "$after_tree"
test -f comparison/comparison.json
test -z "$(find comparison -mindepth 1 ! -type f -print -quit)"
mv -T comparison "$destination"
