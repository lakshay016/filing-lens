#!/bin/sh
# Check a built Filing Lens image: it runs as a non-root user and holds no .env file, no
# data/ directory, no repository metadata, tests or eval material. Usage: check_image.sh IMAGE
set -eu
image="${1:?usage: check_image.sh IMAGE}"
status=0

user=$(docker image inspect --format '{{.Config.User}}' "$image")
uid=$(docker run --rm --entrypoint id "$image" -u)
if [ -z "$user" ] || [ "$uid" = "0" ]; then
  echo "FAIL  image runs as root (Config.User='$user', uid=$uid)"
  status=1
else
  echo "PASS  image runs as non-root user '$user' (uid $uid)"
fi

# Any .env file anywhere; data/, .git, tests, eval or node_modules in the application tree
# (the dependencies' own tests/data folders under .venv are not ours and are skipped).
found=$(docker run --rm --entrypoint sh "$image" -c '
  find / -xdev \( -name ".env" -o -name ".env.*" \) -not -path "/proc/*" 2>/dev/null
  find /app -not -path "/app/.venv/*" \
    \( -name data -o -name .git -o -name tests -o -name eval -o -name node_modules \) 2>/dev/null
')
if [ -n "$found" ]; then
  echo "FAIL  forbidden paths in the image:"
  echo "$found"
  status=1
else
  echo "PASS  no .env file and no data, .git, tests, eval or node_modules in the image"
fi

# Runtime dependencies only: the dev and tools groups must not be installed.
dev=$(docker run --rm --entrypoint sh "$image" -c \
  'ls /app/.venv/lib/python3.12/site-packages | grep -i -E "^(pytest|ruff|mypy|hypothesis|respx|fastapi)(-|$)" || true')
if [ -n "$dev" ]; then
  echo "FAIL  development packages in the image:"
  echo "$dev"
  status=1
else
  echo "PASS  no dev or tools group packages in the image"
fi
exit "$status"
