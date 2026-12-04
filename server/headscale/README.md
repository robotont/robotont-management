# Headscale: the VPN of the fleet

Headscale is the self-hosted control server for Tailscale clients. It runs on the lab's
server behind the reverse proxy that serves `https://robotont.remrob.ut.ee`. Robots, the
management host and the laptops of the maintainers join it and reach each other by name from
any network: `robotont-7` resolves to the robot's VPN address wherever the robot is.

## Install and configure (once, with sudo)

```
version=0.29.8
arch=$(dpkg --print-architecture)
curl -fL -o headscale.deb "https://github.com/juanfont/headscale/releases/download/v${version}/headscale_${version}_linux_${arch}.deb"
sudo apt install ./headscale.deb
sudo install -m 0644 -o root -g root config.yaml /etc/headscale/config.yaml
sudo systemctl enable --now headscale
sudo systemctl status headscale
```

## The HTTPS front: nginx on remrob.ut.ee

Headscale itself speaks plain HTTP on port 8080 of dryerbeast (172.17.205.79, campus network
only). `remrob.ut.ee` (193.40.2.9) is the machine with HTTPS open to the world and an nginx
already on it; it forwards the subdomain to dryerbeast. On that machine:

1. A DNS record `robotont.remrob.ut.ee` with the same address as `remrob.ut.ee`.
2. The file `nginx-robotont.conf` next to this README, then certbot, which adds the
   certificate and the HTTPS server block by itself:

```
sudo cp nginx-robotont.conf /etc/nginx/sites-available/robotont
sudo ln -s /etc/nginx/sites-available/robotont /etc/nginx/sites-enabled/robotont
sudo nginx -t && sudo systemctl reload nginx
sudo certbot --nginx -d robotont.remrob.ut.ee
```

On dryerbeast the config above listens on every interface and trusts that proxy; the firewall
lets only remrob.ut.ee in on 8080 (`sudo ufw allow from 193.40.2.9 to any port 8080 proto tcp`,
done).

Check from anywhere, once both sides are done: `curl https://robotont.remrob.ut.ee/health`
answers `{"status":"pass"}`.

## Administer without sudo

The CLI talks to a Unix socket owned by the `headscale` group. An administrator is a member of
that group, nothing more:

```
sudo usermod -aG headscale <login>      # log out and in again
headscale users list
```

## Users, devices, keys

A Headscale "user" owns devices. One per maintainer for their laptop (removable one by one), and
`robotont` for everything of the fleet: the robots, the management host, CI runners.

```
headscale users create leonid
headscale users create robotont
headscale preauthkeys create --user leonid --expiration 1h                             # one laptop, once
headscale preauthkeys create --user robotont --reusable --expiration 1y --tags tag:robot
```

A device joins with its key:

```
sudo tailscale up --login-server https://robotont.remrob.ut.ee --authkey <key>
```

`headscale nodes list` shows every device; `headscale nodes delete -i <id>` removes one.
