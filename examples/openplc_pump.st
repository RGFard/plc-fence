(* Pump program for OpenPLC Editor v4 (Structured Text), program "main".
   The values are set from outside over Modbus; the program only keeps them.
   Located variables = Modbus slots:
     %QW0   = holding register 0  -> pump_speed
     %QX0.0 = coil 0              -> pump_running
     %QX0.1 = coil 1              -> safety_valve
   See docs/setup-openplc.md. *)
PROGRAM main
  VAR
    pump_speed   AT %QW0   : INT;
    pump_running AT %QX0.0 : BOOL;
    safety_valve AT %QX0.1 : BOOL;
  END_VAR

  IF NOT pump_running THEN
    pump_speed := pump_speed;  (* placeholder: a program can't be empty *)
  END_IF;
END_PROGRAM
