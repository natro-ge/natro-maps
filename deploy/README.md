# Putting Natro Navigation on the VPS

Beside Natro, as the same user, and reached only over Tailscale. The map is built on the PC and sent: building it needs more memory than the VPS has to spare. The map engine was tried as an ordinary user with these settings on the PC; the rest of these steps haven't been run on the VPS yet.

What it takes: about 180 MB for the program, 300 to 450 MB for the map engine, 400 MB of disk.

## 1. Look first, on the VPS

```bash
free -h; df -h /        # about 700 MB of memory free is enough
docker --version        # none: https://docs.docker.com/engine/install/ubuntu/
ss -tlnp | grep -E '8002|8092|8093'   # nothing: the ports are free
```

## 2. Send it, from the PC (Git Bash, in this folder)

```bash
deploy/send.sh natro@<vps> --data
```

Later, without `--data` when only the program changed.

## 3. Settings, on the VPS

```bash
cd ~/natro-navigation && cp .env.example .env && chmod 600 .env && nano .env
```

| Setting | |
|---|---|
| `MAPBOX_TOKEN` | The same as on the PC |
| `NATRO_NAVIGATION_TOKEN` | A new secret (`openssl rand -hex 32`), and the same one in Natro's `.env` |
| `CLAUDE_CODE_OAUTH_TOKEN` | For the sentence box on your plan: from `claude setup-token`. Yours only: friends don't get the box unless there's an `ANTHROPIC_API_KEY` instead |
| `NATRO_NAVIGATION_OWNER` | Your Tailscale login, so your phone counts as you. Needed when the VPS joined Tailscale with a tag |
| `VALHALLA_USER` | What `echo "$(id -u):$(id -g)"` says |
| `VALHALLA_MEMORY`, `VALHALLA_THREADS` | `900m` and `2` |

## 4. Start it

```bash
sudo docker compose --env-file .env -f deploy/compose.yaml up -d
~/.local/bin/uv sync --no-dev
sudo install -m 755 deploy/natro-valhalla /usr/local/sbin/
echo 'natro ALL=(root) NOPASSWD: /usr/local/sbin/natro-valhalla' | sudo tee /etc/sudoers.d/natro-valhalla
sudo chmod 440 /etc/sudoers.d/natro-valhalla
sudo cp deploy/natro-navigation*.service deploy/natro-navigation-learn.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now natro-navigation natro-navigation-learn.timer
curl -s http://127.0.0.1:8093/api/setup | head -c 80
sudo tailscale serve --bg 8093
```

`natro-valhalla` lets the nightly learning reach the map engine and nothing else of Docker. It counts on `VALHALLA_USER` being set: without it the engine runs as root.

`tailscale serve status` gives the address. It's https, which a phone needs to give a page its location. Everyone on your Tailscale network can open it; each sees their own commutes and drives. Tailscale tells the page who they are, so never put another proxy in front of it.

## 5. Natro

Put `NATRO_NAVIGATION_TOKEN` in Natro's `.env`, deploy her `traffic` branch, and restart her. Ask: "drive to Vake and drop someone at whichever metro costs me least".

## 6. Recording drives

Off for everyone until they turn it on under My drives. The page records while it's open with the screen on. OwnTracks records in the background: HTTP mode, with the address My drives shows. What the drives show reaches the map engine each night at about 04:10; to do it now, `sudo systemctl start natro-navigation-learn`.

Back up `data/private/`: the commutes and drives are nowhere else.
