## Project Structure

- dependencies in pyproject.toml
- think-diag terminal user interface in src/think_diag using Textual (entry point: src/think_diag/__main__.py)
- CAN adapters: CANable/SLCAN/binary in can.py, ELM327 Bluetooth in elm327.py; can.connect_bus picks one
- work inside of a .venv
- set up tests alongside new features
- doc/ contains documentation and dbc files
- doc/trc contains trace files which can be used for testing

TODO: 


