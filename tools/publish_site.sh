#!/usr/bin/env bash
# Makes the site from data/ and puts it on GitHub Pages. Proves and compiles nothing.
set -euo pipefail
cd "$(dirname "$0")/.."
repository=${1:-napes/maston}
url=${2:-https://${repository%%/*}.github.io/${repository#*/}}
work=$(mktemp -d /var/tmp/maston-site.XXXXXX)
trap 'rm -rf "$work"' EXIT
uv run maston site "$work/site" --data data --base-url "$url"
tar --zstd -cf "$work/site.tar.zst" -C "$work/site" .
gh release view site --repo "$repository" >/dev/null 2>&1 ||
  gh release create site --repo "$repository" --latest=false --title "The site's files" --notes "What GitHub Pages serves, made by tools/publish_site.sh."
gh release upload site "$work/site.tar.zst" --clobber --repo "$repository"
before=$(gh run list --repo "$repository" --workflow pages.yml --limit 1 --json databaseId --jq '.[0].databaseId // 0')
gh workflow run pages.yml --repo "$repository"
for _ in $(seq 30); do
  sleep 4
  run=$(gh run list --repo "$repository" --workflow pages.yml --limit 1 --json databaseId --jq '.[0].databaseId // 0')
  [ "$run" != "$before" ] && break
done
[ "$run" != "$before" ] || { echo "the workflow didn't start" >&2; exit 1; }
gh run watch "$run" --repo "$repository" --exit-status --interval 15 >/dev/null
echo "$url is up to date"
