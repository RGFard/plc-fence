(* Pump program for CODESYS V3.5 (Structured Text), POU "PLC_PRG".
   No addresses: OPC UA finds variables by name, once they are published
   (Communication Manager > OPC UA Server > IEC Symbol Publishing).
   See docs/setup-codesys.md. *)

(* Declaration part *)
PROGRAM PLC_PRG
VAR
    pump_speed   : INT;
    pump_running : BOOL;
    safety_valve : BOOL;
END_VAR

(* Code part *)
IF NOT pump_running THEN
    pump_speed := pump_speed;  (* placeholder: a program can't be empty *)
END_IF;
