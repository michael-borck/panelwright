# Panelwright on the desktop

A window round `panelwright serve`, made with Tauri.

## How it works

- The app carries the Panelwright package, a list of the exact libraries it needs, and
  [uv](https://docs.astral.sh/uv/). `prepare.py` gathers them before a build.
- The first time it opens, and after each update, uv sets up a private Python in the app's own data
  folder. That needs the internet. Nothing else on the computer changes. If it fails after an update,
  the last set-up is used, and the next start tries again.
- Then it starts the server, which only this computer can reach, and shows its page. The server
  stops when the window closes, even if the app crashes.
- PDFs open in the person's browser, which can print them.
- Closing asks first when something is not saved or pictures are being made. The page says so in its
  title, as it cannot call into the app.

| | Data folder, which can be deleted to start afresh |
| --- | --- |
| macOS | `~/Library/Application Support/dev.borck.panelwright` |
| Windows | `%LOCALAPPDATA%\dev.borck.panelwright` |
| Linux | `~/.local/share/dev.borck.panelwright` |

Comics are not kept there. They are in `Documents/Panelwright`, or wherever was chosen.

## Build it here

With uv, Node.js and Rust installed:

```sh
uv run --no-project python desktop/prepare.py
cd desktop
npx @tauri-apps/cli build --bundles app --config '{"bundle":{"createUpdaterArtifacts":false}}'
```

If `APPLE_` settings are in the shell, Tauri also signs the app and may send it to Apple. On an exFAT
disk, macOS adds `._` files that break the build, so build a copy on another disk.

## Before the first release

1. Add `michael-borck/panelwright tauri` to `scripts/apple-signing-repos.txt` in app-hq, and run
   `scripts/sync-apple-secrets.sh`. Its `runbooks/signing.md` has the steps.
2. Make a key for signing updates. Keep the file and its password: without them, people who have the
   app can never be sent an update.

   ```sh
   npx @tauri-apps/cli signer generate -w ~/.certs/panelwright-updater.key
   gh secret set TAURI_SIGNING_PRIVATE_KEY < ~/.certs/panelwright-updater.key
   gh secret set TAURI_SIGNING_PRIVATE_KEY_PASSWORD
   ```

3. Put what is in `~/.certs/panelwright-updater.key.pub` in `tauri.conf.json`, as the updater's
   `pubkey`. This one is meant to be public.
4. Run **Release desktop** by hand from the Actions tab, which checks the signing.

## Release

Change the version in `pyproject.toml`, `src/panelwright/__init__.py` and
`desktop/src-tauri/Cargo.toml`, run `uv lock` and `cargo check`, and commit. Then push a tag, such as
`v0.1.0`.
