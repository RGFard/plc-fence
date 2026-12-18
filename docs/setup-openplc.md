# Setup: OpenPLC Runtime v4 (Modbus)

OpenPLC is a free, open-source PLC. Version 4 has two parts:
- **OpenPLC Runtime v4**, the PLC itself, which runs your program. Here it runs in Docker. It has no web page: the Editor talks to it.
- **OpenPLC Editor v4**, the desktop app where you write the program and send it to the runtime.

Tested on macOS (Apple silicon) with Docker Desktop, December 2026.

## 1. Start the runtime

Install Docker Desktop and wait until it says "Engine running". Then run:

```bash
docker run -d --name openplc-runtime \
  -p 127.0.0.1:8443:8443 \
  -p 127.0.0.1:1502:502 \
  --cap-add=SYS_NICE --cap-add=SYS_RESOURCE \
  -v openplc-runtime-data:/var/run/runtime \
  ghcr.io/autonomy-logic/openplc-runtime:latest
```

- `8443` is where the Editor talks to the runtime.
- `1502:502` is the PLC's Modbus port. It is 502 inside Docker and 1502 on your computer.
- `127.0.0.1` means only your own computer can reach it. Modbus has no password.

Check it with `docker ps`: `openplc-runtime` should show as `Up`.

## 2. Install the Editor

On macOS, run `brew install --cask openplc-editor`. Other systems: see [the releases page](https://github.com/Autonomy-Logic/openplc-editor/releases).

## 3. Make the pump program

1. Create a new project, for example `pump_station`, in Structured Text with a program called `main`.
2. Add the variables and code from [`examples/openplc_pump.st`](../examples/openplc_pump.st):

   | Name | Type | Location | Modbus |
   |---|---|---|---|
   | pump_speed | INT | %QW0 | holding register 0 |
   | pump_running | BOOL | %QX0.0 | coil 0 |
   | safety_valve | BOOL | %QX0.1 | coil 1 |

## 4. Turn on the Modbus server

1. In the project tree, click **+** → **Server**, choose **Modbus/TCP** and click **Create**.
2. Set **Network Interface** to **0.0.0.0** (needed inside Docker) and **Port** to **502**, then switch **Enabled** on.
3. Under **Buffer Mapping**, set **%QW** and **%QX** to **8**. With 0, nothing may be shared.

## 5. Send the program to the runtime

1. Go to **Device → Configuration**, pick **OpenPLC Runtime v4**, enter IP `127.0.0.1` and click **Connect**. The first time, it asks you to create a user. That user only exists inside the runtime.
2. Build and upload with the down-arrow icon in the left bar, then press **Play**.

## 6. Point plc-fence at it

1. Create `plc_settings.local.json` (private, git ignores it) with `{"active": "openplc"}`. If this is a test setup and you want the AI to change values, create `fence_rules.local.yaml` with `test_setups:` and the line `  openplc: 127.0.0.1:1502`. Without it, the AI can only read.
2. Run `python tools/check_plc.py pump_speed 1200`. The Editor's code view shows 1200 live.
3. Restart Claude Desktop. On macOS, run `pkill -f fence.py` first, so no old fence copy keeps running.

**If check_plc says "No PLC answering":** the program isn't playing, Modbus isn't enabled, or the interface is Localhost instead of 0.0.0.0. `docker logs openplc-runtime | tail -30` shows what the runtime did.

Sources: [runtime README](https://github.com/Autonomy-Logic/openplc-runtime), [Modbus server docs](https://edge.autonomylogic.com/docs/openplc-editor/communication/modbus/server).
