# Subzero Display

Windows tray app for the Karnage Subzero cooler LCD. It plays square wallpapers and shows live CPU, GPU, memory, cooling, network, and storage telemetry when the vendor sensor service is available.

## Compatibility

| Component | Compatibility |
| --- | --- |
| Operating system | Developed and tested on Windows 11 with 64-bit Python 3.13 and Tk. Windows 10, other Python versions, and other architectures are unverified. The desktop app uses Win32 APIs. |
| Cooler LCD | Tested on a Karnage Subzero 480 × 480 LCD with USB HID VID `1900` and PID `3005` (hex). Other cooler models and firmware revisions are unverified. Matching the USB IDs alone does not establish protocol compatibility. |
| Live metrics | Requires the separately installed Karnage/MiraBox `HWInfoSever` service on `127.0.0.1:15500`. Available readings depend on what the service exposes. Wallpaper playback and theme editing work without it. |
| Video wallpapers | Require a separate FFmpeg installation on `PATH`. Set `SUBZERO_FFMPEG` to the full executable path if needed. Typical LCD delivery is around 13 fps, with a 15 fps target. |
| Image wallpapers | Use PNG, JPEG, WebP, BMP, or GIF. GIF decoding does not require FFmpeg. |

Close the vendor display controller if it is also trying to drive the LCD. The sensor service can remain running. For multiple compatible USB units, set `SUBZERO_LCD_SERIAL` to the serial of the cooler you want Subzero to use.

## Run from source

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Add `--background` to start in the notification area. To generate static preview images without sending a frame to the cooler, use `--preview`.

## Themes

The release includes three animated presets. See [theme credits and licensing](assets/lcd/motion/SOURCES.txt) for the original sources and terms. The [wallpaper source catalog](THEME_SOURCES.md) links to optional third-party art you can obtain separately where permitted and import through **Studio → Choose media**.

Select a theme in **Library**, then use **Edit** to customize its LCD layout, panel size, position, stats, and accent. **None** displays artwork by itself.

## License

The application source code is available under the [MIT License](LICENSE). Bundled media remain under the individual terms listed in the theme credits. FFmpeg, the vendor sensor service, and Python dependencies are separate components with their own terms.
