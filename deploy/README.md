# Putting Natro Maps on the VPS

Beside Natro, as the same user, and reached only over Tailscale. The map is built on the PC and sent: building it needs more memory than the VPS has to spare. Installed this way on 2026-12-28.

What it takes: about 170 MB of memory for the program and 50 to 330 MB for the map engine, 1.5 GB of disk. It gives way to whatever else runs there: a small share of the processor, a limit of 600 MB and 700 MB, and stopped before the others if memory runs out.

## 1. Look first, on the VPS

```bash
free -h; df -h /        # about 700 MB of memory free is enough
docker --version        # none: https://docs.docker.com/engine/install/ubuntu/
ss -tlnp | grep -E '8002|8092|8093'   # nothing: the ports are free
tailscale serve status  # nothing of another program's
```

## 2. Send it, from the PC (Git Bash, in this folder)

```bash
deploy/send.sh natro@<vps> --data
```

Later, without `--data` when only the program changed, or with `--places` when `scripts/build_data.py` made new places but the roads are the same.

## 3. Settings, on the VPS

```bash
cd ~/natro-maps && cp .env.example .env && chmod 600 .env && nano .env
```

| Setting | |
|---|---|
| `MAPBOX_TOKEN` | The same as on the PC |
| `NATRO_MAPS_TOKEN` | A new secret (`openssl rand -hex 32`), and the same one in Natro's `.env` |
| `CLAUDE_CODE_OAUTH_TOKEN` | For the sentence box on your plan: the same one as in Natro's `.env`, from `claude setup-token`. It lasts a year; renew it in both. Yours only: friends don't get the box unless there's an `ANTHROPIC_API_KEY` instead |
| `RUSTAVI_BUS_KEY`, `TBILISI_BUS_KEY` | The same as on the PC, for the two cities' buses |
| `RUSTAVI_BUS_HISTORY` | `1`, here and not on the PC: collects when the buses pass their stops |
| `NATRO_MAPS_OWNER` | Your Tailscale login, so your phone counts as you. Needed when the VPS joined Tailscale with a tag |
| `VALHALLA_USER` | What `echo "$(id -u):$(id -g)"` says |
| `VALHALLA_MEMORY`, `VALHALLA_THREADS` | `700m` and `2` |

## 4. Start it

```bash
sudo docker compose --env-file .env -f deploy/compose.yaml up -d
uv sync --no-dev
sudo install -m 755 deploy/natro-valhalla /usr/local/sbin/
echo 'natro ALL=(root) NOPASSWD: /usr/local/sbin/natro-valhalla' | sudo tee /etc/sudoers.d/natro-valhalla
sudo chmod 440 /etc/sudoers.d/natro-valhalla
sudo cp deploy/natro-maps*.service deploy/natro-maps-learn.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now natro-maps natro-maps-learn.timer
curl -s http://127.0.0.1:8093/api/setup | head -c 80
sudo tailscale serve --bg --http=8093 http://127.0.0.1:8093
```

`natro-valhalla` lets the nightly learning reach the map engine and nothing else of Docker. It counts on `VALHALLA_USER` being set: without it the engine runs as root.

The page is then at `http://<the VPS's Tailscale name>:8093`. Not port 443: another program may have it, and `tailscale serve` would take it over for everyone on Tailscale.

A phone gives its location only to an https page, so with HTTPS turned on in Tailscale's admin console (DNS, then HTTPS Certificates) also:

```bash
sudo tailscale serve --bg --https=8443 http://127.0.0.1:8093
```

Everyone on your Tailscale network can open it; each sees their own saved places, warnings and drives. Tailscale tells the page who they are, so never put another proxy in front of it.

## 5. A public address

`https://maps.natro.ge` (and `nav.natro.ge`, its first name, in the same Access application) goes through the server's Cloudflare tunnel, with Cloudflare Access signing people in. It has a port of its own (8094) that answers only a request with Access's signed token, so a mistake in Cloudflare's settings closes it and doesn't open it. In this order:

