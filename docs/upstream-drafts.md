# Drafts for HEC (not sent)

Defects found while testing, written up for HEC's HEC-HMS team. Andrew decides whether and how to send them.

## A saved state with a reservoir pump that has not switched can't start a run (HEC-HMS 4.14)

**What happens.** A simulation run that saves states, on a basin with a reservoir whose Outflow Structures include a
Head-Discharge Pump, writes the pump's state as:

```
Reservoir: Detention Basin
  Route: Controlled Outflow
    Elevation: 27.79028140321057
    Pump ID: 1
      Pump State: Off
      State Change Time: null
    End Pump: 1
  End Route:
End:
```

when the pump has not switched on or off before the save time. A run that uses that state as its start state stops
at once. The log has no error, only:

```
NOTE 40049:  Found no parameter problems in basin model "Minimum Facility + Pump".
WARNING 15303:  Aborted run "Minimum Facility + Pump" at time ...
```

**To reproduce.** HEC's River Bend sample, run "Minimum Facility + Pump": set the run to save states at
2 January 1951 01:00 with the control ending then; compute. Set the control to 2 January 01:00 to 3 January 01:00
and the run's start states to the saved state; compute. The run aborts.

**Workaround.** Deleting the `State Change Time: null` line from the state file lets the run start. Run as 365 daily
windows with that line deleted wherever it appeared (129 states), the year matched an unbroken run, pump flow
identical every hour, so the value is not needed when the pump has not switched. HEC-HMS could write nothing, or
read `null` as "never switched".

**Version.** HEC-HMS 4.14, macOS build (also expected on the others: the state file is the same text).
