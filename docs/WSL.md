# Local WSL build volume

The local setup uses a dynamic 280 GiB VHDX on D: containing ext4. WSL
attaches it as a native block device. A loop mount of a file under `/mnt/d`
caused I/O errors during Git fetches on this machine.

- Backing file: `D:\Apps\brave-chrome-sync-android-work\android.vhdx`
- Linux mount: `/mnt/wsl/brave-android`
- Work symlink: `~/brave-android` → `/mnt/wsl/brave-android/main`
- Log: `~/brave-android/build.log`

Check the mount and remaining space:

```bash
findmnt -T "$HOME/brave-android"
df -h "$HOME/brave-android" /mnt/d
```

WSL detaches the volume whenever it restarts. Then attach the **existing**
VHDX from Windows PowerShell. On this machine a normal PowerShell prompt
works while Ubuntu is running:

```powershell
wsl.exe --mount --vhd D:\Apps\brave-chrome-sync-android-work\android.vhdx --name brave-android
```

From the project directory, after any previous build has stopped:

```bash
bash scripts/build-wsl.sh preflight   # offline check, changes nothing
bash scripts/build-wsl.sh init        # large dependency download only
bash scripts/build-wsl.sh             # download if needed, compile and sign
```

`init` upgrades the original two-patch checkout to the default backend's patches and moves
incomplete dependency downloads to `~/brave-android/interrupted-*`. Delete those
folders once `init` succeeds.

Changing the backend after that needs a new work directory. Pass
`BRAVE_ANDROID_WORK=<folder on the volume>` to use one.

`JOBS=4 bash scripts/build-wsl.sh` reduces the default eight local workers;
`SYNC_JOBS` (default 3) limits parallel downloads.
The launcher uses Node 26.15.1 from NVM when installed and looks for Build
Tools 35.0.0 under `$ANDROID_HOME` (default `~/Android/Sdk`) or on `PATH`.
It refuses to start on the Ubuntu root filesystem. After all builds have
stopped and all shells have left the volume, detach it in PowerShell with:

```powershell
wsl.exe --unmount \\?\D:\Apps\brave-chrome-sync-android-work\android.vhdx
```

Keep the backing file in place while mounted. The local development signing
key lives outside the image, in `~/.local/share/brave-sync-android/`.
