# Spinvert Boost 4820

Active Rectifier and Boost Converter with 48 V output for Wind/Hydro/Pedal Generators.

![Development Stage](https://img.shields.io/badge/development%20stage-alpha-red.svg)

**Very early development stage, major issues expected.**

![Spinvert Boost 4820 PCB, top view](images/spinvert-boost-4820-top.webp)

This project is based on the Libre Solar MPPT charge controllers. Its main purpose is to improve the performance of small wind turbines at low wind speeds. This is achieved by active rectification followed by a DC/DC boost stage.

Even though the design is optimized for small wind turbines, it is suitable for any 3-phase permanent magnet generator, e.g. in micro hydro power plants or pedal power generators.

The boost converter delivers up to 10 A at 48 V. At high generator speeds, the rectified voltage is high enough that boosting is not needed anymore. In this case, the boost stage is bypassed and the board can pass up to 20 A directly to the output.

```
                  +--------------+     +-----------------+
3-phase   ------->|    Active    |--+->|  DC/DC boost    |--+------> DC output
generator ------->| rectification|  |  |  (10 A @ 48 V)  |  |        (48 V)
          ------->|   (20 A)     |  |  +-----------------+  |
                  +--------------+  |                       |
                                    +---- Bypass (20 A) ----+
                                    |
                                    +---> Dump load (20 A)
```

## Features

- Active Rectification
  - Converts 3-phase AC current from generator to DC
  - Max. 20 A output
- Dump Load Controller
  - Max. 20 A, connected behind the rectification stage
- DC/DC Boost Converter
  - 48 V and 10 A output
  - 20 A bypass for max. power conditions (boost converter not needed anymore)
- USB interface for monitoring and debugging
- CAN-FD interface

## Hardware

The schematic and PCB are designed with KiCad and can be found in the [kicad](kicad) folder.

3D renderings of the assembled PCB can be created with the scripts in the [renders](renders) folder.

## Firmware

This hardware will be supported by the generic Libre Solar Charge Controller Firmware. Work on support for this board is currently in progress.

Repository: [LibreSolar/charge-controller-firmware](https://github.com/LibreSolar/charge-controller-firmware)

## Funding

This project was kick-started by funding from [Prototype Fund Hardware](https://hardware.prototypefund.de/), which covered parts of the development and documentation. Many thanks for making this project possible!

## License

The hardware is licensed under the [CERN Open Hardware Licence Version 2 - Weakly Reciprocal](LICENCE).

Documentation is licensed under the [Creative Commons Attribution-ShareAlike 4.0 International (CC BY-SA 4.0) License](https://creativecommons.org/licenses/by-sa/4.0/).
