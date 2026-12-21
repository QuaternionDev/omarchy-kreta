# KRÉTA widget for the Omarchy shell

A widget for the Hungarian e-KRÉTA school system.

> Unofficial project, not affiliated with or endorsed by eKRÉTA Informatikai Zrt.
> It uses the private API of the official mobile app, which may change without notice.

## Features

- Overview: overall average, latest grades, monthly averages, upcoming changes and homework
- Subjects: average and grades per subject
- Homework, including the Digital Collaboration Space (DKT)
- Timetable: substitutions and cancelled lessons
- Absences: justified, pending, unjustified and late arrivals
- Buttons to open DKT and your school's KRÉTA page in the browser
- English and Hungarian language support

## Install

Needs the external tools `python3`, `secret-tool` (libsecret, for the keyring) and `xdg-open` (to open links in your browser). There are no other dependencies, and the plugin never edits your Omarchy or Hyprland configuration.

```bash
omarchy plugin add https://github.com/QuaternionDev/omarchy-kreta.git --enable
```

Click the icon to sign in. Right-click refreshes. To toggle the popup from a keybinding:

```bash
omarchy-shell quaternion.kreta toggle
```

## Remove

```bash
omarchy plugin remove quaternion.kreta
```

Sign out in the popup first to delete the cached data and the keyring entry. Otherwise delete `~/.cache/quaternion.kreta/` by hand.

## Privacy

- Your password is sent only to `idp.e-kreta.hu` and is never saved.
- Login tokens are kept in your desktop keyring.
- Fetched data is cached in `~/.cache/quaternion.kreta/`, readable only by you. Signing out deletes it.
- It refreshes in the background every 30 minutes; set `refreshMinutes` to `0` to turn that off.

## Development

```bash
python3 -B -m unittest discover -s tests
```

## Credits

The sign-in flow and API details are based on [kreta-tui](https://github.com/DarkAaronfox/kreta-tui). (Props to u man, that one is a solid project too :D)

## AI Notice

The project was mostly made using Claude Sonnet 5.5 by Anthropic, with some modifications from me. :)

## License

[MIT](LICENSE)
