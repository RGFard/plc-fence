# Setup: CODESYS Control Win (OPC UA)

CODESYS Control Win is the CODESYS soft PLC: a real PLC runtime that runs on a Windows computer. Here it runs on a second computer, and plc-fence reaches it over the network with OPC UA, a user login and encryption.

Tested with CODESYS Development System V3.5 SP2x and CODESYS Control Win V3 x64, December 2026. Menu names can differ slightly between versions.

**Free, with a limit:** without a license, the soft PLC runs for **2 hours** in demo mode and then stops. To start it again, use the tray icon → **Start PLC**. The editor then needs **Scan Network** and a new login.

## On the Windows computer (the PLC)

1. Create a free account at store.codesys.com, then download and install **CODESYS Development System V3.5** (64-bit). This also installs the soft PLC.
2. **Start the soft PLC:** right-click the **CODESYS Control Win SysTray** icon (bottom right, maybe under ^) and choose **Start PLC**.
3. **New project:** File → New Project → **Standard project**. Device: **CODESYS Control Win V3 x64**. PLC_PRG in: **Structured Text**.
4. **The pump program:** in **PLC_PRG**, add the variables and code from [`examples/codesys_PLC_PRG.st`](../examples/codesys_PLC_PRG.st).
5. **Publish the variables over OPC UA.** In recent versions, the classic Symbol Configuration does *not* feed the OPC UA server.
   1. Right-click **Application** → **Add Object** → **Communication Manager**.
   2. Under it, add **OPC UA Server**, then **IEC Symbol Publishing** (we named it `pump`).
   3. Open it and drag **PLC_PRG** from the precompiled list into the published set.
6. **Connect:** double-click **Device** → **Communication Settings** → **Scan Network**, then pick this computer. If it asks to set up user management, create a user and password. plc-fence logs in with these.
7. **Give the OPC UA server its own certificate:** **View → Security Screen** → **Devices**, then refresh. Select **OPC UA Server**, generate a certificate with the icon at the top, and restart the PLC. Without it, the server offers no login and no encryption.
8. **Load and run:** **Online → Login** → **Login with download** (tick **Update boot application**), then **Debug → Start** (F5).
9. **Network:** run `ipconfig` and note the **IPv4 address**. Allow CODESYS through the Windows firewall on private networks. OPC UA uses port **4840**.

## On the computer with the AI and plc-fence

1. List what the PLC offers. It asks for the CODESYS password:
   ```bash
   python tools/find_opcua_tags.py opc.tcp://<PLC-IP>:4840 --user <user> --secure
   ```
   The first run creates this computer's certificate in `pki/`. If it says the PLC **doesn't trust our certificate**, go to the Security Screen on the PLC computer and move the **plc-fence** certificate from **Quarantined** to **Trusted**. Then run the command again.
2. It should list paths ending in `PLC_PRG/pump_speed`, `PLC_PRG/pump_running` and `PLC_PRG/safety_valve`.
3. Copy `plc_settings.local.example.json` to `plc_settings.local.json` (private, git ignores it) and put your PLC's IP in `url` and your user in `username`. It already sets `"active": "codesys"`. If this is a test laptop and you want the AI to change values, copy `fence_rules.local.example.yaml` to `fence_rules.local.yaml` and put the same url under `test_setups`. Without it, the AI can only read.
4. Copy `plc_secrets.example.json` to `plc_secrets.json` and put in the password. Never share this file.
5. Run `python tools/check_plc.py`. It lists the three values, read from CODESYS.
6. Restart Claude Desktop (`pkill -f fence.py` first on macOS).

## Common errors

| Message | What to do |
|---|---|
| `BadIdentityTokenInvalid` / "wants a login" | Add `--user` (and a `username` in the settings) |
| "won't accept a password over an unencrypted line" | Add `--secure` (`"security": "auto"` in the settings) |
| "offers no encryption we support. It offers: None..." | The OPC UA server has no certificate yet (step 7) |
| "doesn't trust our certificate yet" | Trust the plc-fence certificate on the Security Screen |
| Only 1 variable found | The variables aren't published (step 5) |
| "No connection to the device" in CODESYS | The 2-hour demo ended: tray icon → Start PLC, then Scan Network |
