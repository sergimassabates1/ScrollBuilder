# Sign in with your account

[← README](../README.md) · [Español](cuentas.md)

A Scroll Builder belongs to one person and lives on their computer. The account lets you **get into yours from any
device** with Google, GitHub or a code by email, and see your computers in a list if you have several.

It is **off by default**. You turn it on with the address of an accounts service in `config.toml`:

```toml
cuentas_url = "https://cuentas.ejemplo.com"
```

## Link your computer
1. Settings → **Account** → “Link this computer” and sign in with your account.
2. If your accounts service opens tunnels, that is it: within a minute you will see your “From outside” address. No need for
   Tailscale or any setup (Scroll Builder downloads `cloudflared` if it is missing). If not, turn on an access in
   Settings → Access.
3. On your phone, open your Scroll Builder's address and press “Sign in with my account”, or open the service's list of computers.

On a **new device** your account is enough. Whoever gets in here uses your computer, so protect your email, Google or
GitHub with two-step verification. If you also want the Scroll Builder password to be asked for, just once per device,
turn it on in Settings → Account (if you linked when it came turned on, it stays as it was, even if you remove the computer and link it again).

Signing out forgets the device and takes you to sign out of your account in that browser too (do it if the computer is not yours), and changing the password forgets all of them. The username and password always keep working.

## What leaves your computer
When you create the account: your email, when you created it and last used it and, if you sign in with Google or GitHub, the
identifier they give us. If you link: your computer's name, its address and when you linked it and last
used it. If you start on your phone and save it: the username, the language, the names of up to three projects and
the sentence about the first one, for 30 days. **Never** the content of your projects, your conversations, files,
password or your Claude sign-in. With the automatic tunnel, also, the traffic between your phone and your computer goes
through Cloudflare, which decrypts it to deliver it. “Remove from my account” deletes the computer from the service, and on the service's website you can delete the whole account.

Removing a computer stops sign-in with the account, but does not close open sessions (they last up to 30 days). To
close them all, change the password with `scrollbuilder usuario <name>` and restart Scroll Builder.

## Several people
Each person, their own Scroll Builder, their own Claude subscription and their own account. Two accounts do not share a Scroll Builder: whoever gets in
can run commands on the computer, and Anthropic's terms do not allow lending your Claude sign-in.