1. Cloudflare, Zero Trust, Access controls: a policy for who may come in (now: anyone who signs in with Google, see below), and a self-hosted application for the address with that policy.
2. In `.env`: `NATRO_MAPS_ACCESS_TEAM` (`<team>.cloudflareaccess.com`), `NATRO_MAPS_ACCESS_AUD` (the application's AUD tag, under Additional settings), and `NATRO_MAPS_OWNTRACKS` (the Tailscale https address, as OwnTracks can't sign in). Restart, and `curl -i http://127.0.0.1:8094/` must say 403.
3. Networking, Tunnels, the tunnel, Routes: the address to `http://127.0.0.1:8094`. Never to 8093, which takes whoever has no Tailscale name for the owner.

**Anyone with a Google account:** in Google Cloud, a project with an OAuth consent screen (External, published: in testing only listed people get in) and an OAuth client of the kind Web application, with the origin `https://<team>.cloudflareaccess.com` and the redirect `https://<team>.cloudflareaccess.com/cdn-cgi/access/callback`. In Cloudflare, Integrations, Identity providers: Google, with that client's ID and secret. Then in the Access application, Google as its only way to sign in, with instant authentication, and a policy that allows everyone. The program must have its limits (`natro_maps/usage.py`) before that policy is opened.

Everyone gets their own saved places, warnings and drives. Whoever signs in is listed under your own button, Who's using it, with what they used and a way to block them. A day's limits are at the top of `usage.py`: live traffic and sentences for each person, and for all of them together. The owner is whoever signs in with the email of the server's Tailscale account (or `NATRO_MAPS_OWNER`).

## 6. Natro

Put `NATRO_MAPS_TOKEN` in Natro's `.env` and restart her. Ask: "drive to Vake and drop someone at whichever metro costs me least".

## 7. Updating and removing

`deploy/send.sh natro@<vps>`, then on the VPS `uv sync --no-dev` and `sudo systemctl restart natro-maps`. Nothing else restarts. The restart needs an account that may use `sudo`, which `natro` may not, so have it ready (`ssh root@<vps> systemctl restart natro-maps`): until then the new page runs on the old program, and trips fail.

To take it off: `sudo systemctl disable --now natro-maps natro-maps-learn.timer`, `sudo docker compose --env-file .env -f deploy/compose.yaml down`, `sudo tailscale serve --http=8093 off` and `--https=8443 off`, take the address off the tunnel, then remove its files from `/etc/systemd/system`, `/etc/sudoers.d/natro-valhalla` and `/usr/local/sbin/natro-valhalla`.

## 8. Recording drives

Off for everyone until they turn it on under My drives. The page records while it's open with the screen on. OwnTracks records in the background: HTTP mode, with the address My drives shows. What the drives show reaches the map engine each night at about 04:10; to do it now, `sudo systemctl start natro-maps-learn`.

Back up `data/private/`: the saved places, warnings and drives are nowhere else. The same goes for `data/bus_history.db`: a day that's lost can't be collected again.

## 9. Tbilisi's buses, from a server abroad

Tbilisi's bus server refuses the VPS's address (403), but answers one in Georgia. `bus-relay.py` runs on a device there that's always on and on the same Tailscale network, and passes the VPS's questions on. It answers the VPS only, reaches only that bus server, and keeps no key. While it's off, live buses are gone and the timetables that were fetched go on.

On the device (Linux, with Python 3), with the two Tailscale addresses filled in:

```bash
sudo install -D -m 644 deploy/bus-relay.py /opt/natro-bus-relay/bus-relay.py
sed 's/HERE SERVER/<device> <vps>/' deploy/bus-relay.service | sudo tee /etc/systemd/system/natro-bus-relay.service
sudo systemctl daemon-reload && sudo systemctl enable --now natro-bus-relay
```

On the VPS, in `.env`: `TBILISI_BUS_KEY`, and `TBILISI_BUS_URL=http://<device>:8095/pis-gateway/api`. Restart. The first download takes about half an hour, and goes on where it was cut short.
