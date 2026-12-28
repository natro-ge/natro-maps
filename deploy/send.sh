#!/usr/bin/env bash
# Sends Natro Navigation from this computer to the server, over SSH. Works in Git Bash.
#   deploy/send.sh natro@server           the program
#   deploy/send.sh natro@server --places  the built places and lines too (about 3 MB packed)
#   deploy/send.sh natro@server --data    those and the built map (about 70 MB packed)
# Never sent: .env, and data/private (what people saved and their drives), which belong to each computer.
set -euo pipefail
cd "$(dirname "$0")/.."
host=${1:?Say where: deploy/send.sh natro@server [--places|--data]}
folder=natro-navigation
ssh "$host" "mkdir -p $folder/data"
tar -cz --exclude=__pycache__ natro_navigation scripts deploy docs tests pyproject.toml uv.lock .python-version README.md PLAN.md .env.example |
  ssh "$host" "cd $folder && rm -rf sent && mkdir sent && tar -xz -C sent && rm -rf natro_navigation && cp -r sent/. . && rm -rf sent"
case ${2:-} in
  --places) built=(places.db transit.db) ;;
  --data) built=(places.db transit.db valhalla) ;;
  *) built=() ;;
esac
if ((${#built[@]})); then
  # Unpacked beside the old one, then swapped, so a broken connection leaves the old map working.
  tar -cz --exclude=learned_speeds --exclude=way_edges.txt -C data "${built[@]}" |
    ssh "$host" "cd $folder/data && rm -rf new && mkdir new && tar -xz -C new && rm -rf old && mkdir old &&
      for one in ${built[*]}; do if [ -e \$one ]; then mv \$one old/; fi; mv new/\$one .; done &&
      rm -rf new old"
  [[ ${2:-} != --data ]] || echo "The map is there. Restart the engine: docker compose --env-file .env -f deploy/compose.yaml up -d --force-recreate"
fi
echo "Sent. On the server: cd $folder && uv sync --no-dev && sudo systemctl restart natro-navigation"
