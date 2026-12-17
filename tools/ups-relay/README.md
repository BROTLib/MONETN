# UPS relay

The CX has only the link-local cable to the engineering PC (becky); the UPS (`ups.monetn`) is on another network.
`ups_relay.py` runs on becky and passes the SNMPv3 requests of `FB_MonetUpsMonitor` (MONETcommon) to the UPS.
In MONETN's `MAIN` the UPS address is therefore becky's cable address:

```
UpsMonitor(sHost := '169.254.146.10', sUser := '<security name of the UPS>');
```

It accepts only link-local clients and passes on only unencrypted Get, GetNext and GetBulk requests.

```powershell
python tools\ups-relay\ups_relay.py --log C:\ProgramData\ups-relay.log
python -m unittest discover -s tools\ups-relay
```

## Installing it on becky

Not done by anything here. Both commands need an elevated PowerShell.

Firewall, only the cable to the CX:

```powershell
New-NetFirewallRule -DisplayName "UPS relay (SNMP)" -Direction Inbound -Protocol UDP -LocalPort 161 -LocalAddress 169.254.146.10 -RemoteAddress 169.254.0.0/16 -Action Allow
```

Start with Windows, without a login and without a run time limit. Copy the script out of the checkout first, so
that a branch switch cannot change what runs:

```powershell
New-Item -ItemType Directory -Force C:\ProgramData\ups-relay; Copy-Item tools\ups-relay\ups_relay.py C:\ProgramData\ups-relay\
```

```powershell
Register-ScheduledTask -TaskName "UPS relay" -User SYSTEM -Trigger (New-ScheduledTaskTrigger -AtStartup) -Settings (New-ScheduledTaskSettingsSet -ExecutionTimeLimit 0 -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries) -Action (New-ScheduledTaskAction -Execute "C:\Users\monet\AppData\Local\Programs\Python\Python313\python.exe" -Argument "C:\ProgramData\ups-relay\ups_relay.py --log C:\ProgramData\ups-relay\relay.log")
```

The task runs as SYSTEM with a Python from the `monet` profile: whoever can write either of them controls SYSTEM.

becky and the network switch towards the UPS must be powered by the UPS. If the relay stops, the PLC logs
"UPS: no SNMP reading" and does not act, unless the last reading was on battery.
