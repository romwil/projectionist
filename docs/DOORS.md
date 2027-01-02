# Two doors

People and apps reach the same household through two listeners in one process.

## User door

The web app stays on port `8788`. Browsers sign in here. A household may put a gate such as Access, a VPN, or forward-auth in front of this door. Native clients open this door only in a system browser sheet, to sign in. The sheet returns a one-time code. The app redeems that code. The device key is never in the callback URL.

## App door

Native clients use a separate listener on port `8789`. It accepts a device key, path-token media, and pairing. It ignores cookies and never signs anyone in. Single-owner mode does not open it.

The listener stays **off** until its checks pass. Then the owner can turn it on. Fresh installs and upgrades stay off. Port `8789` is not mapped in compose or the Unraid template until then, and it is never put on a tunnel.

## Addresses

A signed-in client reads three addresses from `GET /api/features`:

- `home`: the LAN address
- `away`: the user door, for sign-in
- `app_away`: the app door, for API and media, only when that listener is reachable

A one-time setup token lasts about ten minutes, works once, and only fills in those addresses. It is not a key. Put the token in the link fragment.

## Finding the household

On the LAN the server advertises `_projectionist._tcp` on the sign-in port, with a name and a public fingerprint. The advertisement carries no secret. Docker bridge often cannot advertise; use a network mode that can, or type the address.

## See also

- [REMOTE-ACCESS.md](REMOTE-ACCESS.md)
- [NATIVE_CLIENTS.md](NATIVE_CLIENTS.md)
- [SECURITY.md](SECURITY.md)
