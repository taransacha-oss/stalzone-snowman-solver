<div align="center">

<img src="../src-tauri/icons/icon.png" width="128" alt="Skhron">

# Skhron

**A free companion for STALZONE: items, builds, barter, calculators and the Snowman.**

[![Download](https://img.shields.io/github/v/release/taransacha-oss/skhron?color=ff8d42&label=Download)](https://github.com/taransacha-oss/skhron/releases/latest)

[Русский](../README.md) · **English** · [Українська](README.uk.md)

</div>

> An unofficial fan project made by players. EXBO has no connection to it and is not responsible for it.

![Item catalog](screenshots/items-en.png)

## What it does

- **Items.** About 2,400 items with icons and rank colors. Stats at any upgrade level from +0 to +15, and at any rarity for artifacts. Each card says how to get the item: barter, hideout, anomaly, auction.
- **Two servers.** RU and EU/NA/SEA, each with its own items, barter deals and names.
- **Three languages.** English, Russian, Ukrainian.
- **Builds.** Armor, container, artifacts, attachments, time to kill and damage by distance.
- **Barter.** Shows the full list of resources for an item and takes away what you already have.
- **Tools.** Upgrade cost with the guarantee, battle pass, arsenal, mouse sensitivity, colored PDA text.
- **Snowman.** Suggests which cell to open next and keeps statistics. In simulation a card takes about 11 moves, against 25 with random clicks.
- **Map over the game.** Opens stalzone.wiki in a separate window with `Alt+M`.

## How to run

1. Download `Skhron-v1.0.0-win64.zip` from the [releases page](https://github.com/taransacha-oss/skhron/releases/latest).
2. Unpack the folder anywhere and run `Skhron.exe`. There is nothing to install.
3. Choose your language and server.

You need 64-bit Windows 10 or 11. To see the hints and the map over the game, switch the game to borderless window mode.

Windows may warn about an unknown publisher, because the app has no paid signature. You can check the archive against `SHA256SUMS.txt` from the release.

## Can you get banned for it

The honest answer: **nobody except EXBO can promise that you will not.** Here is what is known.

- The catalog, builds, barter and calculators have no connection to the game. They are a reference and work without it.
- The Snowman starts in **manual mode**: you mark the cells yourself and the app does not look at the game.
- **Reading the board from the screen is off** until you turn it on. Then the app takes pictures of the game window, finds the opened cells and draws hints in its own window on top. It keeps that window out of screenshots, otherwise it would read its own hints.
- The app does **not** read game memory, change game files, intercept traffic, press keys or move the mouse. The code is open, so you can check.

The EXBO agreement bans cheats, bots, macros and programs that interfere with the game. It does not directly mention hints based on a picture of the screen, and we found no official answer. If in doubt, stay in manual mode or ask EXBO support.

## Hotkeys

| Key | Action |
| --- | --- |
| `F10` | Show or hide the app window |
| `F8` | Pause the hints |
| `F6` | New snowman card |
| `F7` | Show the best move only |
| `F9` | Draw a frame around the board |
| `Alt+M` | Map over the game |
| `Alt+Shift+M` | Clicks through the map |
| `Ctrl+K` | Search in the app |

All of them except `Ctrl+K` can be changed in the settings.

## Where the data comes from

- Items, barter and recipes: the open [EXBO-Studio/stalzone-database](https://github.com/EXBO-Studio/stalzone-database), Apache-2.0 license. A button in the settings updates it.
- Auction and player profiles: the official EXBO API with your own token. The token stays on your computer.
- What the open data lacks, the app lacks too: exact drop locations and the extra artifact properties for every 5 upgrade levels.

Your settings, statistics and builds stay in the `data` folder next to the app and are not sent anywhere.

## Build from source

You need [Rust](https://rustup.rs/) (MSVC) and [Node.js 22](https://nodejs.org/).

```powershell
npm ci
npm run build
cargo test --workspace
cargo build --release --manifest-path src-tauri/Cargo.toml
```

The result is `target/release/Skhron.exe`.

## Rights

The code is under the [MIT](../LICENSE) license. The names STALZONE and STALCRAFT, the game's sign that the icon is based on, and the item names and pictures belong to EXBO and are not covered by the MIT license. The project is non-commercial.
