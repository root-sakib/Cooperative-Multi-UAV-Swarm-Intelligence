# Task 1 discussion notes for the professor

## Dataset sources
- EuRoC MAV: empirical sensor streams and ground-truth-related folders. Current imported sequence depends on locally extracted files. V1_01_easy is the first inspected sequence.
- Holybro X500 V2: manufacturer specifications and a kit-specific component list.
- PX4: documentation facts about telemetry, data links and MAVLink. These are not measurements collected from the user's vehicle.

## Schema choices
Use nodes for entities with independent identity: dataset, sequence, platform, component, sensor, measurement, technical fact, radio option and source.
Use properties for descriptive values: names, dimensions, units, timestamps, axis values, URL and notes.
Use stable IDs based on source IDs and sequence/sensor/row identity.

## Checks
The importer checks mandatory measurement properties and relationship targets. The raw CSV import skips malformed rows and reports their count. The output is rebuilt from source files on every run to avoid duplicate accumulation across repeated imports.

## Planned questions
1. Which components are associated with the X500 V2 platform?
2. Which sensors and how many IMU measurements are registered for each EuRoC sequence?
3. Can a selected IMU measurement be traced to its sequence and source?
4. What communication facts and radio options are documented by PX4?

## Limitations to state openly
EuRoC is a single-MAV dataset, not a cooperative swarm dataset. Holybro component data applies to the listed development kit configuration. PX4 documentation describes system capabilities and architecture, not actual measured performance of the user's project. Only extracted local sequences can be imported.
