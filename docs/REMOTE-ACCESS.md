# Remote access

How a household can reach Projectionist from away. Placeholders only. This page does not change Cloudflare, DNS, the router, or Access.

## What stays true

- The public hostname is the **user door**. People sign in there.
- The **app door** (`8789`) is for native clients after they already have a device key. Do not put `8789` on a tunnel.
- TLS encrypts the pipe. It does not replace household sign-in.
- Serving video through a public CDN hostname has provider limits. A later written hostname plan decides Stream versus grey-cloud. This page does not pick one.

## Common shapes

### Tailscale

Join the household machines to the tailnet. Use the Tailscale address as `home` or as a private away path. No public hostname is required.

### Cloudflare Tunnel plus Access

Publish only the user door (`8788`) through the tunnel. Keep Access on. Do not add `8789` to the tunnel.

### Reverse proxy with forward-auth

Terminate TLS on the proxy. Name the proxy in Admin → System → Network so visitors are told apart. Forward only the user door.

### Port forwarding

Forwarding bare `8788` to the internet is not enough. Put an authenticated reverse proxy in front, or keep the port on a trusted network.

## Honest limits

Until the app door is on and reachable, a native client that signed in through the public URL still needs home or Tailscale to browse and play. Sign-in can finish in the sheet; playback still needs a reachable app address.

## See also

- [DOORS.md](DOORS.md)
- [SECURITY.md](SECURITY.md)
