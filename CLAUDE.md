## Project Structure

- dependencies in pyproject.toml
- think-diag terminal user interface in src/think_diag using Textual (entry point: src/think_diag/__main__.py)
- CAN adapters: CANable/SLCAN/binary in can.py, ELM327 Bluetooth in elm327.py; can.connect_bus picks one
- work inside of a .venv
- set up tests alongside new features
- doc/ contains documentation and dbc files
- doc/trc contains trace files which can be used for testing

TODO: 
- Add reset capability to the CDCM built from docs in the cdcm directory 
- The CDCM reset button should be added to the CDCM sub menu within the tool. It should send the hex 0x776 per the docs. 
- Check that the CDCM reset has been confirmed. Read 0x77E per the docs. 
- Post CDCM reset send the BMS reset signal to clear the codes. Code 61E. 
- listen for code 61F from the BMS. Clear the warning from the tool and hide the reset buttons. 
- The CDCM directory has emulation for the entire car. Add this testing to the thinkdiag tool. 


